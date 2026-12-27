// XC-445: a case that somebody shares holds what the suite wrote, and of everything else its kind and its length.
// tests/test_shared_case.py holds the Python port to the same rule and to the same file.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { NotACase, anonymise, shareUrl, type Stack } from "../src/corpus.js";
import { makeReport, type Report } from "../src/report.js";

const root = new URL("../../../", import.meta.url);
const read = (rel: string): string => readFileSync(new URL(rel, root), "utf8");
const WORD = "zebrafish-7Q";
const B64 = Buffer.from(JSON.stringify({ payer: "0x" + "ab".repeat(20), note: WORD })).toString("base64");
const HIDDEN = [WORD, "sk_live", "/srv/", B64, B64.slice(0, 24), "ab".repeat(20)];
const SHAPES = ["4111 1111 1111 1111", "+41 79 555 01 23", "48213", "1234.56", "c1:f2:a0:b2:c3:f4", "10.0.0.5", "1984-03-12", "SECRET KEY"];

const planted = (word: string): Record<string, unknown> => ({ http: 500, body: `<h1>Error at /srv/${word}/app.py token=sk_live_${word}</h1>`,
  header: B64, payment_response: B64, [word]: 1, ["X-" + word]: { value: word }, error: `raised ValueError: ${word}`, reason: word,
  why: `isValid false, ${word}`, note: `the server said "${word} is broken" and answered 402`, outcome: `asked to pay again \`${word}\``,
  problems: [`the server answered ${word} to an unpaid request`, { index: 0, scheme: word, extra: { [word]: word } }],
  location: `https://${word}.example.com/x`, url: `http://127.0.0.1/${word}?key=${word}`, payTo: word });

const KINDS = { "resource-server": "R14", "resource-402": "P4", client: "C2" } as const;
function report(detail: unknown, over: Record<string, unknown> = {}, id = "R14"): Report {
  return { schema: "x402-conformance.report/1", tool: "x402-conformance-svm", version: "2.1.0", via: "cli-ts", kind: "resource-server",
    run_at: "2026-12-23T00:00:00Z", target: `https://${WORD}.example.com/a?b=${WORD}`, links: {},
    results: [{ check: `${id} ${WORD}`, pass: false, status: "fail", severity: "error", detail }],
    summary: { checks: 1, failed: 1, failed_ids: [id], unsupported: false }, ...over } as unknown as Report;
}
const link = (r: Report, stack?: Stack): string => new URL(shareUrl(anonymise(r, stack))!).searchParams.toString();
const plain = (s: string): string => decodeURIComponent(s.replaceAll("+", " "));

test("no word a server planted is in the case or its link", () => {
  for (const [kind, id] of Object.entries(KINDS)) for (const s of [WORD, ...SHAPES]) {
    const r = report(planted(s), { kind }, id);
    const detail = JSON.stringify(anonymise(r).results[0].detail);
    assert.ok(!detail.includes(s), `${kind}: ${s}`);
    for (const h of [...HIDDEN, s]) assert.ok(!plain(link(r)).includes(h), `${kind}, link: ${h}`);
    for (const h of HIDDEN) assert.ok(!JSON.stringify(anonymise(r)).includes(h), `${kind}: ${h}`);
  }
});

test("base64 is not a way round", () => {
  for (const where of ["header", "error", "reason", "body", "payment_response", B64]) {
    const c = JSON.stringify(anonymise(report({ [where]: B64, problems: [`it sent ${B64}`, B64] })));
    assert.ok(!c.includes(B64.slice(0, 16)) && !c.includes(B64.slice(-16)), where);
  }
});

test("the tool x402_share_case makes the same case", () => {
  // The tool lives in a package of its own, which its own tests run (ts/mcp/test/mcp.test.ts, with this same file). Here: it hands
  // the report to anonymise() and nothing of it to anybody else.
  const run = /name: "x402_share_case"[\s\S]*?async run\(\{ report, ([^}]*)\}\) \{([\s\S]*?)\n  \},\n\};/.exec(read("ts/mcp/src/tools.ts"));
  assert.ok(run, "the tool is where it was");
  assert.deepEqual(run[2].match(/\breport\b(?!")/g)?.length, 1 + 1, "once handed over, once in the sentence that nothing failed");
  assert.match(run[2], /const c = anonymise\(report as unknown as Report, \{ framework, sdk, sdk_version, network \}\);/);
  const input = JSON.parse(read("corpus/fixtures/shared-input.json"));
  assert.equal(JSON.stringify(anonymise(input.report, input.stack), null, 1) + "\n", read("corpus/fixtures/shared-expected.json"));
});

test("no planted word of the stack is in the case, the link or its title", () => {
  for (const p of ["https://shop.example.com/x", "/srv/app/main.py", "0x" + "ab".repeat(20), "my shop runs hono on aws", "10.0.0.5", "shop.example.com"]) {
    const stack: Stack = { framework: p, sdk: p, sdk_version: p, network: p, language: p };
    const c = anonymise(report({}), stack);
    assert.deepEqual(new Set(Object.values(c.stack)), new Set([`<text, ${p.length} characters>`]));
    assert.ok(!plain(link(report({}), stack)).includes(p), p);
  }
  const kept: Stack = { framework: "next.js 15.1.0", sdk: "@x402/hono", sdk_version: "2.35.0-rc.1", network: "eip155:84532", language: "Go" };
  assert.deepEqual(anonymise(report({}), kept).stack, kept);
});

test("a handed-over report with an unknown member is refused without its value", () => {
  const with_ = (member: string): Report => { const r = report({}); (r.results[0] as any)[member] = WORD; return r; };
  const bad: Record<string, Report> = { version: report({}, { version: WORD }), "entry point": report({}, { via: WORD }),
    kind: report({}, { kind: WORD }), status: with_("status"), severity: with_("severity"), "id of one of its checks": with_("check"),
    id: report({}, { summary: { failed_ids: [WORD] } }) };
  for (const [name, r] of Object.entries(bad)) {
    assert.throws(() => anonymise(r), (e: Error) => e instanceof NotACase && e.message.includes(name) && !e.message.includes(WORD), name);
  }
});

test("a report of an older release still makes a case", () => {
  assert.deepEqual(anonymise(report({ served: 8 }, { version: "2.0.0" }, "R28")).failed_ids, ["R28"]);
  // and a retired check as a report shows it today, by the report's own maker: severity info, counted nowhere
  const now = makeReport("resource-server", "http://127.0.0.1:1/x", [{ check: "R28 x", pass: false, detail: {} }, { check: "R14 x", pass: false, detail: {} }]);
  assert.deepEqual(anonymise(now).results.map((r) => r.severity), ["info", "error"]);
  const released = [...read("CHANGELOG.md").matchAll(/^## (\d+\.\d+\.\d+)/gm)].map((m) => m[1]);
  assert.ok(released.length > 10);
  for (const version of released) assert.equal(anonymise(report({}, { version })).tool_version, version);
});
