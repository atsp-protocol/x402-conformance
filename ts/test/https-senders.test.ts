// The three checks that send by node:http and not by fetch: an https address gets TLS from them too, never a payment in the clear.
import assert from "node:assert/strict";
import http from "node:http";
import net from "node:net";
import { test } from "node:test";
import { payAndDisconnect } from "../src/abort.js";
import { rawRequest } from "../src/duplicate-headers.js";
import { request } from "../src/siwx.js";

/** What the first connection said first, and then nothing more is answered. */
async function first(send: (url: string) => Promise<unknown>): Promise<Buffer> {
  let said: (b: Buffer) => void;
  const heard = new Promise<Buffer>((ok) => { said = ok; });
  const server = net.createServer((s) => { s.on("error", () => {}); s.once("data", (b) => { said(b); s.destroy(); }); });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  try {
    void send(`https://127.0.0.1:${(server.address() as net.AddressInfo).port}/paid`).catch(() => {});
    return await Promise.race([heard, new Promise<Buffer>((_, no) => setTimeout(() => no(new Error("nothing came in 5 s")), 5000).unref())]);
  } finally { server.close(); }
}
const SENDERS: Record<string, (url: string) => Promise<unknown>> = {
  "R31": (u) => rawRequest(u, ["a payment", "another"], "GET", undefined, 2000),
  "R23": async (u) => payAndDisconnect(u, "a payment", { calls: [] } as any, 500),
  "W1 to W3": (u) => request(u, { Host: "siwx-foreign.example", "SIGN-IN-WITH-X": "a message" }, 2000),
};
for (const [name, send] of Object.entries(SENDERS)) {
  test(`${name}: an https address is asked by TLS, and nothing goes out in the clear`, async () => {
    const said = await first(send);
    assert.equal(said[0], 0x16, `a TLS handshake comes first, and not: ${said.toString("latin1").slice(0, 60)}`);
    assert.equal(said.includes("siwx-foreign"), false, "the name in the handshake is the server's own");
  });
}

for (const [name, send] of Object.entries(SENDERS)) {
  test(`${name}: a server at an IPv6 address is reached`, async (t) => {
    let asked = 0;
    const server = http.createServer((_q, r) => { asked++; r.statusCode = 402; r.end("{}"); });
    if (!await new Promise((ok) => { server.once("error", () => ok(false)); server.listen(0, "::1", () => ok(true)); })) return t.skip("this machine has no ::1");
    try {
      await send(`http://[::1]:${(server.address() as net.AddressInfo).port}/paid`);
      assert.equal(asked, 1);
    } finally { server.closeAllConnections(); server.close(); }
  });
}
