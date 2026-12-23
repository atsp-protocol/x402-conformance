// Every 429 and 503 of the hosted server is built here (XC-360), so that a caller who is refused is told the same three
// things each time, in the JSON body and as headers: whether anything ran, when to come back, and an id to quote.
// The front Worker has the same function in deploy/cloudflare/mcp-container/src/front.mjs; ts/mcp/test/refusal.test.ts
// holds the two equal, and tests/test_refusal_answers.py that no 429 and no 503 is written anywhere else.
import { AsyncLocalStorage } from "node:async_hooks";
import { randomBytes } from "node:crypto";
import type { ServerResponse } from "node:http";

export const LIMITED = 429;
export const BUSY = 503;
/** Where a tool's result carries the facts of a refusal. */
export const REFUSAL_META = "x402-conformance/refusal";
const FORM = /^[0-9a-f]{32}$/;

/** The id of a request: the one it came with when that has the form, else sixteen random bytes. It holds nothing of the
 * caller and decides nothing: it is never read to count, to admit or to identify. */
export const requestId = (sent?: unknown): string => typeof sent === "string" && FORM.test(sent) ? sent : randomBytes(16).toString("hex");

/** The id of the request in whose course the code runs. */
export const requestIds = new AsyncLocalStorage<string>();

export interface Refused {
  /** What went wrong, for a person. */
  error: string;
  /** What did not happen, in words. */
  notDone: string;
  /** false: nothing ran. null: it was passed on and no answer came, so nobody can say. */
  ran?: false | null;
  retryAfterS: number;
  id?: string;
}
export interface Refusal { status: number; headers: Record<string, string>; body: Record<string, unknown> }

/** The three facts by themselves, for an answer that is no HTTP refusal: a tool's result. */
export const facts = (r: Refused) => ({ ran: r.ran === null ? null : false, not_done: r.notDone, retry_after_s: r.retryAfterS,
  request_id: r.id ?? requestIds.getStore() ?? requestId() });

/** One refusal. With `rpc` the error is a JSON-RPC one and carries the facts in its data as well, where such a client looks. */
export function refusal(status: number, r: Refused, more: { rpc?: number; fields?: object } = {}): Refusal {
  const f = facts(r);
  return { status,
    headers: { "content-type": "application/json", "cache-control": "no-store", "retry-after": String(f.retry_after_s),
      "x-request-id": f.request_id, "x-ran": f.ran === null ? "unknown" : "false" },
    body: { ...(more.rpc === undefined ? { error: r.error } : { jsonrpc: "2.0", error: { code: more.rpc, message: r.error, data: f }, id: null }),
      ...more.fields, ...f } };
}

export function sendRefusal(res: ServerResponse, r: Refusal): void {
  res.writeHead(r.status, r.headers);
  res.end(JSON.stringify(r.body));
}
