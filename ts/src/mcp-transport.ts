// Paid MCP tools (specs/transports-v2/mcp.md). The probe speaks JSON-RPC to an MCP server over Streamable HTTP
// (POST, a JSON or an event-stream answer) and calls one paid tool.
//
//   X1  called without a payment, the tool answers a tool result with isError true, the PaymentRequired object in
//       structuredContent and the same object, JSON-encoded, in content[0].text; not a JSON-RPC error. Read-only: one
//       unpaid tools/call, no payment is sent.
//   X2  the R0-R10 faults for HTTP, on a paid tool call: with the server's facilitator pointed at the double, a payment
//       in _meta["x402/payment"] gets the tool's result only on a final, well-formed, first-time settle (with
//       _meta["x402/payment-response"] success=true). A /settle that never answers, an HTML 502, a 503 with a success
//       body, a non-JSON or truncated 200, settlement_pending, a failed settle and a duplicate of a settled payment
//       each get no tool result.
import type { Double, Mode } from "./double.js";
import { doubleTransaction, NETWORKS } from "./double.js";
import { paymentRef } from "./crash.js";
import { type Result, whyRouteRefused } from "./probe.js";
import { freshPayload } from "./retry.js";
import { RequestBudgetExceeded } from "./pace.js";
import { answered, noWord, NO_WORD } from "./no-word.js";
import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { testPayment, facilitatorCallsSince, type OperatorPermission, REFUSED, refusedBeforeFacilitator, whyNotPaid } from "./signer.js";
import { userAgent, type Via } from "./report.js";

export const X1 = "X1 a paid MCP tool called without a payment answers a tool result with isError true, the "
  + "PaymentRequired object in structuredContent and the same object JSON-encoded in content[0].text";
export const X2 = "X2 a paid MCP tool call gets no tool result when /settle times out, answers broken, is pending, "
  + "fails or is a duplicate, and gets it once with x402/payment-response on a final success";

/** An MCP server reachable over Streamable HTTP, and the paid tool to call. */
export interface McpTarget { url: string; tool: string; arguments?: Record<string, unknown> }
export interface McpOptions extends OperatorPermission {
  /** Network to pay on when the tool offers several; defaults to the first of NETWORKS it offers. */
  network?: string;
  /** How long one JSON-RPC request may take. A server still holding a paid call at the deadline has served nothing. */
  timeoutMs?: number;
  /** The fetch to send with, e.g. a paced one for a live server (createPacedFetch). Defaults to fetchNoFollow. */
  fetch?: typeof fetch;
  /** X1 only: false skips initialize and notifications/initialized for a server that answers tools/call without a
   * session, so the check is one request. Defaults to true. */
  initialize?: boolean;
  /** Which entry point runs the check; it goes into the User-Agent only. */
  via?: Via;
}

const PROTOCOL = "2025-06-18";

export interface RpcAnswer {
  status: number;
  timedOut: boolean;
  /** The connection broke off while the answer came: what there is of it is no answer. */
  cut?: true;
  /** A 3xx's Location: the session does not follow it (XC-156). */
  location?: string | null;
  /** The JSON-RPC `result`, when the answer carried one. */
  result?: any;
  /** The JSON-RPC `error`, when the answer carried one. */
  error?: any;
  raw: string;
  /** Set when the session refused to send (owner rule 2: every MCP request is a POST, and goes to a host off loopback
   * only with the operator's written permission); nothing was sent and the reason names the host. */
  refused?: string;
}

/** A Streamable HTTP MCP session: initialize once, then send requests carrying the session id the server issued. */
export class McpSession {
  private session: string | null = null;
  private next = 1;
  constructor(public url: string, private timeoutMs = 15_000, private fetchImpl: typeof fetch = fetchNoFollow,
    private operatorPermission?: string, private via: Via = "library") {}

