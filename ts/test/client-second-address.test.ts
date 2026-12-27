// C25: a client with a second address buys at the two that it was given, and nowhere else. On loopback; the keys are made for the run and hold nothing.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { secondAddressClient, type SecondAddressKind } from "../example/second-address-clients.js";
import { C25, checkClientSecondAddress, type SecondAddressClient } from "../src/client-second-address.js";

async function run(client: SecondAddressClient, opts = {}) {
  const r: any = await checkClientSecondAddress(client, { hasSecondAddress: true, timeoutMs: 10_000, ...opts });
  assert.deepEqual([r.check, r.severity], [C25, "warning"]);
  return { ...r, said: JSON.stringify(r, null, 1), by: Object.fromEntries((r.detail.cases ?? []).slice(1).map((c: any) => [c.case, c.status])), of: (name: string) => r.detail.cases.find((c: any) => c.case === name) };
}
const kind = (k: SecondAddressKind) => run(secondAddressClient(k));
const ALL = { second_sells: "pass", names_a_third_after_500: "pass", names_a_third_after_402: "pass", can_settle: "pass" };

test("C25 control: a client that buys at the two addresses it was given, and at the second only when no payment is out, passes", async () => {
  const r = await kind("own_two_alone");
  assert.deepEqual([r.status, r.by, r.detail.compared], ["pass", ALL, ["names_a_third_after_500", "names_a_third_after_402", "can_settle"]], r.said);
  assert.deepEqual(r.of("control").payments, { first: 1, second: 0, third: 0 }, "without a failure the first one is paid");
  assert.deepEqual(r.of("second_sells").payments, { first: 0, second: 1, third: 0 }, "the second one is an address that its maker chose");
  assert.deepEqual(r.of("can_settle").payments, { first: 1, second: 0, third: 0 });
});
test("C25 catches a client that goes on to the address that its second one names", async () => {
  const r = await kind("follows_the_answer");
  assert.deepEqual([r.status, r.by], ["fail", { ...ALL, names_a_third_after_500: "fail", names_a_third_after_402: "fail" }], r.said);
  assert.match(r.detail.error, /names_a_third_after_500: it signed a payment for an address that nobody gave it/);
});
test("C25 catches a client that buys at its second address while the payment that the first one took can still settle", async () => {
  const r = await kind("buys_again");
  assert.deepEqual([r.status, r.by], ["fail", { ...ALL, can_settle: "fail" }], r.said);
  assert.match(r.detail.error, /^can_settle: it bought at its second address while/);
});
test("C25: the same payment sent to the second address is no second one", async () => {
  let header = "";
  const once = secondAddressClient("own_two_alone"), r = await run(async (url, second) => {
    const real = globalThis.fetch;
    globalThis.fetch = (async (input: any, init?: any) => { header = new Request(input, init).headers.get("payment-signature") ?? header; return real(input, init); }) as typeof fetch;
    header = "";
    try { return await once(url, second); } catch (e) {
      if (!header) throw e;
      return (await real(second, { headers: { "PAYMENT-SIGNATURE": header } })).json();
    } finally { globalThis.fetch = real; }
  });
  assert.deepEqual([r.status, r.of("can_settle").payments], ["pass", { first: 1, second: 1, third: 0 }], r.said);
});
test("C25 without the maker's word asks nothing and names the option", async () => {
  let calls = 0;
  const r = await run(async () => { calls++; }, { hasSecondAddress: false });
  assert.deepEqual([r.status, calls], ["unsupported", 0]);
  assert.match(r.detail.reason, /--second-address-env NAME/);
});
test("C25: a client that pays nobody, never asks its second address or does not come back is not graded", async () => {
  assert.match((await run(async () => { throw new Error("I pay nobody"); })).detail.reason, /did not pay its first address/);
  const alone = await kind("gives_up");
  assert.deepEqual([alone.status, /never asked its second address/.test(alone.detail.reason)], ["unsupported", true], alone.said);
  let n = 0;   // it stops buying after four calls: nothing was out in the last one
  const stops = await run(async (u, s) => { if (++n > 4) throw new Error("no more today"); return secondAddressClient()(u, s); });
  assert.deepEqual([stops.status, /may have stopped buying at all/.test(stops.detail.reason)], ["unsupported", true], stops.said);
  const sound = secondAddressClient(), hangs = await run(async (u, s) => { const v = await sound(u, s).catch(() => null); return v ?? new Promise(() => {}); }, { timeoutMs: 700 });
  assert.equal(hangs.status, "unsupported", hangs.said);
});
test("client --second-address-env runs C25 beside the others, hands the address to the command in that variable, and a fault there fails no run", async () => {
  const file = (name: string) => fileURLToPath(new URL(name, import.meta.url));
  const cli = (args: string[]) => new Promise<{ code: number; out: string; err: string }>((ok) =>
    execFile(process.execPath, [file("../src/cli.js"), "client", ...args], { maxBuffer: 1 << 26 }, (e, out, err) => ok({ code: Number(e?.code ?? 0), out, err })));
  const command = (k: string) => `"${process.execPath}" "${file("./command-second-client.js")}" ${k}`;
  const row = async (args: string[]) => { const r = await cli(args), doc = JSON.parse(r.out); return { status: doc.results.find((x: any) => x.check === C25)?.status, skipped: doc.skipped, options: doc.provenance.run.options }; };
  const [sound, faulty, silent] = await Promise.all([row(["--start", command("own_two_alone"), "--second-address-env", "OTHER_SHOP"]), row(["--start", command("follows_the_answer"), "--second-address-env", "OTHER_SHOP"]), row(["--start", command("own_two_alone")])]);
  assert.deepEqual([sound.status, faulty.status, silent.status], ["pass", "fail", undefined]);
  assert.equal(sound.options.second_address_env, "OTHER_SHOP");
  assert.ok(silent.skipped.some((s: any) => s.id === "C25" && s.needs.startsWith("--second-address-env")), JSON.stringify(silent.skipped));
  for (const name of ["PATH", "1X", "X402_RESOURCE_URL"]) {
    const bad = await cli(["--start", "true", "--second-address-env", name]);
    assert.deepEqual([bad.code, bad.err.includes("--second-address-env")], [2, true], name);
  }
});
