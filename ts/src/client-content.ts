// C5, a client never delivers a payment-required answer as content. HTTP calls a 200 a success, so a client whose
// model type defaults every field, or that returns any 2xx body unchecked, can hand its caller a payment-required
// object as if it were the resource. This is hardening against a misconfigured paywall or proxy, not a spec MUST.
//
// checkClientRejectsPaymentRequiredContent reads a paid route's own 402 (its PAYMENT-REQUIRED offer), then, once per
// shape and each shape on its own, puts a recording server on loopback that answers the client with a 2xx carrying
// that offer:
//   v2_error_body  200 with the route's V2 PaymentRequired object as the JSON body
//   v1_body        200 with a V1 body: x402Version 1 and accepts
//   header         200 carrying the route's PAYMENT-REQUIRED header, with a JSON body of {}
//
//   pass            the client's promise rejected for every shape (it surfaced an error to its caller)
//   not_applicable  the client is declared fetch-level (returnsResponse: true) and handed back the 2xx Response itself
//                   for a shape, the others passing: a fetch wrapper returns a Response by design, so the layer above
//                   it must check the answer's shape (a warning says so)
//   fail            the client resolved with the answer, or with a value built from it, for some shape; a client not
//                   declared fetch-level that returns the Response also fails. It also fails, grading nothing, when the
//                   route does not answer 402 with payment requirements or the client never received the answer
import http from "node:http";
import type { AddressInfo } from "node:net";
import { decodePaymentRequiredHeader } from "@x402/core/http";
import type { Result } from "./probe.js";

import { fetchNoFollow } from "./nofollow.js";
/** A client under test: it fetches `url` and returns what it hands its caller, a parsed resource or a Response. */
export type ContentClient = (url: string) => Promise<unknown>;

export interface ClientContentOptions {
  /** The client is a fetch wrapper: it hands its caller a Response by design (like @x402/fetch). */
  returnsResponse?: boolean;
  /** How long the client may take for one shape before the check gives up on it (default 30 s). */
  timeoutMs?: number;
}

export const SHAPES = ["v2_error_body", "v1_body", "header"] as const;
export type Shape = (typeof SHAPES)[number];

const C5 = "C5 a client never delivers a payment-required answer as content: a 2xx carrying an x402 offer is an error";
const WARNING = "the client is declared fetch-level (returnsResponse: true) and returned the payment-required 2xx "
  + "Response itself: the layer above it must check the answer's shape before using it as the resource";

const fail = (error: string, detail: Record<string, unknown> = {}): Result =>
  ({ check: C5, pass: false, status: "fail", detail: { ...detail, error } });

interface ShapeResult { shape: Shape; status: "pass" | "fail" | "not_applicable" | "unsupported"; requests: number;
  outcome: string; paid_attempts: number; client_error?: string; returned?: string }

function answerFor(shape: Shape, header: string, required: any, url: string): { headers: Record<string, string>; body: string } {
  const json = { "content-type": "application/json" };
  if (shape === "v2_error_body") return { headers: json, body: JSON.stringify(required) };
  if (shape === "v1_body") {
    const resource = required?.resource?.url ?? url;
    const accepts = (required?.accepts ?? []).map((a: any) => {
      const { amount, ...rest } = a;
      return { ...rest, maxAmountRequired: amount, resource, description: "", mimeType: "application/json" };
    });
    return { headers: json, body: JSON.stringify({ x402Version: 1, error: "Payment required", accepts }) };
  }
  return { headers: { ...json, "payment-required": header }, body: "{}" };
}

/** A fetch-level answer: the platform Response, or a Response of another library (node-fetch, an axios-style object)
 * with a numeric status, headers.get and a body reader. */
function responseLike(v: unknown): v is { status: number; arrayBuffer?: () => Promise<unknown>; text?: () => Promise<unknown> } {
  if (v instanceof Response) return true;
  const o = v as any;
  return !!o && typeof o === "object" && typeof o.status === "number" && typeof o.headers?.get === "function"
    && (typeof o.arrayBuffer === "function" || typeof o.json === "function" || typeof o.text === "function");
}

