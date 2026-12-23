// Edge caching (XC-290): answers that are the same for every caller are kept at Cloudflare's edge for a short time,
// so a surge on them costs nothing behind the edge. The rules, as pure functions both Workers use:
//   the Range: every GET answer (its 402s included: they are static and identical for every caller by design), keyed
//     by path and a digest of the Range's answer table, so a new table is never served an old answer; 300 s.
//   the MCP surface: tools/call of x402_explain_check (keyed by check id) and of x402_check_payment_required (keyed by
//     target URL), each with the suite version, 60 s; the result only, re-stamped with each caller's JSON-RPC id. The same
//     for x402_adoption_plan (XC-372), keyed by its path: a file of the package, and no path is the path ci.
//   resources/read of an x402:// resource, resources/list and resources/templates/list (XC-313): files of the package,
//     the same for every caller; 60 s.
//   GET /check (XC-312): the report, keyed by target URL and suite version, 60 s, under the check tool's own rule.
// Never cached: an isError result, a check whose target did not itself answer 402 (a 429, a 5xx, a refusal or a network
// error), the paid full run, any other MCP method, and any answer that is not HTTP 200 from the origin.

export const RANGE_TTL_S = 300;
export const MCP_TTL_S = 60;
export const MCP_CACHEABLE = { x402_explain_check: "id", x402_check_payment_required: "url", x402_adoption_plan: "path" };
const DEFAULT_ARGUMENT = { x402_adoption_plan: "ci" };
/** What a browser needs to read an answer (XC-343): the headers ts/mcp/src/http.ts sets on every fresh one. */
export const CORS = {
  "access-control-allow-origin": "*",
  "access-control-allow-headers": "content-type, accept, authorization, mcp-session-id, mcp-protocol-version, x-request-id",
  "access-control-allow-methods": "POST, GET, DELETE, OPTIONS",
  "access-control-expose-headers": "mcp-session-id, mcp-protocol-version, retry-after, x-request-id, x-ran",
};
const KEY_HOST = "https://edge-cache.x402-conformance.internal";

export async function sha256Hex(text) {
  const d = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(d)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

/** The Range's cache key: the path and the table digest. */
export function rangeKey(path, tableDigest) {
  return new Request(`${KEY_HOST}/range/${tableDigest.slice(0, 16)}${path}`);
}

const RESOURCE_METHODS = ["resources/read", "resources/list", "resources/templates/list"];

/** What a cacheable JSON-RPC message asks for, as [kind, value], or null when it must not be cached. */
function asked(msg) {
  if (RESOURCE_METHODS.includes(msg.method)) {
    if (msg.method !== "resources/read") return msg.params?.cursor === undefined ? [msg.method, "all"] : null;
    const uri = msg.params?.uri;
    return typeof uri === "string" && uri.startsWith("x402://") ? [msg.method, uri] : null;
  }
  if (msg.method !== "tools/call") return null;
  const name = msg.params?.name;
  const field = Object.prototype.hasOwnProperty.call(MCP_CACHEABLE, name) ? MCP_CACHEABLE[name] : null;
  const value = field ? msg.params?.arguments?.[field] ?? DEFAULT_ARGUMENT[name] : undefined;
  return typeof value === "string" && value ? [name, value] : null;
}

/** The MCP cache key for one JSON-RPC message, or null when it must not be cached. */
export async function mcpKey(msg, suiteVersion) {
  if (!msg || typeof msg !== "object" || Array.isArray(msg) || !suiteVersion) return null;
  const what = asked(msg);
  if (!what) return null;
  if (msg.params?._meta && Object.keys(msg.params._meta).length) return null;   // anything a payment could ride on
  return new Request(`${KEY_HOST}/mcp/${encodeURIComponent(suiteVersion)}/${what[0]}/${await sha256Hex(what[1])}`);
}

/** The cache key of GET /check for one request URL, or null when it does not ask about exactly one target. */
export async function checkKey(requestUrl, suiteVersion) {
  const urls = new URL(requestUrl).searchParams.getAll("url");
  if (urls.length !== 1 || !urls[0] || !suiteVersion) return null;
  return new Request(`${KEY_HOST}/check/${encodeURIComponent(suiteVersion)}/${await sha256Hex(urls[0])}`);
}

/** Whether a check's report may be kept for every caller: the target itself answered 402, not a 429, a 5xx or a refusal. */
export function reportCacheable(report) {
  const p1 = report?.results?.find((r) => typeof r.check === "string" && r.check.startsWith("P1 "));
  return p1?.detail?.http === 402;
}

/** The report a check tool's text ends with, or null. */
export function reportOf(text) {
  const i = typeof text === "string" ? text.indexOf('{\n "schema": "x402-conformance.report/1"') : -1;
  if (i < 0) return null;
  try { return JSON.parse(text.slice(i)); } catch { return null; }
}

/** Whether the result of an MCP message that has a cache key may be kept for every caller. */
export function mcpCacheable(msg, result) {
  if (!result || typeof result !== "object" || result.isError === true) return false;
  if (RESOURCE_METHODS.includes(msg.method)) return true;   // an unknown resource is a JSON-RPC error: it has no result
  const name = msg.params?.name;
  if (name === "x402_explain_check" || name === "x402_adoption_plan") return true;
  if (name === "x402_check_payment_required") {
    return reportCacheable(reportOf(result.content?.[0]?.text));
  }
  return false;
}

/** A cache entry: the body with the TTL the edge keeps it for. */
export function forCache(body, ttl, headers = {}) {
  return new Response(body, { status: 200, headers: { ...headers, "cache-control": `public, max-age=${ttl}` } });
}