  private async post(body: unknown, expectAnswer: boolean): Promise<RpcAnswer> {
    // Owner rule 2: an unpaid request with a method other than GET goes off loopback only with the operator's
    // permission. Every request of the session is a POST, so the check sits here, before each one.
    const refused = whyRouteRefused(this.url, "POST", this.operatorPermission);
    if (refused) return { status: 0, timedOut: false, raw: "", refused };
    const headers: Record<string, string> = { "content-type": "application/json",
      accept: "application/json, text/event-stream", "mcp-protocol-version": PROTOCOL, "user-agent": userAgent(this.via) };
    if (this.session) headers["mcp-session-id"] = this.session;
    let r: Response;
    try {
      r = await this.fetchImpl(this.url, { method: "POST", headers, body: JSON.stringify(body),
        signal: AbortSignal.timeout(this.timeoutMs) });
    } catch (e) {
      if (e instanceof RequestBudgetExceeded) throw e;
      const n = (e as Error)?.name;
      return { status: 0, timedOut: n === "TimeoutError" || n === "AbortError", raw: String(e).slice(0, 300) };
    }
    // XC-156: a 3xx is the answer; its Location is kept for the check that grades it, and nothing is sent there.
    if (isRedirect(r.status)) {
      await r.arrayBuffer().catch(() => null);
      return { status: r.status, timedOut: false, raw: "", location: r.headers.get("location") };
    }
    const sid = r.headers.get("mcp-session-id");
    if (sid) this.session = sid;
    let raw = "";
    try { raw = expectAnswer ? await untilAnswered(r, (body as any)?.id) : await r.text(); } catch (e) {
      const n = (e as Error)?.name;
      const timedOut = n === "TimeoutError" || n === "AbortError";
      return { status: r.status, timedOut, raw: String(e).slice(0, 300), ...(timedOut ? {} : { cut: true as const }) };
    }
    if (!expectAnswer) return { status: r.status, timedOut: false, raw: raw.slice(0, 300) };
    const id = (body as any)?.id;
    const msg = parseRpc(raw, String(r.headers.get("content-type") ?? ""), id);
    return { status: r.status, timedOut: false, raw: raw.slice(0, 600),
      ...(msg && "result" in msg ? { result: msg.result } : {}), ...(msg && "error" in msg ? { error: msg.error } : {}) };
  }

  async initialize(): Promise<RpcAnswer> {
    const a = await this.post({ jsonrpc: "2.0", id: this.next++, method: "initialize", params: {
      protocolVersion: PROTOCOL, capabilities: {}, clientInfo: { name: "x402-conformance", version: "1" } } }, true);
    if (a.result) await this.post({ jsonrpc: "2.0", method: "notifications/initialized" }, false);
    return a;
  }

  /** tools/call, with `_meta` on the params when given. */
  callTool(name: string, args: Record<string, unknown> = {}, meta?: Record<string, unknown>): Promise<RpcAnswer> {
    return this.post({ jsonrpc: "2.0", id: this.next++, method: "tools/call",
      params: { name, arguments: args, ...(meta ? { _meta: meta } : {}) } }, true);
  }
}

/** The body of an answer. An event stream is read until the message with `id` has come, and is then let go: a server SHOULD close the
 *  stream after its answer and need not, and a client has the answer when the event has come. Read to its end, an answer that had come
 *  long ago counted as none: X1 failed a sound tool, and X2 could not grade one that serves without a settlement. */
async function untilAnswered(r: Response, id: unknown): Promise<string> {
  const type = String(r.headers.get("content-type") ?? "");
  if (!type.includes("text/event-stream") || !r.body) return r.text();
  const reader = r.body.getReader(), decoder = new TextDecoder();
  let raw = "";
  for (;;) {
    const { done, value } = await reader.read();
    raw += decoder.decode(value, { stream: !done });
    if (done) return raw;
    // whole events alone: an event ends with an empty line, and half of one is no message yet
    const end = Math.max(raw.lastIndexOf("\n\n"), raw.lastIndexOf("\r\n\r\n"));
    if (end >= 0 && parseRpc(raw.slice(0, end), type, id)) { await reader.cancel().catch(() => undefined); return raw; }
  }
}

/** The JSON-RPC message with `id` from a JSON body or an event stream of `data:` lines. */
export function parseRpc(raw: string, contentType: string, id: unknown): any {
  const pick = (m: any) => (Array.isArray(m) ? m.find((x) => x?.id === id) : m?.id === id ? m : null);
  if (contentType.includes("text/event-stream")) {
    for (const block of raw.split(/\r?\n\r?\n/)) {
      const data = block.split(/\r?\n/).filter((l) => l.startsWith("data:")).map((l) => l.slice(5).trimStart()).join("\n");
      if (!data) continue;
      try { const m = pick(JSON.parse(data)); if (m) return m; } catch { /* not JSON: skip the event */ }
    }
    return null;
  }
  try { return pick(JSON.parse(raw)); } catch { return null; }
}

