// XC-470: reports of a paid MCP tool, a payment service and a route asked with POST. That both languages write the same is held by tests/test_ci_file_kinds.py.
import { test } from "node:test";
import assert from "node:assert/strict";
import { ciFile, NoFile } from "../src/ci-file.js";

const rep = (kind: string, target: string, check: string, options: object = {}) => ({ schema: "x402-conformance.report/1", kind, target,
  results: [{ check: `${check} x`, pass: true }], provenance: { run: { options } } });
const MCP = "http://127.0.0.1:4021/mcp";
const RUNS: [object, string][] = [
  [rep("mcp-tool", MCP, "X2", { tool: "forecast", paid: true }), `mcp --paid --url ${MCP} --tool forecast --start '<START_COMMAND>'`],
  [rep("facilitator", "http://127.0.0.1:4022", "F1"), "x402conf facilitator --start '<FACILITATOR_COMMAND>' --url http://127.0.0.1:4022"],
  [rep("resource-402", "https://a.example/r", "P1", { method: "POST", body: true }), "resource --url https://a.example/r --method POST --body <BODY_FILE>"],
];

test("a report of an MCP run, a facilitator run and a POST route each gets a file that runs the same command", () => {
  for (const [doc, command] of RUNS) {
    const { text, left } = ciFile(doc);
    assert.ok(text.includes(command), text);
    assert.match(text, /^permissions:\n  contents: read$/m);
    assert.doesNotMatch(text, /secrets\.|<COMMAND_LINE>|_FLAGS>/);
    for (const n of left) assert.ok(text.includes(`#   ${n}: `), `${n} is explained`);
  }
});

test("a report of a probe on POST gets the Action's file with the method and the body", () => {
  const doc = rep("resource-server", "http://127.0.0.1:4020/report", "R0", { method: "POST", body: true });
  const { text, left } = ciFile(doc);
  assert.match(text, /\n {10}resource-url: http:\/\/127\.0\.0\.1:4020\/report\n {10}resource-method: POST\n {10}resource-body: <BODY_FILE>\n {10}start: <START_COMMAND>\n/);
  assert.ok(left.includes("BODY_FILE"));
  assert.throws(() => ciFile(doc, { gitlab: true }), (e: unknown) => e instanceof NoFile && e.message.includes(" --method POST --body <BODY_FILE> "));
});

test("where there is no file the command itself is printed", () => {
  for (const [doc, command] of RUNS) {
    assert.throws(() => ciFile(doc, { gitlab: true }), (e: unknown) => e instanceof NoFile && e.message.includes("Put the command itself into a job of your own: ") && e.message.includes(command));
  }
});
