// R31: duplicate or conflicting payment headers are refused before any facilitator settlement. Two PAYMENT-SIGNATURE
// header lines (a valid payment with a malformed one, an empty one, or two different valid payments) must get a
// 400/402 structured error, never content, a 5xx or a /settle call.
import http from "node:http";
import https from "node:https";
import { randomBytes } from "node:crypto";
import { decodePaymentRequiredHeader, decodePaymentResponseHeader } from "@x402/core/http";
import { NETWORKS, type Double } from "./double.js";
import { refuseRoute, routeInit, type Result, type RouteRequest } from "./probe.js";
import { noteRequest } from "./request-lines.js";
import { fetchNoFollow, hostOf, isRedirect, redirectDetail } from "./nofollow.js";
import { answered, isLimit, NO_WORD } from "./no-word.js";
import { encodePaymentSignatureHeader, signedExactPayload, whyNotPaid, type OperatorPermission } from "./signer.js";

export const R31 = "R31 duplicate or conflicting PAYMENT-SIGNATURE headers are refused with a structured 4xx before /settle";
export interface DuplicateHeaderOptions extends OperatorPermission, RouteRequest {
  network?: string;
  timeoutMs?: number;
}
/** How much of an answer is read: the whole of any error text. The result quotes its first 400 characters. */
const BODY_MAX = 1 << 20;
const served = (s: number) => s >= 200 && s < 300;
const res = (pass: boolean, status: Result["status"], detail: unknown): Result => ({ check: R31, pass, status, detail });
const payloadFor = (accepted: any) => String(accepted.network).startsWith("eip155:")
  ? signedExactPayload(accepted) : { transaction: randomBytes(160).toString("base64") };

export function rawRequest(urlStr: string, values: string[], method: string, body: string | undefined, timeout: number): Promise<{ status: number; headers: Record<string, string>; body: string; error?: string }> {
  const u = new URL(urlStr);
  return new Promise((resolve) => {
    const headers: Record<string, string | string[]> = { ...routeInit({ method, body }).headers };
    headers["PAYMENT-SIGNATURE"] = values;
    const line = noteRequest(method, urlStr, Object.entries(headers).flatMap(([k, v]) => [v].flat().map((x): [string, string] => [k, x])), Buffer.byteLength(body ?? ""));
    const rq = (u.protocol === "https:" ? https.request : http.request)({ hostname: hostOf(u), port: u.port, path: u.pathname + u.search, method, headers }, (rs) => {
      let data = "";
      rs.setEncoding("utf8");
      rs.on("data", (c) => { if (data.length < BODY_MAX) data += c; });
      rs.on("error", (e) => { line.failed("the answer broke off"); resolve({ status: 0, headers: {}, body: "", error: `the answer broke off: ${String(e).slice(0, 120)}` }); });
      rs.on("end", () => {
        const hs: Record<string, string> = {};
        for (const [k, v] of Object.entries(rs.headers)) if (typeof v === "string") hs[k.toLowerCase()] = v;
        line.answered(rs.statusCode ?? null, Object.entries(hs), data);
        resolve({ status: rs.statusCode ?? 0, headers: hs, body: data });
      });
    });
    rq.setTimeout(timeout, () => rq.destroy(new Error("timeout")));
    rq.on("error", (e) => { line.failed("no answer"); resolve({ status: 0, headers: {}, body: "", error: String(e).slice(0, 160) }); });
    if (body !== undefined) rq.write(body);
    rq.end();
  });
}
function structuredError(r: { headers: Record<string, string>; body: string }): boolean {
  try {
    const pr = r.headers["payment-required"] ? decodePaymentRequiredHeader(r.headers["payment-required"]) as any : null;
    if (pr && typeof pr.error === "string" && pr.error.trim()) return true;
  } catch { /* fall through to body */ }
  try {
    const b = JSON.parse(r.body);
    return !!b && typeof b === "object" && typeof b.error === "string" && b.error.trim().length > 0;
  } catch { return false; }
}

