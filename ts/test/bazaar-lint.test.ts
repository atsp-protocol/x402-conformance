// XC-347: P13 names two mistakes in a bazaar declaration that a seller's own schema can allow: bodyFields, where the
// pinned extension names body and bodyType, and a NUL escape in a schema pattern. It fails as a warning.
// tests/test_bazaar_lint.py holds the Python check to the same declarations.
import assert from "node:assert/strict";
import { test } from "node:test";
import { bazaarLint, LINT_NODES } from "../src/bazaar-lint.js";
import { check402 } from "../src/resource.js";

const ENTRY = { scheme: "exact", network: "eip155:84532", amount: "10000", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
  payTo: "0x000000000000000000000000000000000000dEaD", maxTimeoutSeconds: 300, extra: { name: "USDC", version: "2" } };
// the POST example of the pinned extension (specs/extensions/bazaar.md), with one pattern in its schema
const BAZAAR = {
  info: { input: { type: "http", method: "POST", bodyType: "json", body: { query: "example" } },
    output: { type: "json", example: { results: [] } } },
  schema: { $schema: "https://json-schema.org/draft/2020-12/schema", type: "object", properties: {
    input: { type: "object", properties: {
      type: { type: "string", const: "http" }, method: { type: "string", enum: ["POST", "PUT", "PATCH"] },
      bodyType: { type: "string", enum: ["json", "form-data", "text"] },
      body: { type: "object", properties: { query: { type: "string", pattern: "^[a-z]+$" } } } },
    required: ["type", "method", "bodyType", "body"] },
    output: { type: "object" } }, required: ["input"] },
};
const PLAIN = { x402Version: 2, resource: { url: "http://127.0.0.1/paid" }, accepts: [ENTRY] };
const NUL_AT = ["schema", "properties", "input", "properties", "body", "properties", "query", "pattern"];
const offer = (bazaar: unknown) => ({ ...PLAIN, extensions: { bazaar } });
/** What check402 says of a 402 that carries this PaymentRequired: the route a user's run takes. */
const results = (pr: unknown) => check402({ status: 402, body: "{}", url: "http://127.0.0.1/paid",
  headers: { "payment-required": Buffer.from(JSON.stringify(pr)).toString("base64") } });
const ids = (pr: unknown) => results(pr).map((c) => c.check.split(" ")[0]);
function withValue(path: string[], value: unknown): any {
  const doc = structuredClone(BAZAAR) as any;
  let at = doc;
  for (const k of path.slice(0, -1)) at = at[k];
  at[path[path.length - 1]] = value;
  return doc;
}
const lint = (bazaar: unknown) => bazaarLint(offer(bazaar))[0] as any;

test("P13 bodyFields is a warning", () => {
  const own = withValue(["schema", "properties", "input", "properties", "bodyFields"], { type: "object" });
  own.info.input.bodyFields = { query: { type: "string" } };
  const p13 = results(offer(own)).find((c) => c.check.startsWith("P13 ")) as any;
  assert.deepEqual([p13.pass, p13.severity], [false, "warning"]);
  assert.deepEqual(p13.detail.problems.map((p: string) => p.split(":")[0]),
    ["info.input.bodyFields", "schema.properties.input.properties.bodyFields"]);
  assert.ok(p13.detail.problems[0].includes("body and bodyType"));
  assert.deepEqual(lint(withValue(["info", "input", "bodyFields"], { query: "x" })).detail.problems.map((p: string) => p.split(":")[0]),
    ["info.input.bodyFields"], "in the example alone it is named too");
  assert.deepEqual(results(offer(own)).filter((c) => !c.pass).map((c) => c.check.split(" ")[0]), ["P13"], "no other verdict changes");
});

test("P13 a NUL escape in a pattern is a warning", () => {
  const where = NUL_AT.join(".");
  for (const pattern of ["^[^\u0000]+$", "^[^\\x00]+$", "^[^\\u0000]+$", "^[^\\u{0}]+$", "^[^\\0]+$"]) {
    const p13 = lint(withValue(NUL_AT, pattern));
    assert.deepEqual([p13.pass, p13.severity], [false, "warning"], JSON.stringify(pattern));
    assert.deepEqual(p13.detail.problems, [`${where}: the pattern holds a NUL escape, which some validators refuse`]);
  }
  const keyed = withValue([...NUL_AT.slice(0, 5), "patternProperties"], { "^x\\x00": { type: "string" } });
  assert.ok(lint(keyed).detail.problems[0].includes("patternProperties: a pattern holds a NUL escape"));
  // what is no NUL escape: an escaped backslash before x00, \01, a pattern in the example (not a schema), a description
  for (const doc of [withValue(NUL_AT, "^a\\\\x00$"), withValue(NUL_AT, "^\\01$"), withValue(["info", "input", "body", "pattern"], "\\x00"),
    withValue(["schema", "description"], "no \\x00 here")]) {
    assert.equal(lint(doc).pass, true, JSON.stringify(doc).slice(0, 120));
  }
});

test("P13 control", () => {
  const p13 = lint(BAZAAR);
  assert.deepEqual([p13.pass, p13.severity, p13.detail], [true, "warning", { problems: [] }]);
  assert.ok(ids(offer(BAZAAR)).includes("P13"));
  // no declaration, or one that is not an object: nothing to lint
  assert.equal(ids(PLAIN).includes("P13"), false);
  assert.deepEqual(bazaarLint(PLAIN), []);
  assert.deepEqual(bazaarLint(offer("not an object")), []);
  // a stranger's declaration is walked with a budget, never by recursion
  let deep: any = { type: "string" };
  for (let i = 0; i < 5_000; i++) deep = { items: deep };
  assert.equal(lint({ info: {}, schema: deep }).pass, true);
  const wide = { info: {}, schema: { properties: Object.fromEntries(Array.from({ length: LINT_NODES + 5 }, (_, i) => [`p${i}`, { type: "string" }])) } };
  assert.equal(lint(wide).detail.stopped_after, LINT_NODES);
});
