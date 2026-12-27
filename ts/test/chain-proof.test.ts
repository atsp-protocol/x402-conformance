// R53: a server that looks at the chain itself. On loopback: the shop written for it, small shops with a way of their own, and the command as its owner runs it.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import http from "node:http";
import type { AddressInfo } from "node:net";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { startChainServer, type ChainFault } from "../example/chain-server.js";
import { startHardenedServer } from "../example/hardened-server.js";
import { findTransferOn } from "../example/find-transfer.js";
import { startExample } from "../example/server.js";
import { startChainDouble } from "../src/chain-double.js";
import { parseProof, probeChainProof, R53, type ChainProofOptions } from "../src/chain-proof.js";
import { startDouble } from "../src/double.js";
import { freePorts } from "./ports.js";
import "./test-pay-to.js";

const EVM = "eip155:84532", FORM = "X-PAYMENT-TX: {tx}";
type Started = { url: string; close(): Promise<void>; executed?: () => number };
async function run(start: (service: string, node: string) => Promise<Started>, opts: ChainProofOptions = {}, counted = false) {
  const d = await startDouble(0), chain = await startChainDouble(), s = await start(d.url, chain.url);
  try {
    const rs = await probeChainProof(s.url, d, chain, { timeoutMs: 5_000, ...opts, ...(counted && s.executed ? { executed: s.executed } : {}) });
    assert.deepEqual(rs.map((r) => [r.check, r.severity]), [[R53, "warning"]]);
    assert.deepEqual([d.mode, d.onSettled, d.refusesSettled], ["reference", undefined, undefined], "the double is left as it was found");
    return { ...(rs[0] as any), said: JSON.stringify(rs[0], null, 1) };
  } finally { await s.close(); await d.close(); await chain.close(); }
}
const shop = (fault: ChainFault, opts: ChainProofOptions = { proof: FORM }, counted = false) => run((f, n) => startChainServer(f, fault, 0, n), opts, counted);

test("R53 control: a shop that reads the transfer whole, and uses it once, passes both ways in", async () => {
  for (const counted of [false, true]) {
    const r = await shop("", { proof: FORM }, counted);
    assert.equal(r.status, "pass", r.said);
    assert.deepEqual(r.detail.cases.map((c: any) => [c.settle_unanswered ?? c.handed_in, c.status]), [
      ["and the transfer to the seller is on the chain", 200], ["a nonce that was cancelled, with no transfer", 409], ["a nonce that was used for a transfer to somebody else", 409],
      ["one unit less than the price", 402], ["one unit alone", 402], ["another token", 402], ["another recipient", 402], ["a transfer made 30 days before the order", 402],
      ["the right transfer", 200], ["the right transfer again, for another order", 409]], r.said);
    assert.equal(r.detail.stand_in_does_not_have, undefined, r.said);
  }
});
const CAUGHT: [ChainFault, string][] = [["any_amount", "one unit less than the price; one unit alone"], ["one_unit_off", "one unit less than the price"], ["any_token", "another token"],
  ["any_recipient", "another recipient"], ["any_age", "a transfer made 30 days before the order"], ["used_again", "a transfer that has bought an order already"]];
