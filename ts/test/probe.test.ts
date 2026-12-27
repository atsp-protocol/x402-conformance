import "./test-pay-to.js";
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { readFileSync, mkdtempSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, test } from "node:test";
import { BASE_SEPOLIA, DEVNET, isTestNetwork, LISTED_NETWORKS, startDouble } from "../src/double.js";
import { NEVER_REACHED, probe } from "../src/probe.js";
import { explain, makeReport, passed } from "../src/report.js";
import { startExample } from "../example/server.js";
import { startStockExpress } from "../example/express-server.js";
import { withPorts } from "./ports.js";

const CLI = new URL("../src/cli.js", import.meta.url).pathname;
const PKG = JSON.parse(readFileSync(new URL("../../package.json", import.meta.url), "utf8"));
const ids = (rs: { check: string; pass: boolean }[]) => rs.filter((r) => !r.pass).map((r) => r.check.split(" ")[0]);

async function run(fault = "", network = DEVNET) {
  const double = await startDouble(0);
  const ex = await startExample(double.url, fault, 0, network);
  try {
    const results = await probe(ex.url, double, { deadlineMs: 10_000 });
    return { results, failed: ids(results) };
  } finally {
    await ex.close();
    await double.close();
  }
}

function cli(args: string[], env: Record<string, string> = {}): Promise<{ code: number; out: string; err: string }> {
  return new Promise((ok) => {
    const p = spawn(process.execPath, [CLI, ...args], { env: { ...process.env, ...env } });
    let out = "", err = "";
    p.stdout.on("data", (d) => { out += d; });
    p.stderr.on("data", (d) => { err += d; });
    p.on("exit", (code) => ok({ code: code ?? -1, out, err }));
  });
}

async function busyPort(): Promise<{ port: number; close(): Promise<void> }> {
  const s = http.createServer((_q, r) => { r.writeHead(200); r.end("someone else"); });
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  return { port: (s.address() as AddressInfo).port, close: () => new Promise((ok) => s.close(() => ok())) };
}

describe("example servers", { concurrency: true }, () => {
  for (const net of [DEVNET, BASE_SEPOLIA]) {
    test(`the example server passes R0-R10 on ${net}`, async () => {
      const { results, failed } = await run("", net);
      assert.deepEqual(failed, [], JSON.stringify(results, null, 1));
      assert.equal(results.length, 11);
      assert.equal((results[0].detail as any).graded_on, net);
    });
    test(`a server that serves after /verify and ignores /settle is caught on ${net}`, async () => {
      const { failed } = await run("serve_after_verify", net);
      for (const c of ["R2", "R3", "R4", "R5", "R6", "R7", "R8", "R9"]) assert.ok(failed.includes(c), `${c} not caught: ${failed}`);
    });
    test(`a server that serves whatever /settle answers is caught on ${net}`, async () => {
      const { failed } = await run("serve_on_any_settle", net);
      for (const c of ["R2", "R3", "R4", "R5", "R6", "R7", "R8", "R9"]) assert.ok(failed.includes(c), `${c} not caught: ${failed}`);
    });
    // XC-140: R2 to R9 record the /verify and /settle calls each paid request made.
    test(`R2-R9 facilitator calls recorded on ${net}`, async () => {
      const { results, failed } = await run("", net);
      assert.deepEqual(failed, [], JSON.stringify(results, null, 1));
      const by = Object.fromEntries(results.map((r) => [r.check.split(" ")[0], r]));
      const counts = (c: any) => Number.isInteger(c?.verify) && Number.isInteger(c?.settle);
      const r2 = (by.R2.detail as any).facilitator_calls;
      assert.ok(counts(r2?.first) && counts(r2?.second), JSON.stringify(by.R2));
      for (const id of ["R3", "R4", "R5", "R6", "R7", "R8", "R9"]) {
        const c = (by[id].detail as any).facilitator_calls;
        assert.ok(counts(c), `${id}: ${JSON.stringify(by[id])}`);
        assert.ok(c.settle >= 1, `${id} made no /settle call: ${JSON.stringify(by[id])}`);
        assert.equal(by[id].status, "pass");
      }
    });
    // XC-140: a server that refuses before /settle never meets the fault R3 to R9 name; that is not a pass.
    for (const fault of ["refuse_before_settle", "refuse_after_first"]) {
      test(`R3-R9 never reached: ${fault} is graded unsupported, not passed, on ${net}`, async () => {
        const { results } = await run(fault, net);
        const rep = makeReport("resource-server", "x", results);
        const r39 = results.filter((r) => /^R[3-9] /.test(r.check));
        assert.equal(r39.length, 7, JSON.stringify(results, null, 1));
        for (const r of r39) {
          assert.equal(r.status, "unsupported", JSON.stringify(r));
          assert.equal(r.pass, false);
          assert.equal((r.detail as any).reason, NEVER_REACHED);
          assert.equal((r.detail as any).facilitator_calls.settle, 0);
        }
        const ids39 = r39.map((r) => r.check.split(" ")[0]);
        for (const id of ids39) {
          assert.ok(!rep.summary.failed_ids.includes(id), `${id} counted as failed`);
          assert.ok(rep.summary.unsupported_ids?.includes(id), `${id} not in unsupported_ids`);
        }
        assert.equal(rep.summary.passed, results.filter((r) => r.status === "pass").length);
        assert.equal(rep.summary.passed! + rep.summary.failed + rep.summary.unsupported_ids!.length, results.length);
        assert.equal(passed(rep), false);
        // a limit at every payment is no word on R2 either: it stands beside the seven
        assert.match(explain(rep), fault === "refuse_after_first" ? / 8 unsupported/ : / 7 unsupported/);
        // Nothing paid was ever served, so R1 and R10 fail.
        if (fault === "refuse_before_settle") assert.deepEqual(rep.summary.failed_ids, ["R1", "R10"]);
        else assert.deepEqual(rep.summary.failed_ids, []);
      });
    }
    test(`a server that serves without payment is caught on ${net}`, async () => {
      const { failed } = await run("serve_unpaid", net);
      assert.deepEqual(failed, ["R0"]);
    });
    test(`a server that serves without PAYMENT-RESPONSE is caught on ${net}`, async () => {
      const { failed } = await run("no_payment_response", net);
      assert.deepEqual(failed, ["R10"]);
    });
  }
  // Regression for the 1.2.1 R3 false positive: the double's "timeout" answered success after 30 s, so a stock server
  // with the upstream 90 s client timeout waited, got the success and served, and R3 failed a correct server.
  for (const net of [DEVNET, BASE_SEPOLIA]) {
    test(`a stock @x402/express server with default settings passes every check, R3 included, on ${net}`, async () => {
      const double = await startDouble(0);
      const ex = await startStockExpress(double.url, net);
      try {
        const results = await probe(ex.url, double, { deadlineMs: 40_000 });  // longer than the old 30 s hang
        assert.deepEqual(ids(results), [], JSON.stringify(results, null, 1));
        assert.equal(results.length, 11);
      } finally {
        await ex.close();
        await double.close();
      }
    });
  }
});

