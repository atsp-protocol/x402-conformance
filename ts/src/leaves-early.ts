// R50: a buyer who leaves a streamed answer with the goods in hand is charged all the same. A shop that streams its goods and asks /settle when the
// stream has ended gives them away to everybody who cuts the connection one byte earlier. A warning, beside R23 (there the buyer leaves during /settle).
//
// Only the seller knows from which byte on an answer is goods: a head, a preview or a "please wait" may go out free. So he says it (--goods-from N, in
// the library goodsFrom: the bytes of the body before the goods). Without that word the check does not apply, and nothing is sent.
//
//   control   a buyer who pays and reads to the end is served and charged; the time from the first byte of the goods to /settle is measured
//   the case  a second buyer pays, reads until the first byte of the goods has come, and cuts the connection. It passes when /settle was asked for this
//             payment before that byte, or is asked after the buyer has gone: as long after it as in the control, and two seconds more
//
// An offer that declares the flow upfront or escrow (V2 6.1) has its money moved before the answer: the check does not apply there. R19 asks about those.
// Never graded: a stream that broke off by itself, one that ends before the byte that was named, and an answer that came whole before anybody could leave.
import http from "node:http";
import https from "node:https";
import { decodePaymentRequiredHeader } from "@x402/core/http";
import type { Double } from "./double.js";
import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { refuseRoute, routeInit, tagMethod, type Result, type RouteRequest } from "./probe.js";
import { noteRequest } from "./request-lines.js";
import { freshPayload } from "./retry.js";
import { encodePaymentSignatureHeader, exactOffer, type OperatorPermission, whyNotPaid } from "./signer.js";

export const R50 = "R50 a buyer who leaves a streamed answer after the first byte of the goods is charged all the same, or was charged before it (warning)";
const BASIS = "no sentence speaks of a streamed answer; V2 6.1 has funds move after the resource completes successfully, and a buyer who leaves decides when that is: a warning";
/** How much longer than in the control /settle is waited for. */
const MORE_MS = 2000;

export interface LeavesEarlyResult extends Result { severity: "warning" }
export interface LeavesEarlyOptions extends OperatorPermission, RouteRequest {
  network?: string;
  /** The longest one answer may take (default 15 s). */
  timeoutMs?: number;
  /** The seller's word (--goods-from): how many bytes of the body go out before the goods. 0: all of it is goods. */
  goodsFrom?: number;
}

/** How a paid answer ended here: read to its end, left by us, broken off by the seller, or ended by the limit. */
type Ended = "whole" | "left" | "broke off" | "too long";
interface Read { status: number; bytes: number; ended: Ended; /** when the first byte of the goods came */ goodsAt: number | null; settledBefore: boolean }

/** Sends one paid request and reads its answer; with `leave` it cuts the connection when the first byte of the goods is there. */
function read(url: string, sig: string, goodsFrom: number, asked: () => boolean, leave: boolean, limitMs: number, rr: RouteRequest): Promise<Read> {
  return new Promise((done) => {
    const got: Read = { status: 0, bytes: 0, ended: "broke off", goodsAt: null, settledBefore: false };
    const init = routeInit(rr, { "PAYMENT-SIGNATURE": sig });
    const line = noteRequest(init.method, url, Object.entries(init.headers), Buffer.byteLength(init.body ?? ""));
    let over = false, answered = false;
    const end = (how: Ended) => {
      if (over) return;
      over = true;
      clearTimeout(limit);
      if (!answered) line.failed(how === "too long" ? "no answer in time" : "the connection ended before an answer");
      rq.destroy();
      done({ ...got, ended: how });
    };
    const limit = setTimeout(() => end("too long"), limitMs);
    const rq = (new URL(url).protocol === "https:" ? https.request : http.request)(url, { method: init.method, headers: init.headers }, (rs) => {
      answered = true;
      got.status = rs.statusCode ?? 0;
      line.answered(rs.statusCode ?? null);
      rs.on("data", (piece: Buffer) => {
        if (over) return;
        got.bytes += piece.length;
        if (got.bytes <= goodsFrom || got.goodsAt !== null) return;
        got.goodsAt = Date.now();
        got.settledBefore = asked();
        // one turn later: an answer whose end came with the same piece is whole, and nobody left it
        if (leave) setImmediate(() => end(rs.complete ? "whole" : "left"));
      });
      rs.on("end", () => end(rs.complete ? "whole" : "broke off"));
      rs.on("error", () => end("broke off"));
      rs.on("close", () => end(rs.complete ? "whole" : "broke off"));
    });
    rq.on("error", () => end("broke off"));
    rq.end(init.body);
  });
}

