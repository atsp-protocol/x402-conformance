// XC-334: the probe's facilitator double and the resource never share a port, and a failed start names both.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { localPort, startDouble, startDoubleBeside, type Double } from "../src/double.js";

const CLI = new URL("../src/cli.js", import.meta.url).pathname;
function cli(...args: string[]): Promise<{ code: number | null; err: string; out: string }> {
  return new Promise((ok) => {
    const p = spawn(process.execPath, [CLI, "probe", ...args], { stdio: ["ignore", "pipe", "pipe"] });
    let err = "", out = "";
    p.stderr.on("data", (d) => { err += d; });
    p.stdout.on("data", (d) => { out += d; });
    p.on("close", (code) => ok({ code, err, out }));
  });
}
async function server(status: number): Promise<{ url: string; port: number; hits: () => number; close: () => Promise<void> }> {
  let hits = 0;
  const s = http.createServer((_q, r) => { hits++; r.writeHead(status); r.end("x"); });
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  const port = (s.address() as AddressInfo).port;
  return { url: `http://127.0.0.1:${port}/paid`, port, hits: () => hits,
    close: () => new Promise((ok) => { s.closeAllConnections(); s.close(() => ok()); }) };
}
async function freePort(): Promise<number> {
  const s = await server(200);
  await s.close();
  return s.port;
}

test("with port 0 the double never takes the port of the resource", async () => {
  // the system hands out the resource's own port twice, then another: the case that turned a quickstart red
  const port = await freePort(), given: number[] = [], closed: number[] = [];
  const start = async (asked: number): Promise<Double> => {
    assert.equal(asked, 0);
    const n = given.length < 2 ? port : port + 1;
    given.push(n);
    return { url: `http://127.0.0.1:${n}`, close: async () => { closed.push(n); } } as unknown as Double;
  };
  const d = await startDoubleBeside(`http://localhost:${port}/paid`, 0, start);
  assert.equal(new URL(d.url).port, String(port + 1));
  assert.deepEqual([given, closed], [[port, port, port + 1], [port, port]], "the wrong ones are held, then closed");
  await assert.rejects(startDoubleBeside(`http://127.0.0.1:${port}/`, 0,
    async () => ({ url: `http://127.0.0.1:${port}`, close: async () => {} }) as unknown as Double), /the resource's own/);
  // a real one, and a host elsewhere, whose ports the double cannot take
  const real = await startDoubleBeside(`http://127.0.0.1:${port}/paid`);
  assert.notEqual(new URL(real.url).port, String(port));
  await real.close();
  assert.deepEqual(["https://pay.example/x", "http://127.0.0.1/x", "https://localhost/x", "http://[::1]:81/", "no url"].map(localPort),
    [null, 80, 443, 81, null]);
});

test("a double port equal to the port of the resource is refused before anything starts", async () => {
  const s = await server(402);
  const r = await cli("--resource", s.url, "--port", String(s.port), "--start", "echo started >&2");
  assert.equal(r.code, 2);
  assert.match(r.err, new RegExp(`--port ${s.port} is the port of the resource`));
  assert.match(r.err, /Nothing was started/);
  assert.doesNotMatch(r.err, /^started/m);
  assert.equal(s.hits(), 0, "not one request");
  await s.close();
});

test("a server that does not come up and a failed R0 name both ports", async () => {
  const port = await freePort(), probe = await startDouble(0), named = new URL(probe.url).port;
  await probe.close();
  const down = await cli("--resource", `http://127.0.0.1:${port}/paid`, "--port", named, "--start", "exit 7");
  assert.equal(down.code, 2);
  assert.match(down.err, new RegExp(`before it answered at .*resource port ${port}, facilitator double port ${named}`));
  const s = await server(200);   // it serves the paid route unpaid: R0 fails
  const r0 = await cli("--resource", s.url, "--port", "0");
  assert.equal(r0.code, 1);
  assert.match(r0.err, new RegExp(`R0 failed at .*resource port ${s.port}, facilitator double port \\d+`));
  await s.close();
});