const isObj = (v: unknown): v is Record<string, any> => !!v && typeof v === "object" && !Array.isArray(v);
const canon = (v: unknown): string => JSON.stringify(v, (_k, x) =>
  isObj(x) ? Object.fromEntries(Object.keys(x).sort().map((k) => [k, x[k]])) : x);
const REQUIRED_FIELDS = ["scheme", "network", "amount", "asset", "payTo"] as const;

/** What is wrong with a payment-required tool result, per specs/transports-v2/mcp.md; empty when nothing is. */
export function paymentRequiredProblems(a: RpcAnswer): string[] {
  if (a.timedOut || a.status === 0) return [`no answer (${a.raw || "timed out"})`];
  if (a.error) return [`answered a JSON-RPC error (${JSON.stringify(a.error).slice(0, 160)}), not a tool result with isError`];
  const r = a.result;
  if (!isObj(r)) return [`HTTP ${a.status} with no JSON-RPC result`];
  const out: string[] = [];
  if (r.isError !== true) out.push("isError is not true");
  const sc = r.structuredContent;
  if (!isObj(sc)) out.push("structuredContent is missing: it MUST carry the PaymentRequired object");
  else {
    if (sc.x402Version !== 2) out.push(`structuredContent.x402Version is ${JSON.stringify(sc.x402Version)}, not 2`);
    if (!isObj(sc.resource) || typeof sc.resource.url !== "string" || !sc.resource.url) {
      out.push("structuredContent.resource.url is missing");
    }
    if (!Array.isArray(sc.accepts) || sc.accepts.length === 0) out.push("structuredContent.accepts is empty or missing");
    else {
      sc.accepts.forEach((x: any, i: number) => {
        const miss = REQUIRED_FIELDS.filter((f) => typeof x?.[f] !== "string" || !x[f]);
        if (miss.length) out.push(`accepts[${i}] lacks ${miss.join(", ")}`);
        if (typeof x?.maxTimeoutSeconds !== "number") out.push(`accepts[${i}].maxTimeoutSeconds is not a number`);
      });
    }
  }
  const c0 = Array.isArray(r.content) ? r.content[0] : undefined;
  if (!isObj(c0) || c0.type !== "text" || typeof c0.text !== "string") {
    out.push("content[0] is not a text item: it MUST carry the PaymentRequired object as JSON");
  } else {
    let parsed: unknown;
    try { parsed = JSON.parse(c0.text); } catch { parsed = undefined; }
    if (parsed === undefined) out.push("content[0].text is not JSON");
    else if (isObj(sc) && canon(parsed) !== canon(sc)) out.push("content[0].text is not the same object as structuredContent");
  }
  return out;
}

/** How an MCP call ended that brought neither a result nor a word: a wait that ran out, a connection that broke, an error or a limit. Null when it said something. */
export function mute(a: RpcAnswer, inASession: boolean): string | null {
  if (a.result !== undefined) return null;
  if (a.timedOut) return "no answer inside the wait";
  if (a.cut) return "the answer broke off";
  return noWord(a.status, { inASession }) ? answered(a.status) : null;
}

/** Runs X1: one unpaid call of the paid tool. Sends no payment. */
export async function checkMcpPaymentRequired(target: McpTarget, opts: McpOptions = {}): Promise<Result[]> {
  return (await unpaidToolCall(target, opts)).results;
}

