// R52: a proxy and the shop behind it, asked alike. On loopback, behind the stand-in for a payment service.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { startGapServer, type GapFault } from "../example/gap-server.js";
import { startHardenedServer } from "../example/hardened-server.js";
import { startProxyFront, type ProxyFault } from "../example/proxy-front.js";
import { startDouble } from "../src/double.js";
import { probeDuplicateHeaders } from "../src/duplicate-headers.js";
import * as suite from "../src/index.js";
import { freePorts } from "./ports.js";
import "./test-pay-to.js";

const EVM = "eip155:84532", SVM = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1", NETS = [EVM, SVM] as const;
const probe = (url: string, d: unknown, opts: object): Promise<any[]> => {
  const f = (suite as any).probeBehind;
  assert.equal(typeof f, "function", "the library has the check");
  return f(url, d, opts);
};
const read = (rs: any[]) => {
  assert.equal(rs.length, 1);
  assert.equal(rs[0].severity, "warning");
  assert.match(rs[0].check, /^R52 /);
  return { ...rs[0], said: JSON.stringify(rs[0], null, 1) };
};
type Shop = (service: string, network: string) => Promise<{ url: string; close(): Promise<void> }>;
const gap = (fault: GapFault): Shop => (f, n) => startGapServer(f, fault, n);
async function r52(front: ProxyFault, shop: Shop, network: string = EVM, more: object = {}) {
  const d = await startDouble(0), s = await shop(d.url, network), p = await startProxyFront(s.url, front);
  try { return { ...read(await probe(`${p.base}/paid`, d, { behind: s.url, network, timeoutMs: 5_000, ...more })), calls: d.calls.length }; } finally { await p.close(); await s.close(); await d.close(); }
}
/** A small server that answers by the payment lines it got; what came is kept. */
async function plain(answer: (paid: string[], rs: http.ServerResponse) => void) {
  const came: string[][] = [];
  const s = http.createServer((rq, rs) => { const paid = rq.headersDistinct["payment-signature"] ?? []; came.push(paid); answer(paid, rs); });
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  return { came, url: `http://127.0.0.1:${(s.address() as AddressInfo).port}/paid`, close: async () => { s.closeAllConnections(); await new Promise((ok) => s.close(ok)); } };
}

