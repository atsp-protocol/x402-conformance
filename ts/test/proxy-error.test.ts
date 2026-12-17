// CodeQL js/stack-trace-exposure (17 Dec 2026): a REAL loopback proxy of the suite, the C8 client proxy of
// checkClientHeaderEncoding, put in front of an upstream that refuses. The client under test must get the fixed text, with
// no detail of the failure (main sent String(e): 'TypeError: fetch failed'), and the cause goes to the suite's stderr.
// Imports only ../src/client-header.js, so it compiles against main's code too and is red there.
import { test } from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { checkClientHeaderEncoding } from "../src/client-header.js";

test("the C8 client proxy over a refusing upstream answers '502 upstream error' and logs the cause to stderr", async () => {
  const dead = http.createServer();
  await new Promise<void>((ok) => dead.listen(0, "127.0.0.1", ok));
  const port = (dead.address() as AddressInfo).port;
  await new Promise<void>((ok) => dead.close(() => ok()));
  let seen: { status: number; body: string } | null = null;
  const client = async (front: string): Promise<Response> => {
    const r = await fetch(front);
    const body = await r.text();
    seen = { status: r.status, body };
    return new Response(body, { status: r.status });
  };
  const logged: string[] = [];
  const write = process.stderr.write.bind(process.stderr);
  (process.stderr as any).write = (chunk: any) => { logged.push(String(chunk)); return true; };
  try {
    await checkClientHeaderEncoding(client as any, `http://127.0.0.1:${port}/paid`, { mode: "" } as any);
  } finally {
    (process.stderr as any).write = write;
  }
  assert.ok(seen, "the client was not called");
  const got = seen as unknown as { status: number; body: string };
  assert.equal(got.status, 502);
  assert.equal(got.body, "502 upstream error");
  assert.ok(logged.some((l) => l.includes("C8 client proxy") && l.includes("fetch failed")), logged.join("") || "nothing on stderr");
});
