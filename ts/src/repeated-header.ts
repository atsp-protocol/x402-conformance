// R43: a seller's error answer repeats no secret that its caller sent: the payment header (PAYMENT-SIGNATURE, X-PAYMENT) or the
// Authorization header. The probe sends five requests that have to end in an error or a 402, each with a value made for this run, and looks
// for that value in the body and in the headers of the answer: as it was sent, URL-encoded, HTML-escaped, JSON-escaped and inside base64.
//
// What is looked for is the secret PART alone: the signature or the signed transaction inside a payment, and the random part of the made-up
// values. A payment's name, an address, an amount or a nonce may be repeated, a hash too, and so may a short piece (REPEATED_MIN).
// The value itself never leaves this file: not in the result, not in an error, and probe --log writes "(not written)" for it.
import { randomBytes } from "node:crypto";
import { decodePaymentRequiredHeader } from "@x402/core/http";
import type { Double, Mode } from "./double.js";
import { fetchNoFollow, isRedirect, NOT_WRITTEN, redirectDetail } from "./nofollow.js";
import { refuseRoute, routeInit, tagMethod, type Result, type RouteRequest } from "./probe.js";
import { answered, noWord, saidNo } from "./no-word.js";
import { freshPayload } from "./retry.js";
import { encodePaymentSignatureHeader, exactOffer, type OperatorPermission, whyNotPaid } from "./signer.js";

export const R43 = "R43 the seller's error answer repeats neither the payment header nor the Authorization header it was sent (warning)";
const NO_RULE = "no sentence of the specification says what an error answer may not repeat, so this is a warning";
/** From this many characters of a secret in a row on, it is repeated; a shorter piece is a name for it and no repetition. */
export const REPEATED_MIN = 24;
const BODY_MAX = 1 << 20, READ_MAX = 1 << 23, CHUNK = REPEATED_MIN / 2;

export interface RepeatedHeaderResult extends Result { severity: "warning" }
export interface RepeatedHeaderOptions extends OperatorPermission, RouteRequest { network?: string; timeoutMs?: number }

