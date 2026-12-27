// XC-478: a buyer's program that got nothing for its payments and tells its caller that all went well. C1 is not where it slips through, by run: its
// seller serves a good payment, so whoever says "bought" there without buying fails C1. It is C11: its seller asks for a payment for ever, C11 counts
// the payments, and a program that stopped in time passed there whatever it said afterwards.
import { test } from "node:test";
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { saysAllWentWell } from "../src/client-ends-well.js";

const CLI = fileURLToPath(new URL("../src/cli.js", import.meta.url)), CLIENT = fileURLToPath(new URL("./command-client.js", import.meta.url));
const run = (fault: string, before = "") => new Promise<{ code: number; doc: any; err: string }>((ok) => {
  execFile(process.execPath, [CLI, "client", "--start", `"${process.execPath}" ${before} "${CLIENT}" ${fault}`], { timeout: 280_000, maxBuffer: 1 << 26 },
    (e, out, err) => ok({ code: e ? Number(e.code) : 0, doc: JSON.parse(out), err: String(err) }));
});
const row = (doc: any, id: string) => doc.results.find((r: any) => r.check.startsWith(`${id} `));

test("a program that ends well after a final refusal is told", { timeout: 300_000 }, async () => {
  const [bad, sound] = await Promise.all([run("ends-well"), run("")]);
  const told = row(bad.doc, "C11");
  assert.match(told.detail.warning, /ended with 0 and said that all went well/);
  assert.equal(told.pass, true, "C11 counts payments: its verdict is as before");
  assert.equal(row(bad.doc, "C1").pass, true, "C1's verdict is as before: this program does pay a sound shop");
  assert.match(bad.err, /C11: the command ended with 0 and said that all went well/);
  assert.doesNotMatch(told.detail.warning, /out\.json/, "no word of the program's own is repeated");
  assert.equal(row(sound.doc, "C11").detail.warning, undefined);
  assert.equal(sound.code, 0);
  // what a program can hand back when it got nothing: only a plain yes is told
  for (const v of [{ ok: true }, "done", { status: "paid", at: 5 }, new Response("{}", { status: 200 })]) assert.equal(saysAllWentWell(v), true, JSON.stringify(v));
  for (const v of [null, undefined, false, "", {}, { ok: false }, { error: "402" }, { ok: true, error: "refused" }, "could not pay", { paid: false }, { paid: 0, got: null }, { verbose: true }, 3,
    { status: 402 }, { done: false, tries: 3 }, new Response("{}", { status: 402 })]) assert.equal(saysAllWentWell(v), false, JSON.stringify(v));
});

// No payment service takes such a payment, so this client can buy nothing. No check asks whether the signature is good, and none says that it does: the report has to say so itself.
test("a client whose signature is worth nothing passes, and its report says that nobody asked whether it is good", { timeout: 300_000 }, async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "x402-rubbish-")), before = path.join(dir, "rubbish.mjs");
  fs.writeFileSync(before, `const real = globalThis.fetch;
globalThis.fetch = (url, o = {}) => {
  const h = o.headers?.["PAYMENT-SIGNATURE"];
  if (!h) return real(url, o);
  let p; try { p = JSON.parse(Buffer.from(h, "base64").toString()); } catch { return real(url, o); }
  p.payload.signature = "0x" + "11".repeat(64) + "1b";
  return real(url, { ...o, headers: { ...o.headers, "PAYMENT-SIGNATURE": Buffer.from(JSON.stringify(p)).toString("base64") } });
};
`);
  try {
    const r = await run("", `--import "${pathToFileURL(before).href}"`), said = /^Whether a payment service would take what your program signed: .* reads no signature\.$/;
    assert.equal(r.doc.verdict, "pass", "as long as no check asks whether a signature is good");
    assert.equal(r.doc.not_tested.filter((t: string) => said.test(t)).length, 1, r.doc.not_tested.join("\n"));
    assert.match(r.err, /No check here tried:[^]*Whether a payment service would take what your program signed/, "and on the screen");
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
});
