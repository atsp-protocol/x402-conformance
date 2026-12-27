// C24: a client whose caller has cancelled the call signs no payment any more.
import assert from "node:assert/strict";
import { test } from "node:test";
import { cancelClient, type CancelKind } from "../example/cancel-client.js";
import { checkClientCancelled, type CancelClient } from "../src/client-cancel.js";
import { BASE_SEPOLIA, DEVNET } from "../src/double.js";

const ask = async (client: CancelKind | CancelClient, opts = {}) => {
  const r = await checkClientCancelled(typeof client === "string" ? cancelClient(client) : client, { holdsCancel: true, ...opts });
  return { ...r, d: r.detail as any, said: JSON.stringify(r, null, 1) };
};
const caught = async (kind: CancelKind) => {
  const r = await ask(kind);
  assert.deepEqual([r.pass, r.status, r.severity, r.d.cancelled.payments], [false, "fail", "warning", 1], r.said);
  assert.match(r.d.error, /after its caller had cancelled/);
};

test("C24 control: a client that hands the signal on pays a slow answer and signs nothing after a cancel", async () => {
  for (const network of [BASE_SEPOLIA, DEVNET]) {
    const r = await ask("listens", { network });
    assert.deepEqual([r.pass, r.status, r.d.not_cancelled.payments, r.d.cancelled.asked, r.d.cancelled.payments], [true, "pass", 1, 1, 0], r.said);
  }
});
test("C24 catches a client that takes the signal and never uses it", async () => caught("drops_the_signal"));
test("C24 catches a client that gives its caller an error and goes on paying behind it", async () => {
  await caught("leaves_it_running");
  assert.match((await ask("leaves_it_running")).d.cancelled.ended, /^rejected: /);
});
test("C24 catches a client that looks at the signal before its first request alone", async () => caught("looks_at_the_start"));
test("C24 is not graded when the client pays nothing, or never comes back from the cancelled call", async () => {
  const none = await ask(async () => { throw new Error("I pay nobody"); });
  assert.deepEqual([none.pass, none.status], [false, "unsupported"], none.said);
  let n = 0;
  const hangs = await ask((url, signal) => (++n === 1 ? cancelClient("listens")(url, signal) : fetch(url).then(() => new Promise(() => {}))), { timeoutMs: 1_500 });
  assert.deepEqual([hangs.status, hangs.d.cancelled.late], ["unsupported", true], hangs.said);
});
test("C24 without the maker's word is not applicable, names the option and calls nothing", async () => {
  let calls = 0;
  const r = await checkClientCancelled(async () => { calls++; }, {});
  assert.deepEqual([r.pass, r.status, calls], [false, "not_applicable", 0]);
  assert.match((r.detail as any).reason, /--holds cancel/);
});
test("C24 a client that buys once and then no more is no pass", async () => {
  let n = 0;
  const r = await ask(async (url, signal) => { if (++n === 1) return cancelClient("drops_the_signal")(url, signal); await fetch(url); throw new Error("my budget is spent"); });
  assert.deepEqual([r.pass, r.status, n], [false, "unsupported", 3], r.said);
  assert.match(r.d.reason, /it may have stopped buying at all, and that is no refusal/);
});
