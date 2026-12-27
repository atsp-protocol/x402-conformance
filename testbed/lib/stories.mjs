// Plays the money stories (ts/test/money-stories.ts) against one project, started as a program of its own, and prints the rules it broke, by
// story: {} is right in every one. The stand-in of the stories keeps the book of what moved: one of its orders looks at the balance before the
// nonce, and its /verify says "used" and "expired" of a payment that went through, as a real one does. tools/testbed.py calls it.
import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { httpShop, play, rows, world } from "../../ts/dist/test/money-stories.js";
import { freePort } from "../../ts/dist/test/ports.js";
import { answered } from "../../ts/dist/test/answered.js";

const file = process.argv[2], { STORY_KIND: kind, STORY_METHOD: method, STORY_LOOKS_UP: looksUp, STORY_PYTHON: python } = process.env, only = JSON.parse(process.env.STORY_ROWS);
const json = { "content-type": "application/json" };

/** A paid tool in the words of a shop: the offer and the answer stand in the result of tools/call. */
async function toolShop(url, close) {
  const ask = async (msg, session) => { const r = await fetch(url, { method: "POST", headers: { ...json, accept: "application/json, text/event-stream", ...session }, body: JSON.stringify({ jsonrpc: "2.0", ...msg }) });
    return { session: r.headers.get("mcp-session-id"), result: (await r.json().catch(() => null))?.result }; };
  const { session } = await ask({ id: 1, method: "initialize", params: { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "testbed", version: "1" } } });
  const call = (meta) => ask({ id: 2, method: "tools/call", params: { name: "forecast", arguments: {}, ...(meta ? { _meta: meta } : {}) } }, { "mcp-session-id": session });
  return { url, close, offer: async () => (await call()).result.structuredContent,
    pay: async (p) => { const { result } = await call({ "x402/payment": JSON.parse(Buffer.from(p.header, "base64").toString()) }), text = JSON.stringify(result ?? {});
      return { goods: !!result && !result.isError, offer: Array.isArray(result?.structuredContent?.accepts), text: text.slice(0, 160), named: text.toLowerCase().includes(p.nonce.toLowerCase()) || /"transaction":"0x[0-9a-f]{64}"/.test(text) }; } };
}

const start = async (service, node, store) => {
  const port = await freePort();
  const child = spawn(file.endsWith(".py") ? python : process.execPath, [file], { stdio: "ignore", env: { ...process.env, X402_FACILITATOR_URL: service, SHOP_PAYMENT_SERVICE: service, RPC_URL: node, STORE: store, PORT: String(port) } });
  const url = `http://127.0.0.1:${port}/${kind === "tool" ? "mcp" : "paid"}`, close = () => new Promise((ok) => { child.once("exit", ok); child.kill("SIGKILL"); });
  await answered(url, { ended: () => child.exitCode });
  return kind === "tool" ? toolShop(url, close) : httpShop(url, close, method === "POST" ? { method, headers: json, body: "{}" } : {});
};

const left = rows().filter(({ key }) => !only.length || only.includes(key)), out = {};
const worker = async () => {
  for (let row = left.shift(); row; row = left.shift()) {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "stories-"));
    let w;
    try {
      w = await world();
      const { wrong } = await play(w, { name: file, lookUp: !!looksUp, start }, row.story, row.order, path.join(dir, "store.json"));
      if (wrong.length) out[row.key] = wrong.map(String).sort();
    } catch (e) { out[row.key] = [`ERROR ${String(e).slice(0, 160)}`]; } finally { w?.close(); fs.rmSync(dir, { recursive: true, force: true }); }
  }
};
await Promise.all([worker(), worker(), worker(), worker()]);
console.log(JSON.stringify(out));
process.exit(0);