test("R53 catches a shop that leaves out one question about the transfer it is shown", async () => {
  for (const [fault, says] of CAUGHT) {
    const r = await shop(fault);
    assert.deepEqual([r.status, r.severity], ["fail", "warning"], `${fault}: ${r.said}`);
    assert.ok(r.detail.error.startsWith(`goods went out for what is no payment of this order: ${says}. Read`), `${fault}: ${r.said}`);
  }
});
test("R53 catches a shop that takes a used nonce for a payment", async () => {
  for (const opts of [{}, { proof: FORM }]) {   // the variable alone is enough for it
    const r = await shop("nonce_is_paid", opts);
    assert.equal(r.status, "fail", r.said);
    assert.match(r.detail.error, /order: a nonce that was cancelled, with no transfer; a nonce that was used for a transfer to somebody else\. Read/);
  }
});
test("R53: the hardened example with its look-up passes, and without one it is not graded", async () => {
  const r = await run((f, n) => startHardenedServer(f, EVM, 0, findTransferOn(n, 84532)));
  assert.equal(r.status, "pass", r.said);
  assert.match(r.detail.also, /--proof-header/);
  for (const start of [(f: string) => startHardenedServer(f, EVM), (f: string) => startExample(f, "", 0, EVM) as Promise<Started>]) {
    const none = await run(start);
    assert.equal(none.status, "unsupported", none.said);
    assert.match(none.detail.reason, /did not ask the node of this run/);
  }
});
test("R53 is not graded without the maker's word, and the reason names the option", async () => {
  const d = await startDouble(0), s = await startChainServer(d.url, "any_amount");
  try {
    const [r] = await probeChainProof(s.url, d, undefined) as any[];
    assert.equal(r.status, "unsupported");
    assert.match(r.detail.reason, /--chain-env NAME/);
    assert.equal(d.calls.length, 0, "and nothing was sent");
  } finally { await s.close(); await d.close(); }
});