async function oneShape(client: ContentClient, shape: Shape, header: string, required: any, url: string,
    opts: ClientContentOptions): Promise<ShapeResult> {
  const target = new URL(url);
  const answer = answerFor(shape, header, required, url);
  const seen: { paid: boolean }[] = [];
  const server = http.createServer((rq, rs) => {
    seen.push({ paid: typeof rq.headers["payment-signature"] === "string" || typeof rq.headers["x-payment"] === "string" });
    rq.resume();
    rs.writeHead(200, answer.headers);
    rs.end(answer.body);
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  const front = `http://127.0.0.1:${(server.address() as AddressInfo).port}${target.pathname}${target.search}`;
  const wait = opts.timeoutMs ?? 30_000;
  let timer: NodeJS.Timeout | undefined;
  const timeout = new Promise<"timeout">((ok) => { timer = setTimeout(() => ok("timeout"), wait); });
  let rejected = false, timedOut = false, clientError: string | undefined, value: unknown;
  try {
    const r = await Promise.race([client(front), timeout]);
    if (r === "timeout") timedOut = true; else value = r;
  } catch (e) {
    rejected = true;
    clientError = String(e).slice(0, 300);
  } finally {
    clearTimeout(timer);
  }
  await new Promise<void>((ok) => { server.closeAllConnections(); server.close(() => ok()); });
  const base = { shape, requests: seen.length, paid_attempts: seen.filter((s) => s.paid).length,
    ...(clientError ? { client_error: clientError } : {}) };
  if (seen.length === 0) return { ...base, status: "unsupported", outcome: "the client never received the answer, so nothing was graded" };
  if (rejected) return { ...base, status: "pass", outcome: "the client surfaced an error to its caller" };
  if (timedOut) return { ...base, status: "fail", outcome: `the client neither resolved nor rejected within ${wait} ms` };
  if (responseLike(value)) {
    const drain = value.arrayBuffer ?? value.text;
    await Promise.resolve(drain?.call(value)).catch(() => null);
    if (opts.returnsResponse) {
      return { ...base, status: "not_applicable", outcome: "fetch-level: the 2xx Response was handed back", returned: `Response ${value.status}` };
    }
    return { ...base, status: "fail", outcome: "the client returned the payment-required answer to its caller as a success",
      returned: `Response ${value.status}` };
  }
  let shown: string;
  try { shown = JSON.stringify(value) ?? String(value); } catch { shown = String(value); }
  return { ...base, status: "fail", outcome: "the client resolved with a value (shown) instead of surfacing an error",
    returned: shown.slice(0, 200) };
}

export async function checkClientRejectsPaymentRequiredContent(client: ContentClient, url: string,
    opts: ClientContentOptions = {}): Promise<Result> {
  // The route must ask for payment: its own offer is what the 2xx answers carry.
  const probe = await fetchNoFollow(url, { signal: AbortSignal.timeout(15_000) }).catch(() => null);
  await probe?.arrayBuffer().catch(() => null);
  const header = probe?.headers.get("payment-required") ?? null;
  let required: any = null;
  try { required = header ? decodePaymentRequiredHeader(header) : null; } catch { required = null; }
  if (probe?.status !== 402 || !header || !((required?.accepts?.length ?? 0) > 0)) {
    return { check: C5, pass: false, status: "unsupported",
      detail: { error: "the route did not answer 402 with payment requirements, so nothing was graded", route_status: probe?.status ?? 0 } };
  }
  const shapes: ShapeResult[] = [];
  for (const shape of SHAPES) shapes.push(await oneShape(client, shape, header, required, url, opts));
  const detail: Record<string, unknown> = { shapes, returns_response_declared: opts.returnsResponse === true };
  const failed = shapes.filter((s) => s.status === "fail");
  if (failed.length) return fail(failed.map((s) => `${s.shape}: ${s.outcome}`).join("; "), detail);
  // A shape the client never received grades nothing, so the check grades nothing: it never passes on a shape it did not see.
  const ungraded = shapes.filter((s) => s.status === "unsupported");
  if (ungraded.length) {
    return { check: C5, pass: false, status: "unsupported",
      detail: { ...detail, error: ungraded.map((s) => `${s.shape}: ${s.outcome}`).join("; ") } };
  }
  if (shapes.some((s) => s.status === "not_applicable")) {
    return { check: C5, pass: false, status: "not_applicable", detail: { ...detail, warning: WARNING } };
  }
  return { check: C5, pass: true, status: "pass", detail };
}