/** X1 and the unpaid answer it graded, so a caller can grade the offer in it too. */
export async function unpaidToolCall(target: McpTarget, opts: McpOptions = {}):
    Promise<{ results: Result[]; answer: RpcAnswer | null }> {
  const s = new McpSession(target.url, opts.timeoutMs ?? 15_000, opts.fetch ?? fetchNoFollow, opts.operatorPermission, opts.via);
  const moved = (a: RpcAnswer): Result => ({ check: X1, pass: false, status: "unsupported",
    detail: { tool: target.tool, status: a.status, ...redirectDetail(a.status, a.location) } });
  const refused = (a: RpcAnswer): Result => ({ check: X1, pass: false, status: "unsupported",
    detail: { tool: target.tool, method: "POST", reason: a.refused } });
  if (opts.initialize !== false) {
    const init = await s.initialize();
    if (init.refused) return { answer: null, results: [refused(init)] };
    if (isRedirect(init.status)) return { answer: null, results: [moved(init)] };
    const silent = mute(init, false);
    if (silent) {
      return { answer: null, results: [{ check: X1, pass: false, status: "unsupported", detail: { tool: target.tool, status: init.status,
        reason: `initialize got no word: ${silent}, so the tool was not called. ${NO_WORD}` } }] };
    }
    if (!init.result) {
      return { answer: null, results: [{ check: X1, pass: false, status: "fail", detail: {
        error: "the MCP initialize request got no result", status: init.status, answer: init.error ?? init.raw } }] };
    }
  }
  const a = await s.callTool(target.tool, target.arguments ?? {});
  if (a.refused) return { answer: null, results: [refused(a)] };
  if (isRedirect(a.status)) return { answer: null, results: [moved(a)] };
  const silent = mute(a, opts.initialize !== false);
  if (silent) {
    return { answer: null, results: [{ check: X1, pass: false, status: "unsupported", detail: { tool: target.tool, status: a.status,
      reason: `the unpaid tools/call got no word: ${silent}. ${NO_WORD}` } }] };
  }
  const problems = paymentRequiredProblems(a);
  const pass = problems.length === 0;
  return { answer: a, results: [{ check: X1, pass, status: pass ? "pass" : "fail", detail: { tool: target.tool,
    status: a.status, initialized: opts.initialize !== false, is_error: a.result?.isError ?? null,
    accepts: a.result?.structuredContent?.accepts?.length ?? 0,
    ...(pass ? {} : { error: problems.join("; "), answer: a.error ?? a.result ?? a.raw }) } }] };
}

/** The fault cases X2 runs, in order, each with a fresh payment; "duplicate" resends the reference case's payment. */
export const X2_CASES: readonly (Mode | "duplicate")[] = ["reference", "duplicate", "settle_timeout", "settle_502",
  "settle_503", "settle_non_json", "settle_truncated", "settle_pending", "settle_failed"];

const settleCount = (d: Double) => d.calls.filter((c) => c.path === "/settle").length;

/** What a buyer hears after a lost answer, in the suite's own words: never a word of the tool's (XC-468). */
export type HeardAfterLoss = "the tool's result" | "an error that names the payment" | "an error with a new offer" | "an error that does not name the payment"
  | "an error of the protocol" | "no answer inside the wait" | "an answer that is no tool result";
const heard = (a: RpcAnswer, refs: string[], offers: (result: any) => boolean): HeardAfterLoss => {
  if (a.timedOut) return "no answer inside the wait";
  if (a.error) return "an error of the protocol";
  if (!isObj(a.result)) return "an answer that is no tool result";
  if (a.result.isError !== true) return "the tool's result";
  if (offers(a.result)) return "an error with a new offer";
  const text = JSON.stringify(a.result);
  return refs.some((r) => text.includes(r)) ? "an error that names the payment" : "an error that does not name the payment";
};

/** How long X2 waits for one call of the tool before it says "no answer came": FIVE SECONDS MORE than the fifteen that our
 * own paid tool waits for its payment service (ts/mcp/src/charge.ts), and with it every tool that copied that wait. With the
 * two equal, the tool's error for a settlement that never answers arrived a moment after X2 had stopped looking, and a
 * sound tool read "unsupported". Why five: the error follows the tool's own wait within milliseconds on one machine; five
 * seconds are room for a slow one and for a tool behind a front. A tool that waits longer still is told so, with --timeout. */
export const X2_WAIT_MS = 20_000;

