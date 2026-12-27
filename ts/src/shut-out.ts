// R49, beside its one bad request before a sound one: payments without a proof don't shut out a sound one.
//
//   the same nonce   somebody sends the payer and the nonce of a sound payment with a signature that isn't the payer's, and then the sound payment
//                    comes. A shop that writes the nonce down before anybody looked at the signature refuses the one who can pay.
//   fifty at once    fifty payments with false signatures, each with a nonce of its own, and then a sound one on a connection of its own.
// The payment service refuses the false ones, as a real one does. First the control: a sound payment alone is served.
// Only a plain refusal of the sound payment is the fault. An error, a limit or silence is no word (no-word.ts): then the case stays open. A limit for each caller
// is good practice, and on loopback all callers are one: a refusal that names a limit, as R49 reads one, is no word either.
// A run asks this right after R49 has passed, and R49 tells what came of it (withShutOut).
import { randomBytes } from "node:crypto";
import { decodePaymentRequiredHeader } from "@x402/core/http";
import { doubleTransaction, type Double } from "./double.js";
import { noWord } from "./no-word.js";
import { fetchNoFollow } from "./nofollow.js";
import { LIMIT } from "./still-sells.js";
import { refuseRoute, routeInit, type Result, type RouteRequest } from "./probe.js";
import { freshPayload } from "./retry.js";
import { encodePaymentSignatureHeader, exactOffer, type OperatorPermission, whyNotPaid } from "./signer.js";

export const AT_ONCE = 50;
export interface ShutOutOptions extends OperatorPermission, RouteRequest { network?: string; timeoutMs?: number }
/** What was seen, and what of it is wrong; `reason` where nothing could be graded. */
export interface ShutOut { status: Result["status"]; detail: Record<string, unknown> }

export async function probeShutOut(url: string, double: Double, opts: ShutOutOptions = {}): Promise<ShutOut> {
  refuseRoute(url, opts);
  const ask = async (header?: string): Promise<{ status: number; required: string | null; limit: boolean }> => {
    try {
      const r = await fetchNoFollow(url, { ...routeInit({ method: opts.method, body: opts.body }, { connection: "close", ...(header ? { "PAYMENT-SIGNATURE": header } : {}) }), signal: AbortSignal.timeout(opts.timeoutMs ?? 15_000) });
      const text = (await r.text()).slice(0, 65536);
      return { status: r.status, required: r.headers.get("payment-required"), limit: r.headers.has("retry-after") || LIMIT.test(text) };
    } catch { return { status: 0, required: null, limit: false }; }
  };
  double.mode = "reference";
  const first = await ask();
  let required: any = null;
  try { required = decodePaymentRequiredHeader(first.required ?? ""); } catch { required = null; }
  const accepted = exactOffer(required?.accepts, opts.network);
  if (first.status !== 402 || !accepted) return { status: "unsupported", detail: { status: first.status || null, reason: "the route did not answer 402 with an exact offer the probe can pay" } };
  const notPaid = whyNotPaid(accepted, url, opts.operatorPermission);
  if (notPaid) return { status: "unsupported", detail: { network: accepted.network, reason: notPaid } };
  const header = (payload: unknown) => encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted, payload, ...(required.extensions ? { extensions: required.extensions } : {}) } as any);
  const pay = async (payload: any) => { const got = await ask(header(payload)); return { status: got.status, limit: got.limit, served: got.status >= 200 && got.status < 300 && double.successes.includes(doubleTransaction(payload)) }; };
  const alone = await pay(freshPayload(accepted));
  if (!alone.served) return { status: "unsupported", detail: { network: accepted.network, status: alone.status, reason: "the sound payment alone was not served and settled (R1's question)" } };
  const falsely = (payload: any) => payload.authorization ? { ...payload, signature: `0x${randomBytes(64).toString("hex")}1b` } : { transaction: randomBytes(160).toString("base64") };
  const refused = async (run: () => Promise<unknown>) => { double.refusesAll = "invalid_exact_evm_payload_signature"; try { return await run(); } finally { double.refusesAll = undefined; } };

  const cases: Record<string, unknown> = {}, wrong: string[] = [], open: string[] = [];
  const judge = (name: string, got: { status: number; served: boolean; limit: boolean }, said: string) => {
    if (got.served) return;
    if (got.limit || noWord(got.status, { paidAddress: true })) open.push(`${name} (${got.status === 0 ? "no answer came" : `HTTP ${got.status}${got.limit ? ", which names a limit" : ""}`})`); else wrong.push(said);
  };
  if (freshPayload(accepted).authorization) {
    const sound = freshPayload(accepted), before = await refused(() => ask(header(falsely(sound)))) as { status: number }, after = await pay(sound);
    cases.same_nonce = { the_false_one: before.status, the_sound_one: after.status };
    judge("the same nonce", after, "a sound payment was not served after somebody else had sent its payer and its nonce with a false signature");
  }
  const all = await refused(() => Promise.all(Array.from({ length: AT_ONCE }, () => ask(header(falsely(freshPayload(accepted))))))) as { status: number }[];
  const after = await pay(freshPayload(accepted));
  cases.fifty_at_once = { the_false_ones: [...new Set(all.map((a) => a.status))].sort((a, b) => a - b), the_sound_one: after.status };
  judge(`${AT_ONCE} at once`, after, `a sound payment was not served after ${AT_ONCE} payments with false signatures had come at once`);
  const detail = { network: accepted.network, cases, ...(wrong.length && open.length ? { not_graded_parts: open } : {}) };
  if (wrong.length) return { status: "fail", detail: { ...detail, error: `${wrong.join("; ")}. Look at the signature, or have it looked at, before you write a nonce down or count a payment against a limit that others share` } };
  if (open.length) return { status: "unsupported", detail: { ...detail, reason: `neither the goods nor a refusal came to the sound payment after: ${open.join("; ")}. An error, a limit or silence refuses nothing, so whether false payments shut a buyer out is not known` } };
  return { status: "pass", detail };
}

/** R49's result with what came of the false payments. A fault makes it fail; what could not be graded is told beside the verdict, which is then on the malformed headers alone. */
export function withShutOut<R extends Result>(r49: R, { status, detail }: ShutOut): R {
  const mine = { ...(r49.detail as object), after_false_payments: detail.cases ?? { not_graded: detail.reason } };
  if (status === "fail") return { ...r49, pass: false, status, detail: { ...mine, error: detail.error } };
  return { ...r49, detail: { ...mine, ...(status === "pass" ? {} : { told: `This verdict is on the malformed headers alone. Whether payments with false signatures shut a buyer out was not graded: ${detail.reason}` }) } };
}
