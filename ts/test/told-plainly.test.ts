// R46, R47 and R48: the form in which a server asks its payment service, a plain refusal told as uncertain, and a payee that moves. On the
// small example server (ts/example/gap-server.ts), sound and with each fault; on the stock examples and the hardened one; and on a front of
// this file that changes one thing at a time.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { decodePaymentRequiredHeader, encodePaymentRequiredHeader } from "@x402/core/http";
import { startStockExpress } from "../example/express-server.js";
import { startGapServer, type GapFault } from "../example/gap-server.js";
import { startHardenedServer } from "../example/hardened-server.js";
import { startStockHono } from "../example/hono-server.js";
import { startExample } from "../example/server.js";
import { BASE_SEPOLIA, DEVNET, startDouble, type Network } from "../src/double.js";
import { PLAIN_REASON, probeToldPlainly, R46, R47, R48 } from "../src/told-plainly.js";
import "./test-pay-to.js";

const NETS: Network[] = [BASE_SEPOLIA, DEVNET];
type Shop = { url: string; close(): Promise<void> };

async function grade(start: (facilitator: string) => Promise<Shop>, network: Network) {
  const double = await startDouble(0), s = await start(double.url);
  try {
    const rs = await probeToldPlainly(s.url, double, { network, timeoutMs: 10_000 });
    assert.deepEqual(rs.map((r) => [r.check, r.severity]), [R46, R47, R48].map((c) => [c, "warning"]));
    assert.equal(double.mode, "reference");
    return { said: rs.map((r) => r.status).join(" "), d: rs.map((r) => r.detail as any) };
  } finally { await s.close(); await double.close(); }
}
const gap = (fault: GapFault, network: Network) => grade((f) => startGapServer(f, fault, network), network);

test("R46 to R48 control: the small example server, the stock examples and the hardened one pass", async () => {
  for (const network of NETS) for (const [name, start] of Object.entries({ gap: (f: string) => startGapServer(f, "", network),
    example: (f: string) => startExample(f, "", 0, network), express: (f: string) => startStockExpress(f, network),
    hono: (f: string) => startStockHono(f, network), hardened: (f: string) => startHardenedServer(f, network) })) {
    const { said, d } = await grade(start, network);
    assert.equal(said, "pass pass pass", `${name} on ${network}: ${JSON.stringify(d)}`);
    assert.equal(d[1].status, 402, `${name}: a plain refusal is a 402`);
  }
});

test("R46 catches a server that asks its payment service with version 1's names", async () => {
  for (const network of NETS) {
    const { said, d } = await gap("old_names", network);
    assert.equal(said, "fail pass pass", JSON.stringify(d));
    assert.deepEqual(d[0].wrong, ["/verify", "/settle"].flatMap((p) => [`${p}: no x402Version beside the payment`, `${p}: maxAmountRequired, version 1's name, in place of amount`]));
  }
});

test("R47 catches a server that calls every refused settlement uncertain", async () => {
  for (const network of NETS) {
    const { said, d } = await gap("calls_it_uncertain", network);
    assert.equal(said, "pass fail pass", JSON.stringify(d));
    assert.deepEqual([d[1].status, d[1].reason_told], [503, false]);
    assert.match(d[1].error, /Nobody was charged: answer 402 with the reason\. An empty transaction alone does not say that/);
  }
});

test("R48 catches an offer whose payee changes from one unpaid request to the next", async () => {
  for (const network of NETS) {
    const { said, d } = await gap("payee_moves", network);
    assert.equal(said, "pass pass fail", JSON.stringify(d));   // it sells at every address it named: nothing but the payee is odd
    assert.equal(d[2].moved.length, 1);
    assert.match(d[2].error, /With an address for each invoice that is as you mean it/);
  }
});

/** The sound server behind a front that may rewrite the offers of the 402, or the status of a paid answer. */
async function front(facilitator: string, offers: (accepts: any[], n: number) => any[], status = (s: number) => s): Promise<Shop> {
  const back = await startGapServer(facilitator, "");
  let n = 0;
  const server = http.createServer(async (rq, rs) => {
    const paid = rq.headers["payment-signature"], r = await fetch(back.url, { headers: paid ? { "payment-signature": String(paid) } : {} });
    const headers: Record<string, string> = { "content-type": "application/json" };
    for (const h of ["payment-response", "payment-required"]) if (r.headers.get(h)) headers[h] = r.headers.get(h)!;
    if (!paid && headers["payment-required"]) {
      const required: any = decodePaymentRequiredHeader(headers["payment-required"]);
      headers["payment-required"] = encodePaymentRequiredHeader({ ...required, accepts: offers(required.accepts, n++) });
    }
    rs.writeHead(paid ? status(r.status) : r.status, headers).end(await r.text());
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(server.address() as AddressInfo).port}/paid`, close: async () => { server.closeAllConnections(); server.close(); await back.close(); } };
}

test("R48 control: several payees in another order, and an address in other letters, are no change", async () => {
  const other = "0x" + "ab".repeat(20);
  const { said, d } = await grade((f) => front(f, (a, n) => {
    const two = [{ ...a[0], payTo: n % 2 ? a[0].payTo : a[0].payTo.toLowerCase() }, { ...a[0], payTo: other }];
    return n === 0 ? two : two.reverse();
  }), BASE_SEPOLIA);
  assert.match(said, /pass$/, JSON.stringify(d[2]));
});

test("R47 grades by the status: 402, 400 and 403 are a no, and 202, 409, 425, 429, 500 and 503 are not", async () => {
  for (const [code, want] of [[402, "pass"], [400, "pass"], [403, "pass"], [202, "fail"], [409, "fail"], [425, "fail"], [429, "fail"], [500, "fail"], [503, "fail"]] as const) {
    const { said, d } = await grade((f) => front(f, (a) => a, (s) => (s === 402 ? code : s)), BASE_SEPOLIA);
    assert.equal(said, `pass ${want} pass`, `${code}: ${JSON.stringify(d[1])}`);
  }
});

test("R46 to R48: a route that can't be paid is unsupported and never a pass", async () => {
  const bare = async (status: number): Promise<Shop> => {
    const server = http.createServer((_, rs) => { rs.writeHead(status, status === 307 ? { location: "/x" } : {}).end(); });
    await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
    return { url: `http://127.0.0.1:${(server.address() as AddressInfo).port}/`, close: async () => { server.closeAllConnections(); server.close(); } };
  };
  for (const status of [200, 307, 402, 500]) assert.equal((await grade(() => bare(status), BASE_SEPOLIA)).said, "unsupported unsupported unsupported", String(status));
  const { said } = await grade((f) => front(f, (a) => a, (s) => (s === 200 ? 500 : s)), BASE_SEPOLIA);
  assert.equal(said, "pass unsupported pass", "a sound payment that is not served proves nothing for R47");
});

test("R47 asks with one reason alone: a plain no to the payment, and its advice never reads an empty transaction as one", async () => {
  const fix = readFileSync(new URL("../../../docs/FIXES.md", import.meta.url), "utf8").split("\n## R47\n")[1].split("\n## ")[0];
  assert.match(fix, /An empty `transaction` alone proves nothing\. For any other reason/);
  assert.equal(PLAIN_REASON, "insufficient_funds");
});
