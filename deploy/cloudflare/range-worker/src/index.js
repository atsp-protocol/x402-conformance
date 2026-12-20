// The x402 Range as a Cloudflare Worker (XC-279). It serves, byte for byte, the answers tools/range_worker.py recorded
// from src/x402conf/range.py: static, no outbound fetch, no secrets, no state.
import table from "../answers.json";

function send(a) {
  return new Response(a.body, { status: a.status, headers: a.headers });
}

// range.py's answer for an unknown case id, in Python's json.dumps format (", " and ": " separators).
function noCase(id) {
  const cases = table.case_ids.map((c) => JSON.stringify(c)).join(", ");
  const body = `{"error": ${JSON.stringify("no case " + id)}, "cases": [${cases}]}`;
  return new Response(body, { status: 404, headers: { "Content-Length": String(new TextEncoder().encode(body).length),
    "Content-Type": "application/json" } });
}

export default {
  async fetch(request) {
    if (request.method !== "GET") return send(table.answers["/"]);
    let path = new URL(request.url).pathname;
    if (path === "/range/") path = "/range";
    const a = table.answers[path];
    if (a) return send(a);
    const m = path.match(/^\/range\/([^/]+)/);
    if (m && !table.case_ids.includes(m[1])) return noCase(m[1]);
    return send(table.answers["/"]);
  },
};
