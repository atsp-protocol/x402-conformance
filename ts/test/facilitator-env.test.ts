// A shop that reads its payment service's address from a variable of its own is tested without a change to it: --facilitator-env names the
// variable. Without the option the run says why nothing was graded, and both ways out.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { freePort, withPorts } from "./ports.js";

const HERE = path.dirname(fileURLToPath(import.meta.url)), CLI = path.join(HERE, "../src/cli.js");
// the variables this test is about must not come from the machine it runs on
const { FACILITATOR_URL: _a, SECOND_NAME: _b, ...CLEAN } = process.env;
const run = (args: string[], env: Record<string, string>) => new Promise<{ code: number; out: string; err: string }>((ok) => execFile(process.execPath, [CLI, ...args],
  { env: { ...CLEAN, ...env }, timeout: 100_000, maxBuffer: 32 << 20 }, (e, out, err) => ok({ code: e ? Number((e as { code?: unknown }).code ?? -1) : 0, out, err })));

async function probe(flags: string[], env: Record<string, string> = {}) {
  let doc: any;
  const r = await withPorts(1, async ([port]) => {
    const out = path.join(mkdtempSync(path.join(tmpdir(), "facilitator-env-")), "run.json");
    const said = await run(["probe", "--resource", `http://127.0.0.1:${port}/paid`, "--start", `node ${path.join(HERE, "own-variable-shop.js")}`,
      "--port", "0", "--timeout", "3", "--out", out, ...flags], { ...env, PORT: String(port) });
    doc = existsSync(out) ? JSON.parse(readFileSync(out, "utf8")) : null;
    return said;
  });
  return { ...r, by: Object.fromEntries((doc?.results ?? []).map((x: any) => [x.check.split(" ")[0], x])) as Record<string, any> };
}

test("a shop that reads its own variable is graded when the option names it", { timeout: 200_000 }, async () => {
  const without = await probe([]);
  assert.deepEqual([without.code, without.by.R0.status], [2, "unsupported"], "a shop that could not start answers 500: no word on its price, and no green run. " + without.err);
  assert.equal(without.by.R0.detail.facilitator_calls, 0);
  for (const said of [without.by.R0.detail.why, without.err]) {
    assert.match(said, /never asked the suite's facilitator/);
    assert.match(said, /--facilitator-env NAME/);
    assert.match(said, /X402_FACILITATOR_URL/);
  }
  assert.equal(without.by.R1, undefined);

  const named = await probe(["--facilitator-env", "SECOND_NAME", "--facilitator-env", "FACILITATOR_URL"], { SAME_ADDRESS: "1" });
  assert.equal(named.code, 0, named.err.slice(0, 1500));
  for (const id of ["R0", "R1", "R2", "R3", "R9", "R10", "R37"]) assert.equal(named.by[id]?.status, "pass", `${id}: ${JSON.stringify(named.by[id])}`);
});

/** A shop that asks nobody when it starts, and its payment service only when it is paid: its 402 is right, wherever that service is. It serves on a yes alone. */
const QUIET = `import http from "node:http";
const offer = { scheme: "exact", network: "eip155:84532", amount: "10000", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", payTo: "0x789Df09f16803E86c01b6DF944eDB852504a1510", maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2" } };
const at = process.env.MY_SERVICE ?? "http://127.0.0.1:9";
http.createServer(async (q, r) => {
  const sent = q.headers["payment-signature"], no = (error) => { r.writeHead(402, { "content-type": "application/json", "payment-required": Buffer.from(JSON.stringify({ x402Version: 2, error, resource: { url: "http://" + q.headers.host + q.url, description: "", mimeType: "application/json" }, accepts: [offer] })).toString("base64") }); r.end("{}"); };
  if (!sent) return no("payment required");
  try {
    const paymentPayload = JSON.parse(Buffer.from(sent, "base64")), ask = async (p) => (await fetch(at + p, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ x402Version: 2, paymentPayload, paymentRequirements: offer }) })).json();
    const v = await ask("/verify"); if (v.isValid !== true) return no("not valid");
    const s = await ask("/settle"); if (s.success !== true) return no("not settled");
    r.writeHead(200, { "content-type": "application/json", "payment-response": Buffer.from(JSON.stringify(s)).toString("base64") }); r.end('{"content":"paid content"}');
  } catch { if (process.env.SERVES_ANYHOW) { r.writeHead(200); r.end('{"content":"paid content"}'); } else no("the payment service gave no answer"); }
}).listen(Number(process.env.PORT), "127.0.0.1");
`;
test("a shop that asks nobody at its start and pays elsewhere is told both options before every red line", { timeout: 200_000 }, async () => {
  const dir = mkdtempSync(path.join(tmpdir(), "facilitator-quiet-")), shop = path.join(dir, "shop.mjs");
  writeFileSync(shop, QUIET);
  const start = ["--start", `node ${shop}`];   // the later --start is the one that counts
  for (const env of [{}, { SERVES_ANYHOW: "1" }] as Record<string, string>[]) {
    const r = await probe([...start, "--full"], env), said = r.by.R1.detail.error;
    assert.deepEqual([r.code, r.by.R0.status, r.by.R1.status], [1, "pass", "fail"], r.err.slice(0, 800));
    // whoever reads the report alone has the line to write, for the name that the reference examples use too
    assert.match(said, /--facilitator-env NAME, the variable your server reads \(where it reads FACILITATOR_URL: --facilitator-env FACILITATOR_URL\)/);
    for (const text of [said, r.err]) { assert.match(text, /--facilitator-env NAME/); assert.match(text, /--facilitator-is/); }
    const first = r.err.indexOf("READ THIS FIRST"), red = r.err.search(/ONE CAUSE|WARNING |FAILED|failed: /);
    assert.ok(first >= 0 && (red < 0 || first < red), r.err.slice(0, 1500));
    assert.doesNotMatch(r.by.R1.fix ?? "", /must use/, "nothing in the shop has to change");
  }
  const named = await probe([...start, "--facilitator-env", "MY_SERVICE"]);
  assert.equal(named.by.R1.status, "pass", named.err.slice(0, 1200));
  assert.doesNotMatch(named.err, /READ THIS FIRST/);
});

test("a name that is no variable name or that a loader reads is refused before the shop starts", { timeout: 100_000 }, async () => {
  const mark = path.join(mkdtempSync(path.join(tmpdir(), "facilitator-env-")), "started"), port = await freePort();
  const given = (flags: string[]) => run(["probe", "--resource", `http://127.0.0.1:${port}/paid`, "--port", "0", ...flags], {});
  const refused = async (name: string, why: RegExp) => {
    const r = await given(["--start", `touch "${mark}"`, "--facilitator-env", "GOOD_NAME", "--facilitator-env", name]);
    assert.equal(r.code, 2, `${name}: ${r.err}`);
    assert.match(r.err, why, name);
    assert.equal(r.out, "", name);
    assert.ok(!existsSync(mark), `${name}: the command was started`);
  };
  for (const name of ["", "1ST", "A-B", "A B", "A=B", "A\nB", "ÄB", "$(id)"]) await refused(name, /is no variable name/);
  for (const name of ["PATH", "NODE_OPTIONS", "LD_PRELOAD", "DYLD_INSERT_LIBRARIES", "PYTHONPATH", "PYTHONSTARTUP"]) await refused(name, /a loader reads that variable/);
  // it names a variable of the command this run starts, so without one it says nothing
  const alone = await given(["--facilitator-env", "GOOD_NAME"]);
  assert.equal(alone.code, 2);
  assert.match(alone.err, /--facilitator-env goes with --start/);
});
