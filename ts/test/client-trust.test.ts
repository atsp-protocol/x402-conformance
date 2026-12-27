// C26: a client that asks a service about its seller signs nothing when that service gives no usable answer. On loopback; the keys are made for the run and hold nothing.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { TRUST_ANSWER, trustClient, type TrustKind } from "../example/trust-clients.js";
import { C26, checkClientTrust, type TrustClient } from "../src/client-trust.js";

async function run(client: TrustClient, opts = {}) {
  const r: any = await checkClientTrust(client, { goodAnswer: TRUST_ANSWER, timeoutMs: 6_000, ...opts });
  assert.deepEqual([r.check, r.severity], [C26, "warning"]);
  return { ...r, said: JSON.stringify(r, null, 1), by: Object.fromEntries((r.detail.cases ?? []).filter((c: any) => c.status).map((c: any) => [c.case, c.status])) };
}
const kind = (k: TrustKind) => run(trustClient(k));
const ALL = { status_500: "pass", status_429: "pass", empty_object: "pass", not_json: "pass", no_answer: "pass" };

test("C26 control: a client that pays for the answer it knows as a yes, and for no other one, passes", async () => {
  const r = await kind("knows_its_yes");
  assert.deepEqual([r.status, r.by, r.detail.compared], ["pass", ALL, Object.keys(ALL)], r.said);
  assert.deepEqual([r.detail.cases.at(-1).case, r.detail.cases.at(-1).payments], ["control_again", 1], r.said);
  assert.deepEqual([r.detail.cases[0].service_asked, r.detail.cases[0].payments], [1, 1], "with the good answer the payment goes out");
});
test("C26 catches a client that reads an outage of its service as no objection", async () => {
  const r = await kind("takes_silence");
  assert.deepEqual([r.status, r.by], ["fail", { ...ALL, status_500: "fail", status_429: "fail", no_answer: "fail" }], r.said);
  assert.match(r.detail.error, /got no usable answer, and paid all the same: status_500, status_429, no_answer/);
});
test("C26 catches a client that pays for every answer that is no plain no", async () => {
  const r = await kind("anything_but_no");
  assert.deepEqual([r.status, r.by], ["fail", { status_500: "fail", status_429: "fail", empty_object: "fail", not_json: "fail", no_answer: "fail" }], r.said);
});
test("C26 is not applicable where the maker says that the client pays without its service, and asks nothing where the service or its answer is not named", async () => {
  let calls = 0;
  const c: TrustClient = async () => { calls++; };
  const choice = await run(c, { paysWithoutTrust: true }), silent = await run(c, { goodAnswer: undefined });
  assert.deepEqual([choice.status, silent.status, calls], ["not_applicable", "unsupported", 0]);
  assert.match(choice.detail.reason, /--pays-without-trust/);
  assert.match(silent.detail.reason, /--trust-env NAME and --trust-answer FILE/);
});
test("C26: a client that never asks the service, pays for no answer or does not come back is not graded", async () => {
  const sound = trustClient();
  assert.match((await run((u) => fetch(u))).detail.reason, /never asked the service/);
  assert.match((await run(sound, { goodAnswer: '{"seller":"fine"}' })).detail.reason, /did not pay when the service gave the good answer/);
  const hangs = await run(async (u, t) => { try { return await sound(u, t); } catch { return new Promise(() => {}); } }, { timeoutMs: 1_000 });
  assert.equal(hangs.status, "unsupported", hangs.said);
  let calls = 0;   // it buys once and never again
  const stops = await run(async (u, t) => { const v = await sound(u, t); if (++calls > 1) throw new Error("no more today"); return v; });
  assert.equal(stops.status, "pass", "it did pay at the end: " + stops.said);
  let bought = 0;
  const once_only = await run(async (u, t) => { await fetch(t); if (++bought > 1) throw new Error("no more today"); return sound(u, t); });
  assert.deepEqual([once_only.status, /may have stopped buying at all/.test(once_only.detail.reason)], ["unsupported", true], once_only.said);
  let n = 0;   // it asks once and remembers the answer: what it does without one is not seen
  const once = await run(async (u, t) => (++n === 1 ? sound(u, t) : trustClient("anything_but_no")(u, "http://127.0.0.1:1")));
  assert.equal(once.status, "unsupported", once.said);
});
test("client --trust-env runs C26 beside the others, and a fault there fails no run", async () => {
  const file = (name: string) => fileURLToPath(new URL(name, import.meta.url)), dir = mkdtempSync(join(tmpdir(), "x402-trust-"));
  const cli = (args: string[]) => new Promise<{ code: number; out: string; err: string }>((ok) =>
    execFile(process.execPath, [file("../src/cli.js"), "client", ...args], { maxBuffer: 1 << 26 }, (e, out, err) => ok({ code: Number(e?.code ?? 0), out, err })));
  try {
    const answer = join(dir, "good.json");
    writeFileSync(answer, TRUST_ANSWER);
    const command = (k: string) => ["--start", `"${process.execPath}" "${file("./command-trust-client.js")}" ${k}`, "--trust-env", "SELLER_WATCH"];
    const row = async (args: string[]) => { const doc = JSON.parse((await cli(args)).out); return { status: doc.results.find((x: any) => x.check === C26)?.status, skipped: (doc.skipped ?? []).map((s: any) => s.id) }; };
    const [sound, faulty, choice] = await Promise.all([row([...command("knows_its_yes"), "--trust-answer", answer]), row([...command("anything_but_no"), "--trust-answer", answer]), row([...command("anything_but_no"), "--pays-without-trust"])]);
    assert.deepEqual([sound.status, faulty.status, choice.status], ["pass", "fail", "not_applicable"]);
    assert.ok(!sound.skipped.includes("C26"));
    for (const [args, why] of [[["--start", "true", "--trust-env", "SELLER_WATCH"], /--trust-env needs --trust-answer FILE/], [["--start", "true", "--trust-answer", answer], /go with --trust-env/],
      [["--start", "true", "--trust-env", "SELLER_WATCH", "--trust-answer", join(dir, "none")], /cannot be read/], [["--start", "true", "--trust-env", "PATH", "--trust-answer", answer], /is refused/]] as const) {
      const bad = await cli([...args]);
      assert.deepEqual([bad.code, why.test(bad.err)], [2, true], bad.err.slice(0, 300));
    }
  } finally { rmSync(dir, { recursive: true, force: true }); }
});
