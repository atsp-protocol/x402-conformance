// R54: work that was refused leaves no effect. The seller names an address of his that shows how many there were. On loopback, behind the stand-in for a payment service.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { mkdtempSync, writeFileSync } from "node:fs";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { startOrderServer, type OrderFault } from "../example/order-server.js";
import { startDouble } from "../src/double.js";
import * as suite from "../src/index.js";
import { freePorts } from "./ports.js";
import "./test-pay-to.js";

const EVM = "eip155:84532", SVM = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1", NETS = [EVM, SVM] as const;
const probe = (url: string, d: unknown, opts: object): Promise<any[]> => {
  const f = (suite as any).probeRefusedEffects;
  assert.equal(typeof f, "function", "the library has the check");
  return f(url, d, opts);
};
async function r54(fault: OrderFault, network: string = EVM, more: object | ((base: string) => object) = {}) {
  const d = await startDouble(0), s = await startOrderServer(d.url, fault, network);
  try {
    const rs = await probe(`${s.base}/order?id=mug`, d, { effects: `${s.base}/letters`, network, method: "POST", body: "{}", ...(typeof more === "function" ? more(s.base) : more) });
    assert.equal(rs.length, 1);
    assert.equal(rs[0].severity, "warning");
    assert.match(rs[0].check, /^R54 /);
    return { ...rs[0], calls: d.calls.length, said: JSON.stringify(rs[0], null, 1) };
  } finally { await s.close(); await d.close(); }
}