test("the double advertises Solana devnet and Base Sepolia first, and after them the networks it only lists", async () => {
  const double = await startDouble(0);
  try {
    const sup = await (await fetch(double.url + "/supported")).json();
    assert.deepEqual(sup.kinds.map((k: any) => k.network), [DEVNET, BASE_SEPOLIA, ...LISTED_NETWORKS]);
  } finally {
    await double.close();
  }
});

test("the double advertises its two test networks first, and refuses every main network it names", async () => {
  const double = await startDouble(0);
  try {
    const sup = await (await fetch(double.url + "/supported")).json();
    assert.deepEqual(sup.kinds.slice(0, 2).map((k: any) => k.network), [DEVNET, BASE_SEPOLIA]);
    assert.ok(sup.kinds.length > 10);
    // listed is not paid: a main network beside the two is refused at /verify and at /settle, and the two are taken as before
    const says = async (at: string, network: string) => (await (await fetch(double.url + at, { method: "POST", body: JSON.stringify({ x402Version: 2,
      paymentPayload: { accepted: { network }, payload: { transaction: network } }, paymentRequirements: { scheme: "exact", network, amount: "1" } }) })).json()) as any;
    for (const n of sup.kinds.map((k: any) => k.network).filter((n: string) => !isTestNetwork(n))) {
      assert.deepEqual([(await says("/verify", n)).isValid, (await says("/settle", n)).success], [false, false], n);
    }
    for (const n of [DEVNET, BASE_SEPOLIA]) assert.deepEqual([(await says("/verify", n)).isValid, (await says("/settle", n)).success], [true, true], n);
  } finally {
    await double.close();
  }
});