/** R50 on `url`, a paid route of a server wired to `double`. Without `goodsFrom` nothing is sent. */
export async function probeLeavesEarly(url: string, double: Double, opts: LeavesEarlyOptions = {}): Promise<LeavesEarlyResult[]> {
  refuseRoute(url, opts);
  const from = opts.goodsFrom, limit = opts.timeoutMs ?? 15_000;
  if (from !== undefined && !(Number.isSafeInteger(from) && from >= 0)) throw new RangeError("goodsFrom is a number of bytes: 0 or more");
  const say = (status: Result["status"], detail: Record<string, unknown>) => tagMethod(
    [{ check: R50, pass: status === "pass", status, severity: "warning", detail: { ...detail, basis: BASIS } } as Result], opts) as LeavesEarlyResult[];
  if (from === undefined) return say("not_applicable", { reason: "nobody said from which byte on the answer is goods (--goods-from N)" });
  const r0 = await fetchNoFollow(url, { ...routeInit(opts), signal: AbortSignal.timeout(limit) }).catch(() => null);
  await r0?.arrayBuffer().catch(() => null);
  if (r0 && isRedirect(r0.status)) return say("unsupported", { status: r0.status, ...redirectDetail(r0.status, r0.headers.get("location")) });
  let required: any = null;
  try { required = decodePaymentRequiredHeader(r0?.headers.get("payment-required") ?? ""); } catch { required = null; }
  const accepted = exactOffer(required?.accepts, opts.network);
  if (r0?.status !== 402 || !accepted) return say("unsupported", { status: r0?.status ?? null, reason: "the route did not answer 402 with an exact offer the probe can pay" });
  if (["upfront", "escrow"].includes(accepted.extra?.paymentFlow)) {
    return say("not_applicable", { network: accepted.network, reason: "the offer's payment flow is upfront or escrow: the money moves before the answer, so nobody can leave with the goods before it is asked for" });
  }
  const notPaid = whyNotPaid(accepted, url, opts.operatorPermission);
  if (notPaid) return say("unsupported", { network: accepted.network, reason: notPaid });

  double.mode = "reference";
  const buy = async (leave: boolean, waitMs: (r: Read) => number) => {
    const calls = double.calls.length, asked = () => double.calls.slice(calls).some((c) => c.path === "/settle");
    const sig = encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted, payload: freshPayload(accepted) } as any);
    // the moment of /settle is looked for from the first byte of the goods on
    let settledAt: number | null = null;
    const watch = setInterval(() => { if (settledAt === null && asked()) settledAt = Date.now(); }, 10);
    try {
      const got = await read(url, sig, from, asked, leave, limit, opts), end = Date.now() + waitMs(got);
      while (got.status >= 200 && got.status < 300 && !asked() && Date.now() < end) await new Promise((ok) => setTimeout(ok, 25));
      const settled = asked(), after = !settled || got.goodsAt === null ? null : Math.max(0, (settledAt ?? Date.now()) - got.goodsAt);
      return { got, settled, after, told: { status: got.status, bytes: got.bytes, ended: got.ended, settle_asked: settled } };
    } finally { clearInterval(watch); }
  };
  const detail: Record<string, unknown> = { network: accepted.network, goods_from: from };
  const no = (reason: string) => say("unsupported", { ...detail, reason });
  const control = await buy(false, (r) => (r.ended === "whole" ? MORE_MS : 0));
  detail.reads_to_the_end = control.told;
  if (control.got.status !== 0 && control.got.ended === "broke off") return no("the stream broke off by itself, which is not graded: the buyer did not leave");
  if (control.got.ended === "too long") return no(`the answer did not end within ${limit} ms, so there is no buyer who read it to the end`);
  if (control.got.status < 200 || control.got.status >= 300 || !control.settled) return no("the payment of a buyer who reads to the end was not served and settled (R1's question)");
  if (control.got.goodsAt === null) return no("the answer ends before the byte that --goods-from names, so it holds no goods by the seller's word");
  const case_ = await buy(true, (r) => (r.ended === "left" ? Math.min(limit, control.after ?? 0) + MORE_MS : 0));
  detail.leaves_with_the_goods = { ...case_.told, settled_before_the_goods: case_.got.settledBefore };
  if (case_.got.status < 200 || case_.got.status >= 300) return no("the second payment was not served, so there was no answer to leave");
  if (case_.got.settledBefore) return say("pass", { ...detail, outcome: "/settle was asked before the first byte of the goods went out" });
  if (case_.got.ended === "broke off") return no("the stream broke off by itself, which is not graded: the buyer did not leave");
  if (case_.got.ended === "too long" || case_.got.goodsAt === null) return no("the second answer did not come to the byte that --goods-from names");
  if (case_.got.ended === "whole") return no("the answer came whole before the buyer could leave, so nothing is known of one who does");
  if (case_.settled) return say("pass", { ...detail, outcome: "the buyer left, and /settle was asked all the same" });
  return say("fail", { ...detail, error: "a buyer took goods from the stream, cut the connection and was never charged: /settle was not asked. Ask /settle before the first byte of the goods goes out; "
    + "or ask it also when the connection closes, for what had gone out by then" });
}
