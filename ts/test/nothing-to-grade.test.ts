// XC-433: P5 says which offers it had a rule for. The cases and what is wanted of each are the Python side's own file.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { check402 } from "../src/resource.js";

const CASES: { name: string; accepts: unknown[]; pass: boolean; graded: number[] }[] =
  JSON.parse(readFileSync(new URL("../../../tests/fixtures/p5-offers.json", import.meta.url), "utf8"));

test("P5 names the offers it had a rule for, as the Python side does", () => {
  assert.ok(CASES.length >= 10);
  for (const c of CASES) {
    const pr = { x402Version: 2, resource: { url: "http://127.0.0.1/paid" }, accepts: c.accepts };
    const got = check402({ status: 402, body: "{}", url: "http://127.0.0.1/paid",
      headers: { "payment-required": Buffer.from(JSON.stringify(pr)).toString("base64") } }).find((r) => r.check.startsWith("P5 "));
    if (!c.accepts.length && !got) continue;   // an answer without offers may end before P5
    assert.equal(got?.pass, c.pass, c.name);
    assert.deepEqual((got?.detail as { graded: number[] }).graded, c.graded, c.name);
  }
});