test("R52 control: a proxy that hands everything on as it came passes, with a shop that refuses two payment headers and with one that takes them", async () => {
  for (const network of NETS) for (const shop of [gap(""), gap("accept_conflicting"), (f: string, n: string) => startHardenedServer(f, n)] as Shop[]) {
    const r = await r52("", shop, network);
    assert.equal(r.status, "pass", r.said);
    assert.equal(r.detail.asked.length, 7, r.said);
  }
});
test("R52 control: a proxy that refuses two payment headers by itself, before a shop that refuses them too, passes", async () => {
  for (const network of NETS) assert.equal((await r52("refuses_two", gap(""), network)).status, "pass");
});
test("R52 catches a proxy that hands on the first of two payment headers alone", async () => {
  for (const network of NETS) {
    const r = await r52("first_line_alone", gap(""), network);
    assert.equal(r.status, "fail", r.said);
    assert.match(r.detail.error, /the proxy served what the shop behind it refuses: .*valid_then_malformed/, r.said);
  }
});
test("R52 catches a shop behind a proxy that takes what the proxy refuses, and one that hands out the goods unpaid", async () => {
  const two = await r52("refuses_two", gap("accept_conflicting"));
  assert.equal(two.status, "fail", two.said);
  assert.match(two.detail.error, /the shop behind it served what the proxy refuses: .*two_different_valid/);
  const open = await plain((_paid, rs) => { rs.end("the goods"); });
  try {
    const r = await r52("", gap(""), EVM, { behind: open.url });
    assert.equal(r.status, "fail", r.said);
    assert.match(r.detail.error, /no payment/);
    assert.match(r.detail.error, /Does your proxy take the payment, and can nobody but it reach this address\? Then it is built as it should be, and this warning is not for you\./);
    assert.doesNotMatch(r.detail.error, /hand every request on as it came/, "that advice is for two readings of one request");
    assert.equal(open.came.length, 1, "nothing is paid to a shop that gives its goods away");
  } finally { await open.close(); }
});
test("R52 sends the payment header twice exactly as R31 does", async () => {
  /** What the lines of one request are, by their form alone: the payments themselves are new each time. */
  const forms = (came: string[][]) => came.filter((p) => p.length > 1).map((p) => p.map((v, i) => (v.length > 100 ? (p.indexOf(v) < i ? "the same" : "a payment") : v)).join(" | "));
  const d = await startDouble(0), shop = await startGapServer(d.url, "", EVM);
  const offer = (await fetch(shop.url)).headers.get("payment-required")!;
  const listen = () => plain((paid, rs) => { if (paid.length === 1) return void rs.end("the goods"); rs.writeHead(paid.length ? 400 : 402, { "payment-required": offer }).end(JSON.stringify({ error: "no" })); });
  const [a, b, c] = [await listen(), await listen(), await listen()];
  try {
    await probeDuplicateHeaders(a.url, d, { network: EVM });
    const r = read(await probe(b.url, d, { behind: c.url, network: EVM }));
    assert.equal(r.status, "pass", r.said);
    assert.equal(forms(a.came).length, 5);
    assert.deepEqual(forms(b.came), forms(a.came));
    assert.deepEqual(forms(c.came), forms(a.came));
    const every = [...b.came, ...c.came].filter((p) => p.length === 1).flat();
    assert.equal(new Set(every).size, 2, "each of the two gets a sound payment of its own");
  } finally { for (const s of [a, b, c]) await s.close(); await shop.close(); await d.close(); }
});
test("R52 is not graded without the address, or where the shop behind can't be asked directly, and a limit is no refusal", async () => {
  const none = await r52("", gap(""), EVM, { behind: undefined });
  assert.deepEqual([none.status, none.calls], ["unsupported", 0], none.said);
  assert.match(none.detail.reason, /--behind URL/);
  const closed = await plain((_paid, rs) => { rs.writeHead(403).end(); });
  try {
    const r = await r52("", gap(""), EVM, { behind: closed.url });
    assert.equal(r.status, "unsupported", r.said);
    assert.match(r.detail.reason, /answered an unpaid request with 403/);
  } finally { await closed.close(); }
  const d = await startDouble(0), shop = await startGapServer(d.url, "accept_conflicting", EVM), offer = (await fetch(shop.url)).headers.get("payment-required")!;
  try {
    const answers = (code: number) => plain((paid, rs) => { if (paid.length === 1) return void rs.end("the goods"); rs.writeHead(paid.length ? code : 402, { "payment-required": offer }).end(); });
    for (const code of [429, 408, 425, 503, 302, 404]) {   // a limit, "too slow", "too early", an error, a redirect and a 404 where it has just sold say nothing of the request itself
      const limited = await answers(code), refuses = await answers(400);
      try {
        const r = read(await probe(limited.url, d, { behind: shop.url, network: EVM }));
        assert.equal(r.status, "unsupported", r.said);
        assert.match(r.detail.reason, new RegExp(`\\(${code} and`));
        for (const [at, behind] of [[limited, refuses], [refuses, limited]]) {   // on one side, whichever, beside a plain refusal on the other
          const one = read(await probe(at.url, d, { behind: behind.url, network: EVM }));
          assert.deepEqual([one.status, one.detail.another_status_for], ["unsupported", undefined], one.said);
        }
      } finally { await limited.close(); await refuses.close(); }
    }
  } finally { await shop.close(); await d.close(); }
});
test("--behind is handed from the command line to R52, as a warning", async () => {
  const cli = (args: string[]) => new Promise<{ code: number; out: string; err: string }>((ok) => execFile(process.execPath, [fileURLToPath(new URL("../src/cli.js", import.meta.url)), "probe", ...args],
    { maxBuffer: 1 << 26 }, (e, out, err) => ok({ code: Number(e?.code ?? 0), out, err })));
  const [port] = await freePorts(1), shop = await startGapServer(`http://127.0.0.1:${port}`, "", EVM), front = await startProxyFront(shop.url, "first_line_alone");
  try {
    const args = ["--resource", `${front.base}/paid`, "--port", String(port), "--network", EVM, "--timeout", "4"];
    const r = await cli([...args, "--behind", shop.url]);
    assert.ok(r.out, r.err.slice(0, 300));
    const doc = JSON.parse(r.out), rows = doc.results.filter((x: any) => x.check.startsWith("R52 "));
    assert.deepEqual(rows.map((x: any) => [x.status, x.severity]), [["fail", "warning"]], JSON.stringify(rows, null, 1));
    assert.ok(doc.warnings.some((w: any) => w.check === "R52"));
    for (const [url, said] of [[`${front.base}/paid`, /--behind takes the address of the shop itself, and not the one of --resource/], ["https://shop.example/paid", /--behind off loopback needs --operator-permission/]] as const) {
      const no = await cli([...args, "--behind", url]);
      assert.deepEqual([no.code, said.test(no.err)], [2, true], no.err.slice(0, 300));
    }
  } finally { await front.close(); await shop.close(); }
});