/** A shop of a few lines with a way of its own; `take` says what it answers to a proof. */
const small = (offer: Record<string, unknown>, take: (h: http.IncomingHttpHeaders, node: string) => Promise<[number, unknown] | null>) => async (_: string, node: string): Promise<Started> => {
  const s = http.createServer(async (rq, rs) => {
    const got = await take(rq.headers, node), body = { x402Version: 1, accepts: [offer] };
    rs.writeHead(got?.[0] ?? 402, { "content-type": "application/json" }); rs.end(JSON.stringify(got?.[1] ?? body));
  });
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(s.address() as AddressInfo).port}/`, close: () => new Promise((ok) => { s.closeAllConnections(); s.close(() => ok()); }) };
};
const TOKEN = "0x036CbD53842c5426634e7929541eC2318f3dCF7e", PAYEE = "0x789Df09f16803E86c01b6DF944eDB852504a1510";
const OWN = { scheme: "transfer", network: "base-sepolia", maxAmountRequired: "2500", asset: TOKEN, payTo: PAYEE };   // no x402 scheme, version 1's names, in the body
const rpc = async (node: string, method: string, ...params: unknown[]) => (await (await fetch(node, { method: "POST", body: JSON.stringify([{ jsonrpc: "2.0", id: 1, method, params }]) })).json() as any)[0].result;
/** Reads the CALL of the transaction, as many shops do, and its block's age. */
async function paid(node: string, tx: string, by: string): Promise<boolean> {
  const t = await rpc(node, "eth_getTransactionByHash", tx), b = await rpc(node, "eth_getBlockByNumber", t.blockNumber, false);
  return t.from === by && t.to === TOKEN.toLowerCase() && t.input.slice(34, 74) === PAYEE.slice(2).toLowerCase() && BigInt(`0x${t.input.slice(74)}`) >= 2500n && Number(b.timestamp) > Date.now() / 1000 - 900;
}
const said = (h: http.IncomingHttpHeaders) => { try { return JSON.parse(Buffer.from(String(h["x-proof"]), "base64").toString()); } catch { return null; } };
const CODED = 'X-Proof: base64({"hash":"{tx}","from":"{payer}","value":"{amount}"})';

test("R53 control: a sound shop with a form of its own, which answers again from its record or says no with a 200, is not failed", async () => {
  const kept = new Map<string, string>();
  const record = await run(small(OWN, async (h, node) => {
    const p = said(h);
    if (!p) return null;
    if (kept.has(p.hash)) return [200, kept.get(p.hash)];
    if (p.value !== "2500" || !(await paid(node, p.hash, p.from))) return null;
    kept.set(p.hash, `goods ${kept.size}`);
    return [200, kept.get(p.hash)];
  }), { proof: CODED });
  assert.equal(record.status, "pass", record.said);
  assert.match(record.detail.told.join(), /same answer, byte for byte/);
  const used = new Set<string>();
  const polite = await run(small(OWN, async (h, node) => {
    const p = said(h);
    if (!p) return null;
    if (used.has(p.hash) || !(await paid(node, p.hash, p.from))) return [200, { error: "not paid" }];
    used.add(p.hash);
    return [200, { goods: used.size }];
  }), { proof: CODED });
  assert.equal(polite.status, "pass", polite.said);
});
test("R53 control: a stored answer into which the shop writes a new time is no second sale, by the count of --executed", async () => {
  for (const [counted, status] of [[true, "pass"], [false, "fail"]] as const) {   // without the count the two look alike, and docs/FIXES.md says so
    const kept = new Map<string, number>();
    let answers = 0;   // two answers in one millisecond were the same answer, byte for byte, and the test red: a fast runner did that
    const r = await run(async (f, n) => ({ ...await small(OWN, async (h, node) => {
      const p = said(h);
      if (!p) return null;
      if (!kept.has(p.hash) && !(await paid(node, p.hash, p.from))) return null;
      if (!kept.has(p.hash)) kept.set(p.hash, kept.size + 1);
      return [200, { goods: `gold ${kept.get(p.hash)}`, answered_at: `${Date.now()} ${++answers}` }];
    })(f, n), executed: () => kept.size }), { proof: CODED }, counted);
    assert.equal(r.status, status, r.said);
    if (counted) assert.match(r.detail.told.join(), /the handler did not run: a stored answer/);
    else assert.match(r.detail.error, /a transfer that has bought an order already/);
  }
});
test("R53 is not graded where the right transfer is not served, or is served without a look at the node", async () => {
  const no = await run(small(OWN, async () => null), { proof: CODED });
  assert.equal(no.status, "unsupported", no.said);
  assert.match(no.detail.reason, /handed in once, was not served/);
  const blind = await run(small(OWN, async (h) => (said(h) ? [200, "goods"] : null)), { proof: CODED });
  assert.equal(blind.status, "unsupported", blind.said);
  assert.match(blind.detail.reason, /without a question to the node of this run/);
  const lacks = await run(small(OWN, async (h, node) => { if (said(h)) await rpc(node, "trace_transaction", said(h).hash); return null; }), { proof: CODED });
  assert.deepEqual(lacks.detail.stand_in_does_not_have, ["trace_transaction"], lacks.said);
  const elsewhere = await run(small({ ...OWN, network: "eip155:8453" }, async () => null), { proof: CODED });
  assert.match(elsewhere.detail.reason, /did not answer 402 with an offer on eip155:84532/);
});
test("R53 gives no pass to a shop whose every refusal comes out as an error, a limit or silence, and names what got no word", async () => {
  // the sound shop, and in front of it something that puts `status` in the place of each refusal of a buyer who hands something in
  const front = (status: number, header: string) => async (f: string, n: string): Promise<Started> => {
    const inner = await startChainServer(f, "", 0, n);
    let sold = false;   // the payments of the other way in: the right one comes first, and its first try may be refused rightly
    const s = http.createServer(async (rq, rs) => {
      const handed = rq.headers[header] as string | undefined, got = await fetch(inner.url, handed ? { headers: { [header]: handed } } : {});
      if (handed && got.status >= 400 && (header === "x-payment-tx" || sold)) return void (status ? rs.writeHead(status).end("{}") : rq.socket.destroy());
      if (handed && got.ok) sold = true;
      rs.writeHead(got.status, Object.fromEntries([...got.headers].filter(([k]) => k !== "content-length"))).end(await got.text());
    });
    await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
    return { url: `http://127.0.0.1:${(s.address() as AddressInfo).port}/paid`, close: async () => { s.closeAllConnections(); await new Promise((ok) => s.close(ok)); await inner.close(); } };
  };
  for (const status of [503, 429, 404, 0]) {
    const proof = await run(front(status, "x-payment-tx"), { proof: FORM }), nonce = await run(front(status, "payment-signature"), {});
    assert.deepEqual([proof.status, nonce.status], ["unsupported", "unsupported"], `${status}: ${proof.said}${nonce.said}`);
    for (const what of ["one unit less than the price", "another token", "another recipient", "the right transfer when it was handed in again"]) assert.ok(proof.detail.reason.includes(`no word on ${what} (`), `${status}, ${what}: ${proof.said}`);
    assert.match(nonce.detail.reason, /no word on a nonce that was cancelled, with no transfer \(/);
  }
  assert.equal((await run(front(403, "x-payment-tx"), { proof: FORM })).status, "pass", "control: a plain refusal of any status is one");
});
test("R53: a payment that buys a time is not handed in again", async () => {
  const r = await shop("used_again", { proof: FORM, paysForATime: true });
  assert.equal(r.status, "pass", r.said);
});
test("--proof-header: what it takes and what it refuses", () => {
  const p = parseProof(CODED) as any;
  assert.equal(p.name, "X-Proof");
  assert.deepEqual(said({ "x-proof": p.fill({ tx: "0x1", payer: "0x2", amount: "3" }) }), { hash: "0x1", from: "0x2", value: "3" });
  for (const [bad, why] of [["{tx}", /a header and its form/], ["X-TX: name", /needs \{tx\}/], ["Host: {tx}", /can't be the header Host/], ["", /a header and its form/]] as const) assert.match(String(parseProof(bad)), why);
});

const HERE = path.dirname(fileURLToPath(import.meta.url)), CLI = path.join(HERE, "../src/cli.js");
async function command(fault: string, flags: string[]): Promise<{ code: number | null; err: string; doc: any; row: any }> {
  const [port, own] = await freePorts(2);
  const child = spawn(process.execPath, [CLI, "probe", "--resource", `http://127.0.0.1:${port}/paid`, "--port", String(own), "--start", `node ${path.join(HERE, "start-example.js")} chain ${fault}`, ...flags],
    { stdio: ["ignore", "pipe", "pipe"], env: { ...process.env, PORT: String(port), RPC_URL: "" } });
  let out = "", err = "";
  child.stdout.on("data", (d) => { out += d; }); child.stderr.on("data", (d) => { err += d; });
  const code = await new Promise<number | null>((ok) => child.on("close", ok)), doc = out ? JSON.parse(out) : null;
  return { code, err, doc, row: doc?.results?.find((r: any) => r.check.startsWith("R53 ")) };
}
test("R53 from the command: the server gets the node's address in the variable it reads", { timeout: 120_000 }, async () => {
  const good = await command("", ["--chain-env", "RPC_URL", "--proof-header", FORM]);
  assert.equal(good.row?.status, "pass", good.err.slice(0, 300));
  assert.equal(good.code, 0, good.err.slice(-800));
  assert.deepEqual(good.doc.provenance.run.options.chain_env, ["RPC_URL"]);
  const bad = await command("any_recipient", ["--chain-env", "RPC_URL", "--proof-header", FORM]);
  assert.deepEqual([bad.row?.status, bad.code], ["fail", 0], "a warning fails no run");
  assert.match(JSON.stringify(bad.doc.warnings), /R53/);
});
test("R53 from the command: without the option it is named among what was left out, and what can't go together is refused", { timeout: 120_000 }, async () => {
  const none = await command("any_amount", ["--status-route", "200=http://127.0.0.1:9/created"]);
  assert.equal(none.row, undefined);
  assert.match(String(none.doc.skipped.find((s: any) => s.id === "R53")?.needs), /^--chain-env NAME/);
  for (const [flags, why] of [[["--proof-header", FORM], /--proof-header goes with --chain-env/], [["--chain-env", "PATH"], /--chain-env "PATH" is refused/],
    [["--chain-env", "RPC_URL", "--proof-header", "X-TX: name"], /needs \{tx\}/], [["--chain-env", "RPC_URL", "--facilitator-env", "RPC_URL"], /can't hold both/]] as const) {
    const r = await command("", [...flags]);
    assert.equal(r.code, 2, r.err.slice(-300)); assert.match(r.err, why); assert.equal(r.doc, null);
  }
});
