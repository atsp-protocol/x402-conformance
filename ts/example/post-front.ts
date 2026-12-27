// Turns any example server's GET route into one that takes POST alone, with a JSON object as its body, as an MCP server that
// answers tools/call with 402 does (XC-434): a front on loopback. A paid JSON-RPC call must accept both kinds of answer, or it gets 406. A paid path takes POST with such a body and nothing else: another
// method gets 405, a POST without the body 400, as example/post-server.ts has it; it is passed on as the GET the server knows. Every
// other path (a fault hook, a counter) is passed on as it came. Each request is recorded, so a test sees what a run sent.
import http from "node:http";
import type { AddressInfo } from "node:net";

export interface FrontRequest { method: string; path: string; jsonBody: boolean; paid: boolean }
export interface PostFront { base: string; seen: FrontRequest[]; close(): Promise<void> }

/** `paid` names the paths that take POST alone; `get` keeps them as they are and records alone; `onSeen` hears each request at once, for
 *  a front that dies with its server. */
export async function startPostFront(backend: string, paid: readonly string[], opts: { port?: number; get?: boolean; onSeen?: (r: FrontRequest) => void } = {}): Promise<PostFront> {
  const seen: FrontRequest[] = [], to = new URL(backend);
  const server = http.createServer(async (rq, rs) => {
    const parts: Buffer[] = [];
    try { for await (const c of rq) parts.push(c as Buffer); } catch { return void rs.destroy(); }
    let parsed: unknown;
    try { parsed = JSON.parse(Buffer.concat(parts).toString("utf8")); } catch { parsed = undefined; }
    const jsonBody = parsed !== null && typeof parsed === "object" && !Array.isArray(parsed);
    const url = new URL(rq.url ?? "/", "http://front"), mine = paid.includes(url.pathname);
    if (mine) {
      seen.push({ method: rq.method ?? "", path: url.pathname, jsonBody, paid: !!(rq.headers["payment-signature"] ?? rq.headers["x-payment"]) });
      opts.onSeen?.(seen.at(-1)!);
    }
    const accept = String(rq.headers.accept ?? ""), rpc = jsonBody && (parsed as { jsonrpc?: unknown }).jsonrpc === "2.0";
    const say = (status: number, error: string) => { rs.writeHead(status, { "content-type": "application/json", allow: "POST" }); rs.end(JSON.stringify({ error })); };
    // a page's browser asks with OPTIONS before it sends the paid POST: that question is the server's own to answer
    if (mine && !opts.get && rq.method !== "POST" && rq.method !== "OPTIONS") return say(405, "use POST");
    if (mine && !opts.get && !jsonBody && rq.method !== "OPTIONS") return say(400, "a JSON object body is required");
    // the MCP SDK's server refuses a call that doesn't take both kinds of answer; its paywall answered 402 before that
    if (mine && !opts.get && rpc && seen.at(-1)!.paid && !(accept.includes("application/json") && accept.includes("text/event-stream"))) {
      return say(406, "Not Acceptable: Client must accept both application/json and text/event-stream");
    }
    const headers = { ...rq.headers }, asGet = mine && !opts.get && rq.method === "POST";
    delete headers["content-length"]; delete headers["transfer-encoding"]; delete headers.connection;
    if (asGet) delete headers["content-type"];
    // the raw headers go on as they came: R31 sends one payment header twice, and an object would fold them into one
    const raw = rq.rawHeaders.flatMap((v, i, all) => (i % 2 || !(v.toLowerCase() in headers) || v.toLowerCase() === "host" ? [] : [v, all[i + 1]]));
    const up = http.request({ host: to.hostname, port: to.port, path: rq.url, method: asGet ? "GET" : rq.method, agent: false,
      headers: ["Host", rq.headers.host ?? to.host, ...raw] as unknown as http.OutgoingHttpHeaders }, (r) => {
      rs.writeHead(r.statusCode ?? 502, r.rawHeaders as unknown as http.OutgoingHttpHeaders); r.pipe(rs); r.on("error", () => rs.destroy());
    });
    up.on("error", () => rs.destroy());   // the server behind it died: its caller sees a dropped connection, as without a front
    rs.on("close", () => up.destroy());
    up.end(asGet ? undefined : Buffer.concat(parts));
  });
  await new Promise<void>((ok) => server.listen(opts.port ?? 0, "127.0.0.1", ok));
  return { base: `http://127.0.0.1:${(server.address() as AddressInfo).port}`, seen,
    close: () => new Promise((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
}
