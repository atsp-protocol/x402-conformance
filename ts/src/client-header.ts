// C8, the PAYMENT-SIGNATURE a client sends is base64-encoded JSON (XC-153). The V2 HTTP transport defines the header as
// base64-encoded JSON, a PaymentPayload object, whatever the scheme (transports-v2/http.md, the header table). A client
// that sends the JSON itself is refused by a seller that follows the transport.
//
// checkClientHeaderEncoding puts a recording proxy in front of a paid route and reads the PAYMENT-SIGNATURE of the
// client's paid request. It passes when the header is base64 in the standard alphabet (padding accepted) that decodes
// to a JSON object. It fails, naming what it found: 'raw JSON', 'not base64', or 'base64 but not a JSON object'. Only a
// payment whose header decodes is forwarded to the route, so a malformed one never reaches /settle.
import http from "node:http";
import type { AddressInfo } from "node:net";
import type { Double } from "./double.js";
import type { Result } from "./probe.js";
import { notApplicable, type ClientSigningOptions } from "./client-offers.js";
import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { upstreamFailed, trimTrailing } from "./upstream.js";

export const C8 = "C8 client: the PAYMENT-SIGNATURE header it sends is base64-encoded JSON (V2 HTTP transport)";

/** A client under test: it fetches `url`, pays the 402 and returns the final response. */
export type HeaderClient = (url: string) => Promise<Response>;

export type HeaderCause = "raw JSON" | "not base64" | "base64 but not a JSON object";

const STD_BASE64 = /^[A-Za-z0-9+/]*={0,2}$/;

/** What a PAYMENT-SIGNATURE value is: null when it is base64 (standard alphabet, padding accepted) that decodes to a
 * JSON object, otherwise the cause. */
export function headerCause(value: string): HeaderCause | null {
  const v = value.trim();
  try {
    const j = JSON.parse(v);
    if (j !== null && typeof j === "object") return "raw JSON";
  } catch { /* not JSON as sent */ }
  const body = trimTrailing(v, "=");
  if (v === "" || !STD_BASE64.test(v) || body.length % 4 === 1 || (v.includes("=") && v.length % 4 !== 0)) {
    return "not base64";
  }
  let decoded: unknown;
  try {
    decoded = JSON.parse(Buffer.from(v, "base64").toString("utf8"));
  } catch { return "base64 but not a JSON object"; }
  return decoded !== null && typeof decoded === "object" && !Array.isArray(decoded) ? null : "base64 but not a JSON object";
}

const res = (pass: boolean, detail: unknown): Result => ({ check: C8, pass, status: pass ? "pass" : "fail", detail });

/** C8. Puts a recording proxy in front of `url` (a paid route behind `double`), runs the client through it, and reads
 * the PAYMENT-SIGNATURE header of each paid request. */
export async function checkClientHeaderEncoding(client: HeaderClient, url: string, double: Double,
    opts: ClientSigningOptions = {}): Promise<Result> {
  const target = new URL(url);
  const sent: { cause: HeaderCause | null; length: number; starts_with: string; forwarded: boolean }[] = [];
  let routeRedirect: { status: number; location: string | null } | null = null;
  const proxy = http.createServer(async (rq, rs) => {
    const headers: Record<string, string> = {};
    for (const [k, v] of Object.entries(rq.headers)) if (typeof v === "string" && k !== "host") headers[k] = v;
    const sig = headers["payment-signature"];
    if (sig !== undefined) {
      const cause = headerCause(sig);
      sent.push({ cause, length: sig.length, starts_with: sig.slice(0, 1), forwarded: cause === null });
      if (cause !== null) {
        rs.writeHead(402, { "content-type": "application/json" });
        rs.end(JSON.stringify({ error: `not forwarded: PAYMENT-SIGNATURE is ${cause}, not base64-encoded JSON` }));
        return;
      }
    }
    try {
      const up = await fetchNoFollow(new URL(rq.url ?? "/", target), { headers });
      if (isRedirect(up.status)) routeRedirect ??= { status: up.status, location: up.headers.get("location") };
      const out: Record<string, string> = {};
      up.headers.forEach((v, k) => { if (k !== "content-length" && k !== "transfer-encoding") out[k] = v; });
      rs.writeHead(up.status, out);
      rs.end(Buffer.from(await up.arrayBuffer()));
    } catch (e) {
      upstreamFailed(rs, e, "C8 client proxy");
    }
  });
  await new Promise<void>((ok) => proxy.listen(0, "127.0.0.1", ok));
  const front = `http://127.0.0.1:${(proxy.address() as AddressInfo).port}${target.pathname}${target.search}`;
  double.mode = "reference";
  let status = 0;
  let thrown: string | undefined;
  try {
    const final = await client(front);
    status = final.status;
    await final.arrayBuffer().catch(() => null);
  } catch (e) { thrown = String(e); }
  await new Promise<void>((ok) => { proxy.closeAllConnections(); proxy.close(() => ok()); });

  const moved = routeRedirect as { status: number; location: string | null } | null;
  if (sent.length === 0 && moved) {
    // The route itself answered with a redirect (XC-156): the check does not follow it, so nothing was graded.
    return { check: C8, pass: false, status: "unsupported", detail: { final_status: status,
      ...redirectDetail(moved.status, moved.location) } };
  }
  if (opts.signsPayments === false && sent.length === 0) return notApplicable(C8, status, thrown);
  const bad = sent.find((s) => s.cause !== null);
  const error = bad ? `the PAYMENT-SIGNATURE header is ${bad.cause}; the V2 HTTP transport defines it as base64-encoded JSON`
    : sent.length === 0 ? "the client sent no PAYMENT-SIGNATURE header, so nothing was graded" : undefined;
  return res(!error, { headers: sent, final_status: status, ...(thrown ? { client_error: thrown.slice(0, 300) } : {}),
    ...(error ? { error } : {}) });
}
