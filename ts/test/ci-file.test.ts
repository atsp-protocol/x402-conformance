// XC-375: the Node CLI writes the same CI file from the same report as the Python CLI.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { ciFile, NoFile } from "../src/ci-file.js";
import { funnelFooter } from "../src/corpus.js";
import { CI_LINE, LINKS, makeReport } from "../src/report.js";

const CLI = fileURLToPath(new URL("../src/cli.js", import.meta.url)), ROOT = fileURLToPath(new URL("../../../", import.meta.url));
const rep = (kind: string, target: unknown, more: object = {}) => ({ schema: "x402-conformance.report/1", kind, target, results: [], ...more });

test("ci-file writes the same workflow as the Python CLI from the same report", () => {
  const dir = mkdtempSync(path.join(tmpdir(), "ci-file-")), file = path.join(dir, "report.json");
  const run = (cmd: string, args: string[]) => spawnSync(cmd, [...args, "ci-file", "--from", file], { encoding: "utf8", env: { ...process.env, PYTHONPATH: path.join(ROOT, "src") } });
  const url = "https://api.example.com/v1/report";
  const docs: unknown[] = [rep("resource-server", "http://127.0.0.1:4020/paid"), rep("resource-server", "http://localhost/paid?x=1"), rep("resource-402", url),
    rep("resource-402", `${url}?key=1`), rep("resource-402", `${url}\n`), rep("resource-402", "https://a.example/$&$1"), rep("resource-402", "https://a.example/é"),
    rep("resource-402", "https://LOCALHOST/x"), rep("resource-402", 7), rep("facilitator-supported", "https://f.example:8443"), rep("self-test", "x"),
    { mode: "resource-GET-only", results: [{ target: url }, { target: `${url}/2` }, { target: url }] }, { mode: "live-GET-only", results: [{ target: "https://f.example" }, 3] },
    { results: { reference: [] } }, rep("resource-402", url, { evidence: { options: { method: "post" } } }), rep("resource-402", "https://a.example/v2/abcdefghij0123456789xy/q"), rep("resource-402", "https://a.example/3f2b8c1e-0d4a-4c5b-9e6f-0123456789ab"),
    rep("resource-402", "https://a.example/0x209693Bc6afc0C5328bA36FaF03C514EF312287C/q"), rep("resource-402", "https://a.example/quarterly-report-2026-12-23-final"),
    ...(["C1", "D1", "G1", "X1", "R1", "F1", "S5", "P3", "R24", "U1"].flatMap((c) => ["self-test", "resource-402", "resource-server", "facilitator-supported"]
      .map((k) => rep(k, k === "resource-server" ? "http://127.0.0.1:4020/paid" : url, { results: [{ check: `${c} x`, pass: true }] })))),
    rep("self-test", "x", { subject: "client" }), rep("resource-402", url, { evidence: "x", provenance: { run: { options: { method: "POST" } } } }),
    ...[{ method: "post", body: true, facilitator_env: ["PAY_URL"], one_route: true }, { method: "TRACE" }, { method: "POST", executed: "x" }, { method: "GET" }, { method: 7 }, { facilitator_env: ["PAY_URL", "B2"] }, { facilitator_env: "PAY_URL" }, { facilitator_env: ["A; curl x"] }, { facilitator_env: ["A\n"] },
      { facilitator_env: [] }, { facilitator_is: true, let_out: true }, { facilitator_is: "https://x.example" }, { network: "eip155:84532", offers: ["eip155:31337"] }, { network: "auto" }, { network: "eip155:8453" },
      { cheap: "http://127.0.0.1:4020/a", expensive: "http://127.0.0.1:4020/b" }, { cheap: "http://127.0.0.1:4020/a" }, { cheap: "http://127.0.0.1/$&" }, { one_route: true, pays_for_a_time: true, private_goods: true }, { sign_in_opens_the_path: true }, { one_route: false },
      { one_route: "true" }, { executed: "x", by_query: "y", status_route: ["201=z"], executed_too: 1 }, { cheap: null }]
      .map((options) => rep("resource-server", "http://127.0.0.1:4020/paid", { provenance: { run: { options } } })),
    rep("constructor", url), { mode: "constructor", results: [] },
    { mode: "resource-advertised", results: [] },
    rep("resource-402", url, { mode: "resource-advertised", results: [{ check: "P17 x", pass: true }] }), [], {}, null, "x"];
  try {
    // every case through the code of both, Python started once for all of them; the commands themselves on a few below
    const cases = docs.flatMap((doc) => [false, true].map((gitlab) => ({ doc, gitlab })));
    writeFileSync(file, JSON.stringify(cases));
    const py = spawnSync("python3", ["-c", `import json, sys
from x402conf.ci_file import NoFile, ci_file
def one(c):
    try: return list(ci_file(c["doc"], gitlab=c["gitlab"]))
    except NoFile as e: return str(e)
print(json.dumps([one(c) for c in json.load(open(sys.argv[1], encoding="utf-8"))]))`, file], { encoding: "utf8", env: { ...process.env, PYTHONPATH: path.join(ROOT, "src") } });
    assert.equal(py.error, undefined, "python3 is needed for this test: a missing tool fails, never skips");
    assert.equal(py.status, 0, py.stderr);
    const theirs = JSON.parse(py.stdout);
    let files = 0;
    cases.forEach(({ doc, gitlab }, i) => {
      let mine: unknown;
      try { const m = ciFile(doc, { gitlab }); mine = [m.text, m.left]; files++; } catch (e) { assert.ok(e instanceof NoFile, String(e)); mine = e.message; }
      assert.deepEqual(mine, theirs[i], `${JSON.stringify(doc)} ${gitlab}`);
    });
    for (const doc of [docs[0], docs[2], docs[10], rep("self-test", url), docs.at(-1)]) for (const gitlab of [[], ["--gitlab"]]) {
      writeFileSync(file, JSON.stringify(doc));
      const node = spawnSync(process.execPath, [CLI, "ci-file", "--from", file, ...gitlab], { encoding: "utf8" });
      const same = spawnSync("python3", ["-m", "x402conf", "ci-file", "--from", file, ...gitlab], { encoding: "utf8", env: { ...process.env, PYTHONPATH: path.join(ROOT, "src") } });
      assert.deepEqual([node.status, node.stdout, node.stderr.replace("x402conf-svm ci-file", "x402conf ci-file")], [same.status, same.stdout, same.stderr], JSON.stringify(doc));
    }
    assert.ok(files > 20, `${files} files`);
    writeFileSync(file, JSON.stringify(rep("resource-402", url)));
    const args = (...a: string[]) => spawnSync(process.execPath, [CLI, "ci-file", ...a], { encoding: "utf8" });
    for (const a of [[], ["--from"], ["--from", "--gitlab"], ["--from", file, "x"], ["--from", file, "--from", file], ["--from", file, "--share"]]) {
      assert.deepEqual([args(...a).status, args(...a).stdout], [2, ""], a.join(" "));
    }
    assert.equal(args("--gitlab", "--from", file).stdout, args("--from", file, "--gitlab").stdout);
    writeFileSync(file, "{");
    assert.deepEqual([run(process.execPath, [CLI]).status, run("python3", ["-m", "x402conf"]).status], [2, 2]);
  } finally { rmSync(dir, { recursive: true, force: true }); }
  for (const pass of [true, false]) {
    const r = makeReport("resource-402", url, [{ check: "P1 x", pass, detail: {} }] as any, "cli-ts");
    assert.equal(funnelFooter(r).split("\n").at(-1), CI_LINE);
    assert.equal(r.links.ci_file, LINKS.ci_file);
  }
});
