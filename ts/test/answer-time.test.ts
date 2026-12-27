// XC-426: the time of an answer is the seller's own; the pause of this suite's paced fetch is not in it.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createPacedFetch } from "../src/pace.js";
import { check402, fetch402, P12 } from "../src/resource.js";

test("the time of an answer holds no pause of the paced fetch", async (t) => {
  t.mock.timers.enable({ apis: ["Date"], now: 1_000_000 });   // Date.now() alone: a pause and a slow seller move it
  const takes = [200, 300, 10_500, 400];
  const seller = (async () => { t.mock.timers.tick(takes.shift()!); return new Response("{}", { status: 402 }); }) as unknown as typeof fetch;
  const sleep = async (ms: number) => { t.mock.timers.tick(ms); };
  const paced = createPacedFetch({ minIntervalMs: 11_000, fetch: seller, sleep, log: () => {} });
  const got = [];
  for (const n of [1, 2, 3]) got.push(await fetch402(`https://seller.example/${n}`, { fetch: paced }));
  assert.deepEqual(got.map((a) => a.ms), [200, 300, 10_500]);
  assert.deepEqual(got.map((a) => check402(a).find((c) => c.check === P12)?.pass), [true, true, false]);
  assert.deepEqual(paced.requests.map((r) => r.waited_ms), [0, 11_000, 11_000], "the whole pause, counted from the answer before it");
  // a fetch that is not paced is measured as before
  assert.equal((await fetch402("https://seller.example/4", { fetch: seller })).ms, 400);
});
