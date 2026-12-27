// The paid tool of this folder: ts/example/mcp-server.ts, whose build is a project's one word, and a front that a project can put before it.
import http from "node:http";
import { startMcpServer } from "../../ts/dist/example/mcp-server.js";

const PORT = Number(process.env.PORT), SERVICE = process.env.X402_FACILITATOR_URL, NETWORK = "eip155:84532";
export const startTool = (fault = "", options = {}) => startMcpServer(SERVICE, fault, NETWORK, PORT, options);

/** `answer(call, reply, send)`: the front has the call and what the tool replied, and sends it on in its own way or not at all. */
export async function startBehindAFront(answer) {
  const tool = await startMcpServer(SERVICE, "", NETWORK, 0);
  http.createServer(async (q, r) => {
    let sent = ""; try { for await (const c of q) sent += c; } catch { return; }   // its sender is gone, and there is nobody to answer
    const headers = Object.fromEntries(Object.entries(q.headers).filter(([k]) => !["host", "content-length", "connection"].includes(k)));
    const got = await fetch(tool.url, { method: q.method, headers, ...(sent ? { body: sent } : {}) }), text = await got.text(), session = got.headers.get("mcp-session-id");
    const more = session ? { "mcp-session-id": session } : {};
    const on = () => r.writeHead(got.status, { "content-type": "application/json", ...more }).end(text || undefined);
    let call = {};
    try { call = JSON.parse(sent); } catch { /* the tool has said what it thinks of that */ }
    if (call.id === undefined) return on();
    answer(call, text, { on, response: r, headers: more });
  }).listen(PORT, "127.0.0.1");
}
