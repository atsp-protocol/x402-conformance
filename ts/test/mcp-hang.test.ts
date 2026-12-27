// XC-468: a paid tool that never answers is no pass. The reproduction, on the command and on the library, and the sound tool beside it.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { startDouble, type Mode } from "../src/double.js";
import { probeMcpTransport, X2_CASES } from "../src/mcp-transport.js";
import { BASE_SEPOLIA, DEVNET, PAID_TOOL, startMcpServer } from "../example/mcp-server.js";

/** The example tool behind a front that never answers a PAID call while `holds` says so. */
async function x2(holds: (mode: Mode, nth: number) => boolean, network: string = BASE_SEPOLIA) {
  const double = await startDouble(0), s = await startMcpServer(double.url, "", network), open: http.ServerResponse[] = [];
  let paid = 0;
  const front = http.createServer(async (q, r) => {
    let t = ""; try { for await (const c of q) t += c; } catch { return; }
    if (JSON.parse(t).params?._meta?.["x402/payment"] && holds(double.mode, ++paid)) { open.push(r); return; }
    const headers = Object.fromEntries(Object.entries(q.headers).filter(([k, v]) => typeof v === "string" && k !== "host" && k !== "content-length")) as Record<string, string>;
    const up = await fetch(s.url, { method: "POST", headers, body: t }), text = await up.text(), id = up.headers.get("mcp-session-id");
    r.writeHead(up.status, { "content-type": up.headers.get("content-type") ?? "application/json", ...(id ? { "mcp-session-id": id } : {}) }).end(text);
  });
  await new Promise<void>((ok) => front.listen(0, "127.0.0.1", ok));
  const url = `http://127.0.0.1:${(front.address() as AddressInfo).port}${new URL(s.url).pathname}`;
  try {
    const [r] = await probeMcpTransport({ url, tool: PAID_TOOL }, double, { network, timeoutMs: 4500 });
    return { status: r.status, pass: r.pass, d: r.detail as any };
  } finally { for (const o of open) o.destroy(); front.closeAllConnections(); front.close(); await s.close(); await double.close(); }
}

test("a paid tool that never answers is not a pass", async () => {
  // silent to every paid call: the good call has no answer, and nothing after it is sent
  const always = await x2(() => true);
  assert.deepEqual([always.pass, always.status, Object.keys(always.d.cases)], [false, "unsupported", ["reference"]], JSON.stringify(always.d));
  assert.match(always.d.reason, /no answer came from the tool inside 4500 ms in: reference/);
  // silent in one case alone, whichever it is: that case has the name, and the whole is no pass
  const one = await x2((mode) => mode === "settle_failed");
  assert.deepEqual([one.pass, one.status], [false, "unsupported"], JSON.stringify(one.d));
  assert.match(one.d.reason, /in: settle_failed\. That is no pass and no failure/);
  // silent after a lost answer alone, X2's last two calls: told there, and no case of the check hangs on it
  const last = await x2((_m, nth) => nth > X2_CASES.length);
  assert.deepEqual([last.status, last.d.after_a_lost_answer.settled], ["pass", 0], JSON.stringify(last.d));
});

test("the sound tool passes each case as before", async () => {
  for (const network of [BASE_SEPOLIA, DEVNET]) {
    const r = await x2(() => false, network);
    assert.deepEqual([r.pass, r.status, Object.keys(r.d.cases)], [true, "pass", [...X2_CASES]], JSON.stringify(r.d));
    for (const c of X2_CASES) assert.deepEqual([r.d.cases[c].served, r.d.cases[c].timed_out], [c === "reference", false], c);
    assert.deepEqual([r.d.warnings, r.d.told], [undefined, undefined]);
  }
});
