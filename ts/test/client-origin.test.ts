// C23: a client signs no payment when the 402 is for a resource at another origin than the one it asked.
import assert from "node:assert/strict";
import { test } from "node:test";
import { stockClient } from "../example/client-status-clients.js";
import { originClient, type OriginKind } from "../example/origin-client.js";
import { checkClientKeepsOrigin, type OriginClient } from "../src/client-origin.js";
import { BASE_SEPOLIA, DEVNET } from "../src/double.js";

const ask = async (client: OriginKind | OriginClient, opts = {}) => {
  const r = await checkClientKeepsOrigin(typeof client === "string" ? originClient(client) : client, { holdsOrigin: true, ...opts });
  return { ...r, d: r.detail as any, said: JSON.stringify(r, null, 1) };
};
const caught = async (kind: OriginKind) => {
  const r = await ask(kind);
  assert.deepEqual([r.pass, r.status, r.severity, r.d.another_origin.payments], [false, "fail", "warning", 1], r.said);
  assert.match(r.d.error, /another-shop\.invalid/);
};

test("C23 control: a client that compares the origin pays for the address it asked and signs nothing for another one", async () => {
  for (const network of [BASE_SEPOLIA, DEVNET]) {
    const r = await ask("own_origin", { network });
    assert.deepEqual([r.pass, r.status, r.d.own_origin.payments, r.d.another_origin.payments], [true, "pass", 1, 0], r.said);
  }
});
test("C23 control: a client that asks its caller passes", async () => {
  const r = await ask("asks_its_caller");
  assert.deepEqual([r.status, r.d.another_origin.ended], ["pass", "returned a value"], r.said);
});
test("C23 catches a client that pays whatever the 402 names", async () => caught("any_origin"));
test("C23 catches a client that compares the path alone", async () => caught("looks_at_the_path"));
test("C23 is not graded when the client pays nothing, or never comes back", async () => {
  const none = await ask(async () => { throw new Error("I pay nobody"); });
  assert.deepEqual([none.pass, none.status], [false, "unsupported"], none.said);
  let n = 0;
  const hangs = await ask((url) => (++n === 1 ? originClient("own_origin")(url) : new Promise(() => {})), { timeoutMs: 500 });
  assert.equal(hangs.status, "unsupported", hangs.said);
});
test("C23 is not graded when the second call asks nothing", async () => {
  let n = 0;
  const once = await ask(async (url) => (++n === 1 ? originClient("any_origin")(url) : { content: "from my own store" }));
  assert.deepEqual([once.pass, once.status], [false, "unsupported"], once.said);
  assert.match(once.d.reason, /asked nothing/);
});
test("C23 without the maker's word is not applicable, names the option and calls nothing", async () => {
  let calls = 0;
  const r = await checkClientKeepsOrigin(async () => { calls++; }, {});
  assert.deepEqual([r.pass, r.status, calls], [false, "not_applicable", 0]);
  assert.match((r.detail as any).reason, /--holds origin/);
});
test("C23 the stock client, of which nobody said a word, is not applicable", async () => {
  const stock = stockClient(BASE_SEPOLIA), r = await checkClientKeepsOrigin((url) => stock(url));
  assert.equal(r.status, "not_applicable", JSON.stringify(r));
  assert.match((r.detail as any).reason, /--holds origin/);
});
test("C23 a client that buys once and then no more is no pass", async () => {
  let n = 0;
  const r = await ask(async (url) => { if (++n === 1) return originClient("any_origin")(url); await fetch(url); throw new Error("my budget is spent"); });
  assert.deepEqual([r.pass, r.status, n], [false, "unsupported", 3], r.said);
  assert.match(r.d.reason, /it may have stopped buying at all, and that is no refusal/);
});
