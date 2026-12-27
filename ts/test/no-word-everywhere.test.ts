// A sound shop has a bad moment: one of its answers is an error, a limit or silence. No check of the seller's side may fail it for that, and none may pass it
// where that very answer was the one that decides: nothing was compared then. Each check has a row (no-word-rows*.ts) with its probe and a sound shop, and each
// request of that run is turned, one after the other. THE GATE below holds the rows against the catalogue: a new check without a row is red here.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { look, type Row, wrongWords } from "./no-word-frame.js";
import { partOf, ROWS } from "./no-word-run.js";

/** The seller's checks that have no row, each with the reason. */
const NO_ROW: Record<string, string> = {
  X5: "it asks a buyer: the check's own MCP server sells, and the client under test is asked nothing by the check",
  X6: "it asks a wallet, which buys: the check's own sellers stand on the other side, and no shop is asked",
};

/** The ids of the seller's side: R, W, U, B, X and G1. Asked of src/x402conf/spec.py, where the catalogue is written by hand: ts/src/catalog.ts is made from it later. */
const catalogue = (JSON.parse(execFileSync("python3", ["-c", "import json; from x402conf.spec import CATALOG; print(json.dumps(list(CATALOG)))"],
  { encoding: "utf8", env: { ...process.env, PYTHONPATH: fileURLToPath(new URL("../../../src", import.meta.url)) } })) as string[]).filter((id) => /^(?:[RWUBX]\d|G1$)/.test(id));

test("the gate: every check of the seller's side has a row or a reason, and no name stands here that the catalogue doesn't have", () => {
  assert.ok(catalogue.length >= 84, `the catalogue was read: ${catalogue.length}`);
  const rows = [...new Set(Object.values(ROWS).flatMap((r) => r.ids))], named = [...rows, ...Object.keys(NO_ROW)];
  assert.deepEqual(named.filter((id, i) => named.indexOf(id) !== i), [], "a check has a row, or a reason why it has none: one of the two");
  assert.deepEqual(catalogue.filter((id) => !named.includes(id)), [], "a check of the seller's side without a row: give it one in ts/test/no-word-rows.ts, with a sound shop");
  assert.deepEqual(named.filter((id) => !catalogue.includes(id)), [], "no check of the catalogue");
  for (const [id, why] of Object.entries(NO_ROW)) assert.ok(why.length > 40, `${id}: say why it has no row`);
  for (const r of Object.values(ROWS)) for (const [id, { why }] of [...Object.entries(r.passes ?? {}), ...Object.entries(r.mayFail ?? {})]) assert.ok(r.ids.includes(id) && why.length > 30, `${id}: say why`);
});

test("the claim can be broken: a check that fails the sound shop, or passes behind the request that decides, is told", () => {
  const seen = { n: 2, method: "GET", path: "/paid", paid: true, nthPaid: 1, nthSignIn: 0 }, turn = { status: 503, n: 2, alone: true };
  const row: Row = { ids: ["R2"], start: async () => { throw new Error("not started"); } }, says = (status: string) => [{ check: "R2 a check", pass: status === "pass", status, detail: {} }] as any;
  assert.match(wrongWords(row, turn, says("fail"), [seen])[0], /^R2 FAILS the sound shop, 503 at request 2 alone/);
  assert.match(wrongWords(row, turn, says("pass"), [seen])[0], /^R2 PASSES/);
  for (const status of ["unsupported", "not_applicable"]) assert.deepEqual(wrongWords(row, turn, says(status), [seen]), []);
  assert.match(wrongWords(row, turn, [], [seen], "it broke")[0], /^THE PROBE THROWS/);
  const quiet: Row = { ...row, passes: { R2: { when: (t) => t.every((q) => !q.paid), why: "of this test" } } };
  assert.equal(wrongWords(quiet, turn, says("pass"), [seen]).length, 1, "the request that decides is still asked");
  assert.deepEqual(wrongWords(quiet, turn, says("pass"), [{ ...seen, paid: false }]), []);
  assert.match(wrongWords({ ...quiet, passes: { R2: { ...quiet.passes!.R2, says: /not_seen/ } } }, turn, says("pass"), [{ ...seen, paid: false }])[0], /doesn't name what it did not see/);
});

test("the front turns an answer in three ways: in the shop's place, with all after it, and behind the shop, which has done its work then", async () => {
  let charged = 0;
  const own = ROWS["one payment at once"], row: Row = { ...own, start: async (f, inside) => { const s = await own.start(f, inside); return { ...s, run: async (at, d) => { const r = await s.run(at, d); charged = d.successes.length; return r; } }; } };
  const all = (await look(row, null)).seen.length;
  const place = await look(row, { status: 503, n: 1, alone: true }), after = await look(row, { status: 503, n: 2, alone: false });
  assert.deepEqual([place.turned.map((q) => q.shopSaid), after.turned.length, charged], [[undefined], all - 1, 0], "the shop was asked for nothing");
  const behind = await look(row, { status: 503, n: 2, alone: true, behind: true });
  assert.deepEqual([behind.turned.length, behind.turned[0].paid, charged], [1, true, 1], "the shop has settled, and its answer is lost");
  assert.ok(behind.turned[0].shopSaid, "and what it had said is kept");
});

// The rows themselves run in four files, side by side: no-word-everywhere-1 to -4. Together they are all of them.
test("the four files run every row once", () => {
  const parts = [1, 2, 3, 4].map(partOf), all = parts.flat().map(([name]) => name);
  assert.deepEqual([...all].sort(), Object.keys(ROWS).sort());
  assert.equal(new Set(all).size, all.length);
  for (const n of [1, 2, 3, 4]) assert.match(readFileSync(fileURLToPath(new URL(`../../test/no-word-everywhere-${n}.test.ts`, import.meta.url)), "utf8"), new RegExp(`runRows\\(${n}\\);`));
});