/** The payment header twice, in the five ways that this check sends it. R52 sends the same to a proxy and to the shop behind it. */
export const twicePaid = (valid: string, other: string): [string, string[]][] => [
  ["valid_then_malformed", [valid, "not-base64!!"]],
  ["malformed_then_valid", ["not-base64!!", valid]],
  ["empty_then_valid", ["", valid]],
  ["two_different_valid", [valid, other]],
  ["identical_valid", [valid, valid]],
];

export async function probeDuplicateHeaders(url: string, double: Double, opts: DuplicateHeaderOptions = {}): Promise<Result[]> {
  refuseRoute(url, opts);
  const timeout = opts.timeoutMs ?? 15_000;
  const first = await fetchNoFollow(url, { ...routeInit({ method: opts.method, body: opts.body }), signal: AbortSignal.timeout(timeout) }).catch(() => null);
  await first?.arrayBuffer().catch(() => {});
  if (first && isRedirect(first.status)) return [res(false, "unsupported", { status: first.status, ...redirectDetail(first.status, first.headers.get("location")) })];
  const ph = first?.headers.get("payment-required");
  let required: any = null;
  try { required = ph ? decodePaymentRequiredHeader(ph) : null; } catch { required = null; }
  const want = opts.network ? [opts.network] : [...NETWORKS];
  const accepted = required?.accepts?.find((a: any) => a.scheme === "exact" && want.includes(a.network));
  if (first?.status !== 402 || !accepted) return [res(false, "unsupported", { status: first?.status ?? null,
    error: "the route did not answer 402 with an exact offer on a gradable network" })];
  const notPaid = whyNotPaid(accepted, url, opts.operatorPermission);
  if (notPaid) return [res(false, "unsupported", { network: accepted.network, reason: notPaid })];
  const sign = () => encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted,
    payload: payloadFor(accepted) } as any);
  const valid = sign();
  const other = sign();
  const cases = twicePaid(valid, other);
  const results: Record<string, unknown> = {};
  const problems: string[] = [];
  const open: string[] = [];   // cases whose answer was a no-word limit (408/425/429): not graded, no pass while one is open
  const method = (opts.method ?? "GET").toUpperCase();
  double.mode = "reference";
  for (const [name, values] of cases) {
    const before = double.calls.length;
    const r = await rawRequest(url, values, method, opts.body, timeout);
    const settleCalls = double.calls.slice(before).filter((c) => c.path === "/settle").length;
    const verifyCalls = double.calls.slice(before).filter((c) => c.path === "/verify").length;
    const okStatus = r.status === 400 || r.status === 402;
    const structured = structuredError(r);
    const success = !!r.headers["payment-response"] && (() => { try { return (decodePaymentResponseHeader(r.headers["payment-response"]) as any)?.success === true; } catch { return false; } })();
    // Served, a /settle call or a success header is a failure whatever the status (judged first). Otherwise a limit (408/425/429)
    // that serves nothing is no word: the two headers were not refused in words, but not by the server's fault, so it is not graded.
    const faulted = served(r.status) || settleCalls > 0 || success;
    const limit = !faulted && isLimit(r.status);
    results[name] = { status: r.status, body: r.body.slice(0, 400), error: r.error ?? null, settle_calls: settleCalls, verify_calls: verifyCalls,
      structured_error: structured, success_header: success, ...(limit ? { no_word: true } : {}) };
    if (limit) { open.push(name); continue; }
    if (!okStatus) problems.push(`${name}: got HTTP ${r.status}, not 400 or 402`);
    if (!structured) problems.push(`${name}: no structured error`);
    if (settleCalls > 0) problems.push(`${name}: called /settle ${settleCalls} time(s)`);
    if (served(r.status)) problems.push(`${name}: served content`);
    if (success) problems.push(`${name}: reported a successful PAYMENT-RESPONSE`);
  }
  if (!problems.length && open.length) {   // no real fault, but a limit stood in the place of a refusal: no pass while one is open
    return [res(false, "unsupported", { network: accepted.network, cases: results,
      no_word_from: open.map((name) => `${name} got ${answered((results[name] as any).status)}`), reason: NO_WORD })];
  }
  return [res(problems.length === 0, problems.length ? "fail" : "pass", { network: accepted.network, cases: results,
    ...(problems.length ? { error: problems.join("; ") } : {}) })];
}
