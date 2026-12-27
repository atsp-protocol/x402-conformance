// R49: after a row of malformed payment headers a sound payment is served as before. R24 reads the answer to each malformed header and pays nothing, so
// it can't see whether the server still sells afterwards. Here a sound payment is served first, then come R24's malformed values, then another sound one.
// One caller's bad requests may cost that caller something, and nobody else: no sentence of the specification says so, and this is a warning. A server that
// shuts a caller out after many bad requests is within its right, and is told as that. It is the last thing a run sends: a server that sells
// nothing any more would make every later line red.
import { decodePaymentRequiredHeader } from "@x402/core/http";
import type { Double } from "./double.js";
import { MALFORMED_HEADERS } from "./header.js";
import { answered, noWord } from "./no-word.js";
import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { refuseRoute, routeInit, tagMethod, type Result, type RouteRequest } from "./probe.js";
import { freshPayload } from "./retry.js";
import { encodePaymentSignatureHeader, exactOffer, type OperatorPermission, whyNotPaid } from "./signer.js";

export const R49 = "R49 after a row of malformed payment headers a sound payment is served as before (warning)";
const BASIS = "no sentence says that one caller's malformed payment headers leave the sales to everybody else as they were: a warning";
/** A refusal that names a limit, in its status, its headers or its words. */
export const LIMIT = /rate.?limit|too many|\bblocked\b|\bbanned\b|\bthrottl|try again (later|in)/i;
const PAUSE_MS = 1000;

export interface StillSellsResult extends Result { severity: "warning" }
export interface StillSellsOptions extends OperatorPermission, RouteRequest {
  network?: string; timeoutMs?: number;
  /** What a run sends between the two payments beside the malformed headers: its other checks of that kind. */
  between?: () => Promise<void>;
}

/** Runs R49 on `url`, a paid route of a server wired to `double`. */
export async function probeStillSells(url: string, double: Double, opts: StillSellsOptions = {}): Promise<StillSellsResult[]> {
  refuseRoute(url, opts);
  const say = (status: Result["status"], detail: Record<string, unknown>) => tagMethod(
    [{ check: R49, pass: status === "pass", status, severity: "warning", detail: { ...detail, basis: BASIS } } as Result], opts) as StillSellsResult[];
  const ask = async (header?: string) => {
    try {
      const r = await fetchNoFollow(url, { ...routeInit(opts, header === undefined ? {} : { "PAYMENT-SIGNATURE": header }), signal: AbortSignal.timeout(opts.timeoutMs ?? 15_000) });
      const text = (await r.text()).slice(0, 65536), served = r.status >= 200 && r.status < 300;
      let required: any = null;
      try { required = decodePaymentRequiredHeader(r.headers.get("payment-required") ?? ""); } catch { required = null; }
      return { status: r.status, served, required, location: r.headers.get("location"), limit: !served && (r.status === 429 || r.headers.has("retry-after") || LIMIT.test(text)) };
    } catch { return { status: 0, served: false, required: null, location: null, limit: false }; }
  };
  double.mode = "reference";
  const first = await ask(), accepted = exactOffer(first.required?.accepts, opts.network);
  if (isRedirect(first.status)) return say("unsupported", { status: first.status, ...redirectDetail(first.status, first.location) });
  if (first.status !== 402 || !accepted) return say("unsupported", { status: first.status || null, error: "the route did not answer 402 with an exact offer the probe can pay" });
  const notPaid = whyNotPaid(accepted, url, opts.operatorPermission);
  if (notPaid) return say("unsupported", { network: accepted.network, reason: notPaid });
  const pay = () => {
    return ask(encodePaymentSignatureHeader({ x402Version: 2, resource: first.required.resource, accepted, payload: freshPayload(accepted) } as any));
  };
  const before = await pay();
  if (!before.served) {   // whether and when it is settled is R1's question, and R19's in another flow: here it is served now and served later
    return say("unsupported", { network: accepted.network, before: before.status, reason: "a sound payment was not served before the malformed headers, so one after them proves nothing" });
  }
  await opts.between?.();
  double.mode = "reference";
  let sent = 0, limited = false;
  const noWordSaid: number[] = [];   // the malformed headers that got no word (an error, a limit or silence): named, so a pass says what it did not see
  for (const value of Object.values(MALFORMED_HEADERS)) {
    const got = await ask(value);
    sent++;
    limited ||= got.status === 429;
    if (!got.served && noWord(got.status, { paidAddress: true })) noWordSaid.push(got.status);
    if (got.status === 0) break;   // each silence is a whole wait, and the next sound payment shows what it means
  }
  const noWordNote = noWordSaid.length
    ? { no_word_from: `${noWordSaid.length} of the ${sent} malformed headers got no word (${[...new Set(noWordSaid.map(answered))].join(", ")}): that case was not graded` }
    : {};
  const after = await pay(), detail: Record<string, unknown> = { network: accepted.network, before: before.status, malformed: sent, after: after.status, ...noWordNote };
  if (after.served) {
    // Every malformed header got no word: none was a refusal, so the barrage this check needs was never put to the server. A served
    // payment after it shows nothing about whether the malformed headers changed the sales. Not graded. One of them with a word still grades.
    if (noWordSaid.length === sent) {
      return say("unsupported", { ...detail, reason: `all ${sent} malformed headers got no word (an error, a limit or silence), so none reached the server as a refusal to test: whether it still sells cannot be told here` });
    }
    return say("pass", detail);
  }
  const out = (a: { status: number; limit: boolean }) => a.limit || (limited && a.status !== 0);
  const shut = (d: Record<string, unknown>) => say("not_applicable", { ...d, reason: "the server shuts a caller out after many malformed requests: it answered 429, or a refusal that names a limit. "
    + "That is within its right, and so this run can't see whether it still sells to others" });
  if (out(after)) return shut(detail);
  await new Promise((ok) => setTimeout(ok, PAUSE_MS));   // a server that is started again by its keeper sells again
  const next = await pay();
  detail.once_more = next.status;
  if (next.served) return say("pass", { ...detail, told: "The first sound payment after them was not served, and the next one was: look at what your server did with the first." });
  if (out(next)) return shut(detail);
  if ([after, next].some((a) => a.status === 408 || a.status === 425)) {
    return say("unsupported", { ...detail, reason: "the server asked to come back later (408 or 425) when the sound payment came after the malformed headers: that is no word on whether it still sells" });
  }
  return say("fail", { ...detail, error: `after ${sent} malformed payment headers no sound payment was served any more (${[after, next].map((a) => a.status || "no answer").join(", then ")}), and one was served right before them: `
    + "one caller's bad requests end the sales to everybody. Refuse a payment header that can't be read, for that request alone" });
}
