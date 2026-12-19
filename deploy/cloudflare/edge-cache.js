// Edge caching (XC-290): answers that are the same for every caller are kept at Cloudflare's edge for a short time,
// so a surge on them costs nothing behind the edge. The rules, as pure functions both Workers use:
//   the Range: every GET answer (its 402s included: they are static and identical for every caller by design), keyed
//     by path and a digest of the Range's answer table, so a new table is never served an old answer; 300 s.
//   the MCP surface: tools/call of x402_explain_check (keyed by check id) and of x402_check_payment_required (keyed by
//     target URL), each with the suite version, 60 s; the result only, re-stamped with each caller's JSON-RPC id.
// Never cached: an isError result, a check whose target did not itself answer 402 (a 429, a 5xx, a refusal or a network
// error), the paid full run, anything that is not tools/call, and any answer that is not HTTP 200 from the origin.

export const RANGE_TTL_S = 300;
export const MCP_TTL_S = 60;
export const MCP_CACHEABLE = { x402_explain_check: "id", x402_check_payment_required: "url" };
const KEY_HOST = "https://edge-cache.x402-conformance.internal";

export async function sha256Hex(text) {
  const d = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(d)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

/** The Range's cache key: the path and the table digest. */
export function rangeKey(path, tableDigest) {
  return new Request(`${KEY_HOST}/range/${tableDigest.slice(0, 16)}${path}`);
}

/** The MCP cache key for one JSON-RPC message, or null when it must not be cached. */
export async function mcpKey(msg, suiteVersion) {
  if (!msg || typeof msg !== "object" || Array.isArray(msg) || msg.method !== "tools/call") return null;
  const name = msg.params?.name;
  const field = Object.prototype.hasOwnProperty.call(MCP_CACHEABLE, name) ? MCP_CACHEABLE[name] : null;
  const value = field ? msg.params?.arguments?.[field] : undefined;
  if (typeof value !== "string" || !value || !suiteVersion) return null;
  if (msg.params?._meta && Object.keys(msg.params._meta).length) return null;   // anything a payment could ride on
  return new Request(`${KEY_HOST}/mcp/${encodeURIComponent(suiteVersion)}/${name}/${await sha256Hex(value)}`);
}

/** The report a check tool's text ends with, or null. */
export function reportOf(text) {
  const i = typeof text === "string" ? text.indexOf('{\n "schema": "x402-conformance.report/1"') : -1;
  if (i < 0) return null;
  try { return JSON.parse(text.slice(i)); } catch { return null; }
}

/** Whether an MCP tools/call result may be cached for every caller. */
export function mcpCacheable(name, result) {
  if (!result || typeof result !== "object" || result.isError === true) return false;
  if (name === "x402_explain_check") return true;
  if (name === "x402_check_payment_required") {
    const report = reportOf(result.content?.[0]?.text);
    const p1 = report?.results?.find((r) => typeof r.check === "string" && r.check.startsWith("P1 "));
    return p1?.detail?.http === 402;   // the target itself answered 402: not a 429, a 5xx or a refusal
  }
  return false;
}

/** A cache entry: the body with the TTL the edge keeps it for. */
export function forCache(body, ttl, headers = {}) {
  return new Response(body, { status: 200, headers: { ...headers, "cache-control": `public, max-age=${ttl}` } });
}
