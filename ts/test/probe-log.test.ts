// --log with probe: each request the probe sends, and the answer to it, in a file, one JSON line each, as resource, live and mcp write
// it. Until 2.1.0 the option was refused there, and that is where the paid requests are.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { freePort } from "./ports.js";
import "./test-pay-to.js";

const CLI = new URL("../src/cli.js", import.meta.url).pathname, EXAMPLE = new URL("../example/server.js", import.meta.url).pathname;
const run = (...args: string[]) => new Promise<{ code: number; out: string; err: string }>((ok) =>
  execFile(process.execPath, [CLI, ...args], { timeout: 100_000, maxBuffer: 32 << 20 }, (e, out, err) => ok({ code: e ? Number((e as any).code) : 0, out, err })));

test("probe --log writes every request with its answer, the paid ones too, and the report names the file and its hash", async () => {
  const dir = mkdtempSync(path.join(tmpdir(), "x402c-log-")), file = path.join(dir, "requests.jsonl"), port = await freePort();
  try {
    const r = await run("probe", "--resource", `http://127.0.0.1:${port}/paid`, "--start", `exec env PORT=${port} node ${EXAMPLE}`, "--port", "0",
      "--timeout", "5", "--log", file);
    assert.equal(r.code, 0, r.err.slice(-600));
    const text = readFileSync(file, "utf8"), [head, ...lines] = text.trim().split("\n").map((l) => JSON.parse(l));
    assert.equal(typeof head.schema, "string");
    const paid = lines.filter((l) => l.request_headers.some(([k]: string[]) => k === "payment-signature"));
    assert.ok(paid.length >= 10, `${paid.length} paid requests`);
    assert.ok(paid.some((l) => l.status === 200 && l.headers.some(([k]: string[]) => k === "payment-response")), "a served one with its receipt");
    assert.ok(lines.some((l) => l.status === 402 && !paid.includes(l)), "and the unpaid one");
    assert.deepEqual(lines.map((l) => l.n), lines.map((_, i) => i + 1));
    // the server --start started prints a line of its own: it goes to stderr, and stdout is the report alone (`probe ... | jq`)
    assert.match(r.err, /\{"listening":/);
    const ev = JSON.parse(r.out).provenance.run;
    assert.deepEqual([ev.log_file, ev.log_sha256], ["requests.jsonl", createHash("sha256").update(text).digest("hex")]);
  } finally { rmSync(dir, { recursive: true, force: true }); }
});