test("R54 control: a shop whose letters go out only after the payment service said yes passes, and a paid request moves the number by one", async () => {
  for (const network of NETS) {
    const r = await r54("", network);
    assert.equal(r.status, "pass", r.said);
    assert.deepEqual([r.detail.control.moved, r.detail.cases.verify_refused.moved, r.detail.cases.settle_failed.moved], [1, 0, 0], r.said);
  }
});
test("R54 catches an effect that goes out before the settlement, and one that goes out before the payment is looked at", async () => {
  for (const network of NETS) {
    const late = await r54("letter_before_settle", network), early = await r54("letter_before_verify", network);
    assert.deepEqual([late.status, late.detail.cases.verify_refused.moved, late.detail.cases.settle_failed.moved], ["fail", 0, 1], late.said);
    assert.match(early.detail.error, /verify_refused, settle_failed/);
  }
});
test("R54 control: a shop that settles first and asks no /verify passes, and the case that was not reached is named", async () => {
  for (const network of NETS) {
    const r = await r54("letter_upfront", network);
    assert.equal(r.status, "pass", r.said);
    assert.deepEqual([r.detail.cases.verify_refused.moved, r.detail.cases.verify_refused.sold, r.detail.cases.settle_failed.moved], [1, true, 0], r.said);
    assert.deepEqual(r.detail.not_reached, ["verify_refused"], r.said);
  }
});
test("R54 catches a shop that settles first and lets the effect go out before that, and one that asks its payment service nothing", async () => {
  for (const network of NETS) {
    const early = await r54("letter_upfront_early", network), nobody = await r54("letter_asks_nobody", network);
    assert.equal(early.status, "fail", early.said);
    assert.match(early.detail.error, /after a refused payment: settle_failed\./);
    assert.deepEqual(early.detail.not_reached, ["verify_refused"], early.said);
    assert.equal(nobody.status, "fail", nobody.said);
    assert.match(nobody.detail.error, /verify_refused, settle_failed/);
  }
});
test("R54 does not apply where the seller says that the effect is taken back, and the number is told all the same", async () => {
  const without = await r54("letter_called_back");
  assert.equal(without.status, "fail", without.said);
  assert.match(without.detail.error, /--effects-taken-back/, "the word is named to a seller who may have such a shop");
  const word = await r54("letter_called_back", EVM, { takenBack: true });
  assert.equal(word.status, "not_applicable", word.said);
  assert.match(word.detail.rests_on, /the seller's word \(--effects-taken-back\)/);
  assert.equal(word.detail.cases.settle_failed.moved, 1);
  assert.equal((await r54("", EVM, { takenBack: true })).status, "pass", "a shop that sends nothing early passes with the word too");
});
test("R54 is not graded without the address, without a number there, or where a paid request does not move it by one", async () => {
  const none = await r54("", EVM, { effects: undefined });
  assert.deepEqual([none.status, none.calls], ["unsupported", 0], none.said);
  assert.match(none.detail.reason, /--effects-url/);
  assert.match((await r54("", EVM, (b: string) => ({ effects: `${b}/orders` }))).detail.reason, /did not answer 200 with one number/);
  const still = http.createServer((_q, r) => r.end("7"));
  await new Promise<void>((ok) => still.listen(0, "127.0.0.1", ok));
  try {
    const r = await r54("letter_before_settle", EVM, { effects: `http://127.0.0.1:${(still.address() as AddressInfo).port}/` });
    assert.equal(r.status, "unsupported", r.said);
    assert.match(r.detail.reason, /moved the number by 0 and not by one/);
  } finally { still.closeAllConnections(); still.close(); }
});
test("R54 gives no pass when one of its two cases says nothing: an error before the payment service was asked, or a number that can't be read", async () => {
  // the first sale is the control, the second meets a no of /verify and the third one of /settle; each sale looks at the number before and after
  for (const [fault, broken, status, why] of [["", { sale: 2 }, "unsupported", /verify_refused \(HTTP 503, and the payment service was not asked\)/], ["", { sale: 3 }, "unsupported", /settle_failed \(HTTP 503, and/],
    ["", { look: 4 }, "unsupported", /verify_refused \(the number could not be read\)/], ["", { look: 5 }, "unsupported", /settle_failed \(the number could not be read\)/],
    ["letter_before_settle", { sale: 2 }, "fail", /after a refused payment: settle_failed\./]] as [OrderFault, { sale?: number; look?: number }, string, RegExp][]) {
    const d = await startDouble(0), shop = await startOrderServer(d.url, fault, EVM);
    let sales = 0, looks = 0;
    const front = http.createServer(async (q, r) => {
      let body = ""; try { for await (const c of q) body += c; } catch { return; }
      const h = q.headers["payment-signature"] as string | undefined;
      if ((h && ++sales === broken.sale) || (q.url === "/letters" && ++looks === broken.look)) return void r.writeHead(503).end();
      const got = await fetch(`${shop.base}${q.url}`, { method: q.method, ...(q.method === "POST" ? { body } : {}), headers: { "content-type": "application/json", ...(h ? { "PAYMENT-SIGNATURE": h } : {}) } });
      r.writeHead(got.status, Object.fromEntries(got.headers)).end(await got.text());
    });
    await new Promise<void>((ok) => front.listen(0, "127.0.0.1", ok));
    const base = `http://127.0.0.1:${(front.address() as AddressInfo).port}`;
    try {
      const [r] = await probe(`${base}/order?id=mug`, d, { effects: `${base}/letters`, network: EVM, method: "POST", body: "{}" });
      assert.equal(r.status, status, JSON.stringify(r, null, 1));
      assert.match(String(r.detail.reason ?? r.detail.error), why);
      assert.equal(r.detail.not_reached, undefined, "that name is for a shop that sold rightly");
    } finally { front.closeAllConnections(); front.close(); await shop.close(); await d.close(); }
  }
});
test("--effects-url and --effects-taken-back are handed from the command line to R54, as a warning", async () => {
  const cli = (args: string[]) => new Promise<{ code: number; out: string; err: string }>((ok) => execFile(process.execPath, [fileURLToPath(new URL("../src/cli.js", import.meta.url)), "probe", ...args],
    { maxBuffer: 1 << 26 }, (e, out, err) => ok({ code: Number(e?.code ?? 0), out, err })));
  const [port] = await freePorts(1), shop = await startOrderServer(`http://127.0.0.1:${port}`, "letter_before_settle"), body = join(mkdtempSync(join(tmpdir(), "x402-r54-")), "empty.json");
  writeFileSync(body, "{}");
  try {
    const args = ["--resource", `${shop.base}/order?id=mug`, "--method", "POST", "--body", body, "--port", String(port), "--network", EVM, "--timeout", "4"], at = ["--effects-url", `${shop.base}/letters`];
    const said = (r: { out: string; err: string }) => { assert.ok(r.out, r.err.slice(0, 400)); return JSON.parse(r.out).results.filter((x: any) => x.check.startsWith("R54 ")); };
    const r = await cli([...args, ...at]), rows = said(r);
    assert.deepEqual(rows.map((x: any) => [x.status, x.severity]), [["fail", "warning"]], JSON.stringify(rows, null, 1));
    assert.ok(JSON.parse(r.out).warnings.some((w: any) => w.check === "R54"));
    assert.deepEqual(said(await cli([...args, ...at, "--effects-taken-back"])).map((x: any) => x.status), ["not_applicable"]);
    const without = await cli([...args, "--executed", `${shop.base}/letters`]);
    assert.deepEqual(said(without), [], "without the address there is no result");
    assert.match(JSON.parse(without.out).skipped.find((s: any) => s.id === "R54").needs, /^--effects-url URL/);
    const alone = await cli([...args, "--effects-taken-back"]);
    assert.equal(alone.code, 2);
    assert.match(alone.err, /--effects-taken-back goes with --effects-url/);
    const far = await cli([...args, "--effects-url", "https://shop.example/letters"]);
    assert.deepEqual([far.code, /--effects-url off loopback needs --operator-permission/.test(far.err)], [2, true], far.err.slice(0, 300));
  } finally { await shop.close(); }
});