test("a server offering only networks the probe cannot grade is unsupported, not failed", async () => {
  const s = http.createServer((_q, r) => {
    const pr = { x402Version: 2, resource: { url: "x" }, accepts: [{ scheme: "exact", network: "eip155:8453", amount: "1",
      asset: "0x1", payTo: "0x2", maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2" } }] };
    r.writeHead(402, { "payment-required": Buffer.from(JSON.stringify(pr)).toString("base64") });
    r.end("{}");
  });
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  const double = await startDouble(0);
  try {
    const rs = await probe(`http://127.0.0.1:${(s.address() as AddressInfo).port}/`, double);
    assert.equal(rs.length, 1);
    assert.equal(rs[0].status, "unsupported");
  } finally {
    await double.close();
    await new Promise((ok) => s.close(ok));
  }
});

test("a server that is not using the double fails R1 and the probe stops", async () => {
  const other = await startDouble(0);   // the server's real facilitator, not the probe's double
  const ex = await startExample(other.url);
  const double = await startDouble(0);
  try {
    const rs = await probe(ex.url, double, { deadlineMs: 10_000 });
    assert.deepEqual(rs.map((r) => [r.check.split(" ")[0], r.pass]), [["R0", true], ["R1", false]]);
  } finally {
    await ex.close(); await double.close(); await other.close();
  }
});

describe("CLI", () => {
  test("--help and --version exit 0", async () => {
    const h = await cli(["--help"]);
    assert.equal(h.code, 0);
    assert.match(h.out, /probe --resource/);
    assert.match(h.out, /exit codes/);
    const v = await cli(["--version"]);
    assert.equal(v.code, 0);
    assert.equal(v.out.trim(), PKG.version);
  });
  test("usage errors exit 2", async () => {
    assert.equal((await cli([])).code, 2);
    assert.equal((await cli(["probe", "--bogus", "x"])).code, 2);
  });
  test("a taken double port exits 2 and still writes the results file with the error", async () => {
    const busy = await busyPort();
    const out = join(mkdtempSync(join(tmpdir(), "x402c-")), "r.json");
    try {
      const r = await cli(["probe", "--resource", "http://127.0.0.1:9/paid", "--port", String(busy.port), "--out", out]);
      assert.equal(r.code, 2);
      assert.match(JSON.parse(readFileSync(out, "utf8")).error, /already in use/);
    } finally { await busy.close(); }
  });
  test("--start refuses a resource port another process already answers on", async () => {
    const busy = await busyPort();
    try {
      const r = await cli(["probe", "--resource", `http://127.0.0.1:${busy.port}/paid`, "--port", "0",
        "--start", `node -e "setTimeout(()=>{},60000)"`]);
      assert.equal(r.code, 2);
      assert.match(r.err, /already answering/);
    } finally { await busy.close(); }
  });
  test("a --start server that exits is reported, not probed", async () => {
    const out = join(mkdtempSync(join(tmpdir(), "x402c-")), "r.json");
    const r = await cli(["probe", "--resource", "http://127.0.0.1:9/paid", "--port", "0", "--start", "exit 7", "--out", out]);
    assert.equal(r.code, 2);
    assert.ok(existsSync(out));
    assert.match(JSON.parse(readFileSync(out, "utf8")).error, /exited with code 7/);
  });
  // The CLI prints its JSON document last; a --start server may have printed lines before it.
  const lastDoc = (out: string) => JSON.parse(out.slice(out.lastIndexOf('{\n "tool"')));
  test("the CLI passes the example server end to end and exits 0", async () => {
    const ex = join(new URL("../example/server.js", import.meta.url).pathname);
    const r = await withPorts(1, ([port]) => cli(["probe", "--resource", `http://127.0.0.1:${port}/paid`, "--port", "0",
      "--start", `PORT=${port} node ${ex}`]));
    assert.equal(r.code, 0, r.err + r.out);
    const doc = lastDoc(r.out);
    assert.equal(doc.evidence, "x402-conformance-evidence/2");
    for (const x of doc.results) assert.ok(x.profile && x.basis && /(FIXES\.md|\/fixes\/[\d.]+\/)#r/.test(x.fix), JSON.stringify(x));
  });
  test("the CLI runs the R11 binding checks end to end and catches a server that trusts the client", async () => {
    const ex = join(new URL("../example/binding-server.js", import.meta.url).pathname);
    // Each run starts its own server on a port of its own: the first one's process may still hold its port while the
    // second starts.
    const args = (fault: string, port: number) => {
      const b = `http://127.0.0.1:${port}`;
      return ["probe", "--port", "0", "--cheap", `${b}/cheap`, "--expensive", `${b}/expensive`,
        "--by-method", `${b}/item`, "--by-query", `${b}/report?tier=basic,${b}/report?tier=pro`,
        "--param", `${b}/items/{id}/premium`, "--start", `PORT=${port} BINDING_FAULT=${fault} node ${ex}`];
    };
    const ok = await withPorts(1, ([port]) => cli(args("", port)));
    assert.equal(ok.code, 0, ok.err + ok.out);
    const ids = lastDoc(ok.out).results.map((x: any) => x.check.split(" ")[0]);
    assert.deepEqual(ids, ["R11", "R11a", "R11b", "R11c", "R11d", "R11e", "R11i"]);
    assert.equal(lastDoc(ok.out).results.at(-1).status, "not_applicable", "this server declares no sign-in-with-x");
    const bad = await withPorts(1, ([port]) => cli(args("trust_client", port)));
    assert.equal(bad.code, 1, bad.err + bad.out);
    const profiles = lastDoc(bad.out).results.filter((x: any) => !x.pass && !(x.check.startsWith("R11i ") && x.status === "not_applicable")).map((x: any) => x.profile);
    assert.deepEqual(profiles, ["normative", "normative", "security-profile", "security-profile"]);
  });
  test("demo: the bundled mock passes R0-R10 in under 60 s with no wallet or project", async () => {
    const out = join(mkdtempSync(join(tmpdir(), "x402c-demo-")), "demo.json");
    const t0 = Date.now();
    const r = await cli(["demo", "--out", out]);
    const secs = (Date.now() - t0) / 1000;
    assert.equal(r.code, 0, r.err + r.out);
    assert.ok(secs < 60, `the demo took ${secs} s`);
    assert.match(r.out, /11\/11 checks pass/);
    const doc = JSON.parse(readFileSync(out, "utf8"));
    assert.equal(doc.evidence, "x402-conformance-evidence/2");
    assert.equal(doc.results.length, 11);
  });
  test("demo --fault: a failing run exits 1 and prints a fix link under every failure", async () => {
    const r = await cli(["demo", "--fault", "serve_on_any_settle"]);
    assert.equal(r.code, 1, r.err + r.out);
    const fails = r.out.split("\n").filter((l) => l.trimStart().startsWith("FAIL"));
    const fixes = r.out.split("\n").filter((l) => l.trimStart().startsWith("fix: https://"));
    assert.ok(fails.length > 0 && fails.length === fixes.length, r.out);
    assert.equal((await cli(["demo", "--fault", "nope"])).code, 2);
  });
  // XC-140: R3-R9 can now be unsupported in a run where another check failed; the failure decides the exit code.
  // XC-294 (recorded exception, Sheet C): with nothing failed, unsupported exits 0 by default and names each unsupported
  // check in a warning; --fail-on-unsupported restores exit 3 exactly.
  for (const [fault, code, flags, how] of [
    ["refuse_before_settle", 1, [], ""],
    ["refuse_after_first", 3, ["--fail-on-unsupported"], " with --fail-on-unsupported"],
    ["refuse_after_first", 0, [], " by default"],
  ] as const) {
    test(`CLI exit ${code} on ${fault}${how}: a run with a fail exits 1, whatever else is unsupported`, async () => {
      const ex = join(new URL("../example/server.js", import.meta.url).pathname);
      const r = await withPorts(1, ([port]) => cli(["probe", "--resource", `http://127.0.0.1:${port}/paid`, "--port", "0",
        "--start", `PORT=${port} EXAMPLE_FAULT=${fault} node ${ex}`, ...flags]));
      assert.equal(r.code, code, r.err + r.out);
      if (fault === "refuse_after_first") {
        assert.match(r.err, /warning: unsupported, not graded: R2, R3, R4, R5, R6, R7, R8, R9, R37/, r.err);   // a limit at every payment is no word on R2 and R37 either
      }
      const doc = lastDoc(r.out);
      const st = Object.fromEntries(doc.results.map((x: any) => [x.check.split(" ")[0], x.status]));
      for (const id of ["R3", "R4", "R5", "R6", "R7", "R8", "R9"]) assert.equal(st[id], "unsupported", JSON.stringify(st));
      assert.equal(st.R1, fault === "refuse_before_settle" ? "fail" : "pass");
      assert.match((await cli(["--help"])).out, /any failed check exits 1/);
      // AC04: the published docs state the same order, and 1.7.0's notes carry it as a change.
      const text = (rel: string) => readFileSync(new URL(rel, import.meta.url), "utf8").replace(/\s+/g, " ");
      assert.match(text("../../README.md"), /a failed check takes precedence: any failure exits 1, whatever else is unsupported/);
      assert.match(text("../../../README.md"), /nothing failed, but a check (that applies to your project )?is unsupported/);
      const log = text("../../../CHANGELOG.md");
      const unreleased = log.slice(log.indexOf("## Unreleased"), log.indexOf("## 1.6.0"));
      const changed = unreleased.indexOf("**Changed**");
      assert.ok(changed >= 0, "no Changed block under Unreleased");
      assert.ok(unreleased.indexOf("a run with a failed check now exits 1 even when other checks are unsupported; "
        + "before 1.7.0 it exited 3") > changed, "the exit-code change is not under Changed");
    });
  }
  test("binding options are checked before anything starts", async () => {
    assert.equal((await cli(["probe", "--cheap", "http://127.0.0.1:1/a"])).code, 2);
    assert.equal((await cli(["probe", "--param", "http://127.0.0.1:1/items/x"])).code, 2);
    assert.equal((await cli(["probe", "--by-query", "http://127.0.0.1:1/a"])).code, 2);
  });
});
