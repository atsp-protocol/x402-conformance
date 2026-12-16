// R29: an unpaid request must not execute the protected handler. R0 checks that it gets 402; this observability
// check asks the server's own execution counter before and after the unpaid request and requires it not to move.
// Without a counter the check is unsupported (the protocol boundary cannot see handler side effects).
import { refuseRoute, type Result, type RouteRequest } from "./probe.js";
import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import type { OperatorPermission } from "./signer.js";

export const R29 = "R29 an unpaid request is answered 402 without executing the protected handler";
export interface UnpaidExecutionOptions extends OperatorPermission, RouteRequest {
  executed?: () => number | Promise<number>;
  timeoutMs?: number;
}
const served = (s: number) => s >= 200 && s < 300;
const res = (pass: boolean, status: Result["status"], detail: unknown): Result => ({ check: R29, pass, status, detail });

export async function probeUnpaidExecution(url: string, opts: UnpaidExecutionOptions = {}): Promise<Result[]> {
  refuseRoute(url, opts);
  if (typeof opts.executed !== "function") {
    return [res(false, "unsupported", { reason: "the server exposes no execution counter, so handler execution on an unpaid request cannot be observed" })];
  }
  const timeout = opts.timeoutMs ?? 15_000;
  const method = (opts.method ?? "GET").toUpperCase();
  const init: RequestInit = opts.body === undefined ? { method } : { method, headers: { "content-type": "application/json" }, body: opts.body };
  const before = await opts.executed();
  let status = 0; let location: string | null = null; let error: string | null = null;
  try {
    const r = await fetchNoFollow(url, { ...init, signal: AbortSignal.timeout(timeout) });
    status = r.status; location = r.headers.get("location");
    await r.arrayBuffer();
  } catch (e) { error = String(e).slice(0, 160); }
  const after = await opts.executed();
  if (isRedirect(status)) return [res(false, "unsupported", { status, ...redirectDetail(status, location) })];
  const moved = after - before;
  const problems: string[] = [];
  if (served(status)) problems.push(`an unpaid request was served (HTTP ${status})`);
  else if (status !== 402) problems.push(`an unpaid request got HTTP ${status || 0}, not 402`);
  if (moved !== 0) problems.push(`the handler executed ${moved} time(s) on an unpaid request`);
  return [res(problems.length === 0, problems.length ? "fail" : "pass",
    { status, executed_before: before, executed_after: after, executed_delta: moved, ...(error ? { error } : {}),
      ...(problems.length ? { problems } : {}) })];
}