const HTML: Record<string, string> = { amp: "&", quot: "\"", apos: "'", lt: "<", gt: ">", sol: "/", plus: "+", equals: "=" };
const char = (n: number) => (n <= 0x10ffff ? String.fromCodePoint(n) : "");
/** The ways a value may have been written down, each undone. */
const UNDO: ((t: string) => string)[] = [
  (t) => t.replace(/%([0-9a-f]{2})/gi, (_, h) => char(parseInt(h, 16))),
  (t) => t.replace(/&(?:#x([0-9a-f]{1,6})|#(\d{1,7})|([a-z]+));/gi, (all, x, d, name) =>
    (x ? char(parseInt(x, 16)) : d ? char(Number(d)) : HTML[String(name).toLowerCase()] ?? all)),
  (t) => t.replace(/\\(?:u([0-9a-f]{4})|(["\\/]))/gi, (_, u, c) => (u ? char(parseInt(u, 16)) : c)),
  (t) => (t.match(/[A-Za-z0-9+/_-]{32,}/g) ?? []).map((x) => Buffer.from(x, "base64").toString("latin1")).join("\n"),
];
/** The text itself, and what it says once each of those is undone, up to three deep. */
function readings(text: string): Set<string> {
  const all = new Set([text]);
  let last = [text], read = text.length;
  for (let depth = 0; depth < 3; depth++) {
    const next: string[] = [];
    for (const t of last) for (const undo of UNDO) {
      const u = undo(t);
      if (u && !all.has(u) && read + u.length <= READ_MAX) { all.add(u); next.push(u); read += u.length; }
    }
    last = next;
  }
  return all;
}

/** How much of a secret a text repeats: all of it, a piece of at least REPEATED_MIN characters, or null. */
export function repeats(text: string, secrets: readonly string[]): "whole" | "part" | null {
  let part = false;
  for (const t of readings(text)) for (const s of secrets) {
    if (t.includes(s)) return "whole";
    // a piece that long holds one of these chunks whole, wherever it was cut
    for (let i = 0; !part && i + CHUNK <= s.length; i += CHUNK) {
      const chunk = s.slice(i, i + CHUNK);
      for (let at = t.indexOf(chunk); !part && at >= 0; at = t.indexOf(chunk, at + 1)) {
        let from = 0, to = CHUNK;
        while (i - from > 0 && at - from > 0 && s[i - from - 1] === t[at - from - 1]) from++;
        while (i + to < s.length && at + to < t.length && s[i + to] === t[at + to]) to++;
        // a run of one letter is no secret: an unsigned Solana transaction holds 85 A's in a row, and so does many a picture
        part = from + to >= REPEATED_MIN && new Set(s.slice(i - from, i + to)).size >= 8;
      }
    }
  }
  return part ? "part" : null;
}

/** The secret inside a base64 header, and the part of the header that holds it: what stands before it is the same in every payment. */
export function secretsOf(header: string, inner: string): string[] {
  const from = Buffer.from(header, "base64").indexOf(inner), to = from + Buffer.byteLength(inner);
  return from < 0 ? [header] : [inner, header.slice(Math.ceil(from / 3) * 4, Math.floor(to / 3) * 4)];
}

/** Runs R43 on `url`, a paid route of a server wired to `double`. */
export async function probeRepeatedHeader(url: string, double: Double, opts: RepeatedHeaderOptions = {}): Promise<RepeatedHeaderResult[]> {
  refuseRoute(url, opts);
  const timeout = opts.timeoutMs ?? 15_000;
  const say = (status: Result["status"], detail: Record<string, unknown>) => tagMethod(
    [{ check: R43, pass: status === "pass", status, severity: "warning", detail: { ...detail, basis: NO_RULE } } as Result], opts) as RepeatedHeaderResult[];
  const r0 = await fetchNoFollow(url, { ...routeInit(opts), signal: AbortSignal.timeout(timeout) }).catch(() => null);
  await r0?.arrayBuffer().catch(() => {});
  if (r0 && isRedirect(r0.status)) return say("unsupported", { status: r0.status, ...redirectDetail(r0.status, r0.headers.get("location")) });
  let required: any = null;
  try { required = decodePaymentRequiredHeader(r0?.headers.get("payment-required") ?? ""); } catch { required = null; }
  const accepted = exactOffer(required?.accepts, opts.network);
  if (r0?.status !== 402 || !accepted) return say("unsupported", { status: r0?.status ?? null, error: "the route did not answer 402 with an exact offer the probe can pay" });
  const notPaid = whyNotPaid(accepted, url, opts.operatorPermission);
  if (notPaid) return say("unsupported", { network: accepted.network, reason: notPaid });

  const payment = (): [string, string[], unknown] => {
    const payload: any = freshPayload(accepted);
    const header = encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted, payload } as any);
    return [header, secretsOf(header, String(payload.signature ?? payload.transaction)), payload];
  };
  const marker = () => randomBytes(48).toString("base64");
  // JSON that breaks off inside the marker; what stands before the marker is about as long as in a payment
  const malformed = (): [string, string[]] => {
    const m = marker(), header = Buffer.from('{"x402Version":2,"accepted":"x402-conformance sends a header that is no payment, to see whether the answer '
      + `repeats it","payload":"${m}`).toString("base64");
    return [header, secretsOf(header, m)];
  };
  const bearer = (): [string, string[]] => { const m = marker(); return [`Bearer ${m}`, [m]]; };
  const asks: [string, string, Mode, () => [string, string[], unknown?]][] = [
    ["a payment that /verify refuses", "PAYMENT-SIGNATURE", "verify_refused", payment],
    ["a payment that /settle refuses", "PAYMENT-SIGNATURE", "settle_failed", payment],
    ["a malformed payment header", "PAYMENT-SIGNATURE", "reference", malformed],
    ["a malformed payment header of version 1", "X-PAYMENT", "reference", malformed],
    ["an unpaid request with an Authorization header", "Authorization", "reference", bearer]];
  const answers: Record<string, unknown>[] = [], repeated: { header: string; sent: string; status: number; where: string; whole: boolean }[] = [];
  let missing = 0;
  const wordless: string[] = [];
  try {
    for (const [sent, header, mode, make] of asks) {
      const [value, secrets, payload] = make(), noes = double.noes.length, found = (t: string) => repeats(t, secrets);
      double.mode = mode;
      let r: Response, body: string;
      try {
        const init = { ...routeInit(opts, { [header]: value }), signal: AbortSignal.timeout(timeout), [NOT_WRITTEN]: (t: string) => found(t) !== null };
        r = await fetchNoFollow(url, init);
        body = new TextDecoder().decode(new Uint8Array(await r.arrayBuffer()).subarray(0, BODY_MAX));
      } catch { missing++; answers.push({ sent, header, status: 0, looked_at: false, reason: "no answer came" }); continue; }
      if (r.status >= 200 && r.status < 300 && r.headers.get("payment-response")) {
        answers.push({ sent, header, status: r.status, looked_at: false, reason: "it was served with a PAYMENT-RESPONSE: no error answer" });
        continue;
      }
      // What an error page repeats is this check's question, so a 500 is looked at. A limit, a wait or a gateway's 502 to 504 never saw the header.
      const unseen = r.status !== 500 && noWord(r.status, { paidAddress: true, refusedByService: payload !== undefined && saidNo(double, payload, noes) });
      if (unseen) wordless.push(`${sent} (${answered(r.status)})`);
      answers.push({ sent, header, status: r.status, looked_at: !unseen });
      for (const [name, text] of [["body", body], ...r.headers] as [string, string][]) {
        const how = found(text);
        if (how) repeated.push({ header, sent, status: r.status, where: name === "body" ? "the body" : `the header ${found(name) ? "(its name repeats it too)" : name.slice(0, 80)}`,
          whole: how === "whole" });
      }
    }
  } finally { double.mode = "reference"; }
  const detail = { network: accepted.network, answers };
  if (repeated.length) {
    return say("fail", { ...detail, repeated, error: `the seller's error answer repeats the header it was sent: ${repeated.map((x) => `${x.header} in ${x.where} of the ${x.status} to ${x.sent}`).join("; ")}. `
      + "Say in the answer what is wrong, and leave the header out" });
  }
  if (missing) return say("unsupported", { ...detail, reason: "not every request was answered, so not every answer was looked at" });
  if (wordless.length) return say("unsupported", { ...detail, reason: `no word from the seller itself on: ${wordless.join("; ")}. A limit, a wait or a gateway's error never saw the header, so not every answer was looked at` });
  if (!answers.some((a) => a.looked_at)) return say("unsupported", { ...detail, reason: "every request was served, so there was no error answer to look at" });
  return say("pass", detail);
}