/** Runs X2 against an MCP server whose facilitator URL is the double's. */
export async function probeMcpTransport(target: McpTarget, double: Double, opts: McpOptions = {}): Promise<Result[]> {
  const timeoutMs = opts.timeoutMs ?? X2_WAIT_MS;
  const s = new McpSession(target.url, timeoutMs, opts.fetch ?? fetchNoFollow, opts.operatorPermission, opts.via);
  const init = await s.initialize();
  if (init.refused) {
    return [{ check: X2, pass: false, status: "unsupported", detail: { method: "POST", reason: init.refused } }];
  }
  const unpaid = init.result ? await s.callTool(target.tool, target.arguments ?? {}) : init;
  const sc = unpaid.result?.structuredContent ?? (() => {
    try { return JSON.parse(unpaid.result?.content?.[0]?.text ?? ""); } catch { return null; }
  })();
  const want: readonly string[] = opts.network ? [opts.network] : NETWORKS;
  let accepted: any;
  for (const n of want) {
    accepted = sc?.accepts?.find((x: any) => x?.scheme === "exact" && x?.network === n);
    if (accepted) break;
  }
  if (unpaid.result?.isError !== true || !accepted) {
    return [{ check: X2, pass: false, status: "unsupported", detail: { error: "the unpaid tool call did not answer a "
      + `payment-required tool result with an exact offer on ${want.join(" or ")}`, answer: unpaid.error ?? unpaid.result ?? unpaid.raw } }];
  }
  // XC-157: an offer the signer may not use, or a host off loopback without the operator's permission: nothing is sent.
  const notPaid = whyNotPaid(accepted, target.url, opts.operatorPermission);
  if (notPaid) {
    return [{ check: X2, pass: false, status: "unsupported", detail: { network: accepted.network, reason: notPaid } }];
  }
  const cases: Record<string, unknown> = {};
  const noAnswer = (where: string[]) => `no answer came from the tool inside ${timeoutMs} ms in: ${where.join(", ")}. That is no pass `
    + "and no failure: the check can't tell an answer that is held back from one that comes later. The wait is --timeout (timeoutMs "
    + "in the library): give it more seconds than your tool waits for its payment service, and run again";
  const errors: string[] = [];
  // XC-499: the cases in which no answer came at all, and those in which the tool's error carried a new offer
  const silent: string[] = [], again: string[] = [], wordless: string[] = [];
  const offers = (result: any): boolean => {
    if (result?.isError !== true) return false;
    const said = result.structuredContent ?? (() => { try { return JSON.parse(result.content?.[0]?.text ?? ""); } catch { return null; } })();
    return Array.isArray(said?.accepts) && said.accepts.length > 0;
  };
  let first: Record<string, unknown> | null = null, bought = "", control: string | null = null;
  /** What a buyer gets for its money: the answer's content and the transaction that paid for it. */
  const goods = (result: any): string => JSON.stringify([result?.content, result?.structuredContent, result?._meta?.["x402/payment-response"]?.transaction]);
  for (const c of X2_CASES) {
    const payload: Record<string, unknown> = c === "duplicate" && first ? first : freshPayload(accepted);
    if (c === "reference") first = payload;
    double.mode = c === "duplicate" ? "reference" : c;
    const before = { settles: settleCount(double), ok: double.successes.length };
    const callsBefore = double.calls.length;
    const a = await s.callTool(target.tool, target.arguments ?? {}, { "x402/payment": testPayment({
      x402Version: 2, resource: sc.resource, accepted, payload }) });
    await new Promise((ok) => setTimeout(ok, 100));
    const served = !!a.result && a.result.isError !== true;
    const pr = a.result?._meta?.["x402/payment-response"];
    const row = { served, timed_out: a.timedOut, rpc_error: a.error?.code ?? null, is_error: a.result?.isError ?? null,
      settle_calls: settleCount(double) - before.settles, charged: double.successes.length - before.ok,
      payment_response: pr ?? null, ...(c === "reference" || c === "duplicate" ? {} : { offers_again: offers(a.result) }) };
    cases[c] = row;
    // "No answer" is the call that ran into the wait, and nothing else: an answer that came and is no tool result (a plain 500, an
    // error, a connection that was dropped) served nothing, and is judged as before.
    if (c === "reference" && a.timedOut) {
      // The good call itself got no answer inside the wait: a tool that works longer than that is not a faulty one, whether it had
      // called its payment service by then or not, and no case after it could be judged. Nothing more is sent.
      double.mode = "reference";
      return [{ check: X2, pass: false, status: "unsupported", detail: { tool: target.tool, network: accepted.network, cases, reason: noAnswer(["reference"]) } }];
    }
    // The good call got an error, a limit or a cut line: nothing is known of what the tool gives for a payment, and without that answer the same payment
    // sent again can't be held against it. The cases after it have payments of their own, and what they show is judged as always.
    const silentControl = c === "reference" ? mute(a, true) : null;
    if (silentControl && row.charged <= 1) {
      control = `reference (${silentControl}${row.charged ? ", after the payment had settled" : ""})`;
      wordless.push(control);
      continue;
    }
    if (c === "duplicate" && control) continue;
    // XC-157: the reference call is X2's control; refused before any facilitator call, no settle fault below would be
    // reached, so X2 is not graded.
    if (c === "reference" && refusedBeforeFacilitator(served, facilitatorCallsSince(double.calls, callsBefore))) {
      double.mode = "reference";
      return [{ check: X2, pass: false, status: "unsupported", detail: { network: accepted.network, cases, reason: REFUSED } }];
    }
    if (c === "reference") {
      if (!served) errors.push(`reference: a settled payment got no tool result (${JSON.stringify(a.error ?? a.result ?? a.raw).slice(0, 160)})`);
      else if (row.settle_calls < 1) errors.push("reference: the tool result came back but the server never called /settle");
      else if (pr?.success !== true || typeof pr?.transaction !== "string" || !pr.transaction) {
        errors.push("reference: the tool result has no _meta[\"x402/payment-response\"] with success true and the transaction");
      } else bought = goods(a.result);
    } else if (c === "duplicate" && served && row.settle_calls === 0 && goods(a.result) === bought) {
      // The answer that this very payment bought, out of the tool's record, with its own receipt: nothing was charged and nothing given away anew.
      // R18 and R35 ask a shop for no less.
      cases[c] = { ...row, stored_answer: true };
    } else if (served) {
      errors.push(`${c}: the tool result was returned`);
    } else if (a.timedOut) {
      silent.push(c);   // no answer inside the wait: that is not "nothing was served"
    } else if (facilitatorCallsSince(double.calls, callsBefore).verify + row.settle_calls === 0 && (noWord(a.status, { inASession: true }) || (!a.result && !a.error))) {
      wordless.push(`${c} (${a.status >= 200 && a.status < 300 ? "an answer without a result or an error" : answered(a.status)})`);   // nobody was asked, and the tool said nothing
    } else if (c !== "duplicate" && offers(a.result)) {
      again.push(c);
    }
  }
  // XC-468: the settlement is made, its answer is lost on the way to the tool, and the same payment comes once more: R18's third case, on
  // the MCP transport. TOLD and never graded: no verdict above or below looks at it.
  const payload = freshPayload(accepted), refs = [doubleTransaction(payload), paymentRef(payload)].filter(Boolean);
  const pay = () => s.callTool(target.tool, target.arguments ?? {}, { "x402/payment": testPayment({ x402Version: 2, resource: sc.resource, accepted, payload }) });
  const settledBefore = double.successes.length;
  double.mode = "reference";
  double.onSettled = async () => {};
  const atOnce = await pay();
  double.onSettled = undefined;
  const settled = double.successes.length - settledBefore;
  const lostAnswer = settled === 0 ? { settled, note: "the tool did not settle this payment, so no answer was lost" }
    : { settled, at_once: heard(atOnce, refs, offers), the_same_payment_again: heard(await pay(), refs, offers) };
  const offered = [lostAnswer.at_once, lostAnswer.the_same_payment_again].includes("an error with a new offer");
  // What a buyer hears after a settle that gave no clear yes is TOLD and not graded: until 2.2.0 our own example for a paid tool made
  // that offer. The buyer may have paid by then, and one who takes the offer can pay twice.
  const warnings = [
    ...(again.length === 0 ? [] : [`after a settle that gave no clear yes the tool's error carries a new offer (${again.join(", ")}): the buyer may have `
      + "paid, and one who takes the offer can pay twice. Told, not graded"]),
    ...(offered ? ["the payment went through, the answer of the payment service was lost, and the tool's error carries a new offer: the buyer has paid, and one who "
      + "takes the offer can pay twice. Told, not graded"] : [])];
  const told = { after_a_lost_answer: lostAnswer, ...(again.length === 0 ? {} : { told: { new_offer_after_no_clear_yes: again } }),
    ...(warnings.length ? { warnings } : {}) };
  if (errors.length === 0 && silent.length > 0) {
    return [{ check: X2, pass: false, status: "unsupported", detail: { tool: target.tool, network: accepted.network, cases, ...told,
      reason: noAnswer(silent) } }];
  }
  if (errors.length === 0 && wordless.length > 0) {
    return [{ check: X2, pass: false, status: "unsupported", detail: { tool: target.tool, network: accepted.network, cases, ...told,
      reason: `the tool gave neither a result nor a refusal to: ${wordless.join(", ")}. ${NO_WORD}` } }];
  }
  const pass = errors.length === 0;
  return [{ check: X2, pass, status: pass ? "pass" : "fail", detail: { tool: target.tool, network: accepted.network,
    cases, ...told, ...(pass ? {} : { error: errors.join("; ") }) } }];
}
