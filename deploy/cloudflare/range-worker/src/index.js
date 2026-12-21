// The x402 Range as a Cloudflare Worker (XC-279). It serves, byte for byte, the answers tools/range_worker.py recorded
// from src/x402conf/range.py: static, no outbound fetch, no secrets. It counts its hits (XC-315), as numbers only. Every answer is the same for every
// caller, so each is kept at the edge (XC-290), keyed by path and a digest of the answer table.
import table from "../answers.json";
import { RANGE_TTL_S, forCache, rangeKey, sha256Hex } from "../../edge-cache.js";
import { event, record } from "../../stats.js";

let digest = null;
const tableDigest = async () => (digest ??= await sha256Hex(JSON.stringify(table)));

// range.py's answer for an unknown case id, in Python's json.dumps format (", " and ": " separators).
function noCase(id) {
  const cases = table.case_ids.map((c) => JSON.stringify(c)).join(", ");
  const body = `{"error": ${JSON.stringify("no case " + id)}, "cases": [${cases}]}`;
  return { status: 404, headers: [["Content-Length", String(new TextEncoder().encode(body).length)],
    ["Content-Type", "application/json"]], body };
}

/** The recorded answer for a path, as {status, headers, body}. */
function answer(path) {
  if (path === "/range/") path = "/range";
  const a = table.answers[path];
  if (a) return a;
  const m = path.match(/^\/range\/([^/]+)/);
  if (m && !table.case_ids.includes(m[1])) return noCase(m[1]);
  return table.answers["/"];
}

const send = (a) => new Response(a.body, { status: a.status, headers: a.headers });

export default {
  async fetch(request, env, ctx) {
    if (request.method !== "GET") return send(table.answers["/"]);
    const path = new URL(request.url).pathname;
    const key = rangeKey(path, await tableDigest());
    const hit = await caches.default.match(key);
    const counted = /^\/range(\/|$)/.test(path) ? [event("range_hits"), ...(hit ? [event("cache_hits")] : [])] : [];
    record(env, ctx, counted);
    if (hit) return send(await hit.json());
    const a = answer(path);
    const put = caches.default.put(key, forCache(JSON.stringify(a), RANGE_TTL_S, { "content-type": "application/json" }));
    if (ctx?.waitUntil) ctx.waitUntil(put); else await put;
    return send(a);
  },
};
