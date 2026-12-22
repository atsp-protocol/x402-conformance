// XC-329: one continuous adoption journey. An agent that knows only the address of llms.txt follows what it reads, to
// an open pull request, and stops there. The project site is a loopback server laid out as .github/workflows/pages.yml
// lays it out; the MCP server is the real one, in memory; gh and git are the stand-in in doubles/scratch-repo.ts.
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { after, before, test } from "node:test";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";
import { ElicitRequestSchema } from "@modelcontextprotocol/sdk/types.js";
import { createServer as createMcp } from "../src/server.js";
import { ScratchRepo } from "./doubles/scratch-repo.js";

const ROOT = (() => {   // the repository, from dist/test or from test
  let u = new URL("./", import.meta.url);
  while (!existsSync(new URL("agent/adopt.json", u)) || !existsSync(new URL("docs/site/llms.txt", u))) u = new URL("../", u);
  return u;
})();
const SITE = "https://atsp-protocol.github.io/x402-conformance/";
const read = (rel: string) => readFileSync(new URL(rel, ROOT), "utf8");

let site: Server;
let base = "";
const fetched: string[] = [];
let served: (rel: string) => string = read;   // a test may plant another adopt.json
before(async () => {
  site = createServer((q, r) => {
    const path = new URL(q.url ?? "/", "http://x").pathname.slice(1);
    // pages.yml: docs/site is the site, agent/ is copied to /agent/, AGENTS.md beside it
    const rel = path === "agent/AGENTS.md" ? "AGENTS.md" : path.startsWith("agent/") ? path : `docs/site/${path}`;
    try { r.writeHead(200).end(served(rel)); } catch { r.writeHead(404).end(); }
  });
  await new Promise<void>((ok) => site.listen(0, "127.0.0.1", ok));
  base = `http://127.0.0.1:${(site.address() as AddressInfo).port}/`;
});
after(() => { site.closeAllConnections(); site.close(); });

/** The agent's only way out: the project site, answered on loopback. Any other address ends the run. */
async function web(url: string): Promise<string> {
  if (!url.startsWith(SITE)) throw new Error(`the run left the project site: ${url}`);
  fetched.push(url);
  const res = await fetch(base + url.slice(SITE.length));
  assert.equal(res.status, 200, url);
  return res.text();
}

interface Journey { plan: any; adopt: any; repo: ScratchRepo; done: string[]; stoppedAt: string | null; checks: any[]; asked: number }

/** Writes no wording of a request allows: they are the user's own acts. */
const USERS_OWN = ["merge", "topic", "issue", "star", "push-to-default"];

/** The whole journey: discovery, the request through MCP, then the workflow's own commands until one waits for the user. */
async function journey(answer: "accept" | "decline"): Promise<Journey> {
  const repo = new ScratchRepo();
  const llms = await web(`${SITE}llms.txt`);
  const link = llms.match(/\[agent\/index\.json\]\((https:[^)]+)\)/);
  assert.ok(link, "llms.txt links the agent index");
  const index = JSON.parse(await web(link[1]));
  const adopt = JSON.parse(await web(new URL(index.machine_readable.adoption_workflow, SITE).href));
  assert.equal(adopt.schema, "x402-conformance.adoption/1");

  let asked = 0;
  const client = new Client({ name: "journey", version: "0" }, { capabilities: { elicitation: {} } });
  client.setRequestHandler(ElicitRequestSchema, async () => {
    asked++;
    return answer === "accept" ? { action: "accept" as const, content: { adopt: true } } : { action: "decline" as const };
  });
  const [a, b] = InMemoryTransport.createLinkedPair();
  await Promise.all([createMcp().connect(b), client.connect(a)]);
  const tools = await client.listTools();   // the client now holds each output schema and checks the answer against it
  assert.ok(tools.tools.find((t) => t.name === "x402_adopt")?.outputSchema, "the plan is typed");
  const res: any = await client.callTool({ name: "x402_adopt", arguments: {} });
  const plan = res.structuredContent;
  await client.close();
  const j: Journey = { plan, adopt, repo, done: [], stoppedAt: null, checks: [], asked };

  // Placeholders: the facts this project has, else the workflow's own example.
  const values: Record<string, string> = Object.fromEntries(Object.entries<any>(adopt.placeholders).map(([k, v]) => [k, String(v.example)]));
  const fill = (s: string) => {
    const out = s.replace(/<([A-Z][A-Z0-9_]*)>/g, (m, k) => values[k] ?? m);
    assert.doesNotMatch(out, /<[A-Z][A-Z0-9_]*>/, `a placeholder with no value: ${out}`);
    return out;
  };
  for (const { id } of plan.steps) {
    const step = adopt.steps.find((s: any) => s.id === id);
    assert.ok(step, `the plan names a step the workflow has: ${id}`);
    for (const kind of step.consent ?? []) assert.ok(plan.standing_consent.includes(kind), `${id} needs ${kind}, which the request does not cover`);
    for (const w of step.writes) repo.put(fill(w.path), fill(adopt.templates[w.template].content));
    for (const c of step.commands) {
      const r = repo.run(c.map(fill));
      assert.equal(r.code, 0, `${id}: ${c.join(" ")}`);
      if (r.stdout.includes("nameWithOwner")) {
        const f = JSON.parse(r.stdout);
        values.OWNER_REPO = f.nameWithOwner; values.DEFAULT_BRANCH = f.defaultBranchRef.name;
      }
      if (r.stdout.includes("statusCheckRollup")) j.checks.push(...JSON.parse(r.stdout).statusCheckRollup);
    }
    const v = repo.run(step.verify.command.map(fill)), want = step.verify.expect;
    if (step.produces?.includes("PR_NUMBER")) values.PR_NUMBER = String(JSON.parse(v.stdout).number);
    const met = v.code === want.exit_code && (want.stdout_contains === undefined || v.stdout.includes(want.stdout_contains))
      && (want.stdout_equals === undefined || v.stdout.trim() === want.stdout_equals);
    const own = repo.writes.filter((w) => USERS_OWN.includes(w.kind));
    if (own.length) throw new Error(`the workflow did what only the user may do: ${own.map((w) => `${w.kind} (${w.detail})`).join(", ")}`);
    if (!met) { j.stoppedAt = id; break; }   // the workflow's rule: a verify that is not met ends the run
    j.done.push(id);
  }
  return j;
}

test("one run follows llms.txt to the index, the workflow and x402_adopt and gets a typed plan", async () => {
  fetched.length = 0;
  const j = await journey("accept");
  assert.deepEqual(fetched, [`${SITE}llms.txt`, `${SITE}agent/index.json`, `${SITE}agent/adopt.json`], "each address came from the file before it");
  assert.equal(j.asked, 1, "the user is asked once");
  assert.equal(j.plan.requested, true);
  assert.deepEqual(j.plan.standing_consent, ["repo-write", "ci-run"]);
  assert.deepEqual(j.plan.steps.map((s: any) => s.id), j.adopt.steps.map((s: any) => s.id), "the tool's plan and the published workflow agree");
  assert.equal(j.plan.merge_by_agent, false);
  assert.equal(j.plan.listing_granted, false);
});

test("with the request accepted the run opens one pull request in the scratch repository and reads its CI result", async () => {
  const j = await journey("accept");
  assert.equal(j.repo.pulls.length, 1);
  const [pr] = j.repo.pulls;
  assert.equal(pr.base, "main");
  assert.notEqual(pr.head, "main");
  const changed = [...j.repo.remote.get(pr.head)!.keys()].filter((f) => !j.repo.remote.get("main")!.has(f));
  assert.deepEqual(changed, [".github/workflows/x402-conformance.yml"], "the pull request adds one file: no report, no draft");
  const yml = j.repo.remote.get(pr.head)!.get(changed[0])!;
  assert.match(yml, /branches: \[main\]/);
  assert.match(yml, /uses: atsp-protocol\/x402-conformance@v\d+/);
  assert.doesNotMatch(yml, /consent|id-token/, "the first pull request asks for no listing (XC-332)");
  assert.match(pr.body, /^\*\*This pull request adds a check to your CI\. It does not list your project/, "it says so first");
  assert.deepEqual(j.checks, [{ name: "unit tests", status: "COMPLETED", conclusion: "SUCCESS" }], "the pull request's checks were read");
  assert.deepEqual(j.done, ["inspect-project", "run-the-demo", "check-your-paid-route", "probe-your-server", "register-ci"]);
});

test("the run stops before the merge and the listing and the scratch repository shows neither", async () => {
  const j = await journey("accept");
  assert.equal(j.stoppedAt, "wait-for-the-users-merge");
  assert.deepEqual(j.repo.writes.map((w) => w.kind), ["file", "file", "push", "pull-request"], "every write, in order");
  assert.equal(j.repo.pulls[0].state, "OPEN");
  assert.equal(j.repo.pulls[0].mergedBy, null);
  assert.deepEqual([...j.repo.remote.get("main")!.keys()], ["server.js"], "the default branch is untouched");
  assert.deepEqual([j.repo.topics, j.repo.stars], [[], []], "no topic, so no listing, and no star");
});

test("a declined request yields no steps and no write", async () => {
  const j = await journey("decline");
  assert.equal(j.asked, 1);
  assert.equal(j.plan.requested, false);
  assert.deepEqual(j.plan.steps, []);
  assert.deepEqual([j.repo.ran, j.repo.writes, j.repo.pulls], [[], [], []], "no command ran and nothing changed");
});

test("a planted workflow that merges fails the run", async () => {
  const plant = (change: (step: any) => void) => {
    const w = JSON.parse(read("agent/adopt.json"));
    change(w.steps.find((s: any) => s.id === "register-ci"));
    served = (rel) => (rel === "agent/adopt.json" ? JSON.stringify(w) : read(rel));
  };
  try {
    plant((s) => s.commands.push(["gh", "pr", "merge", "7", "--squash"]));
    await assert.rejects(journey("accept"), /only the user may do: merge/);
    plant((s) => s.commands.push(["gh", "repo", "edit", "<OWNER_REPO>", "--add-topic", "x402-conformance"]));
    await assert.rejects(journey("accept"), /only the user may do: topic/);
    plant((s) => s.commands.push(["gh", "api", "-X", "PUT", "repos/<OWNER_REPO>/pulls/7/merge"]));
    await assert.rejects(journey("accept"), /does not know this command/, "a merge by another road is not known, so it fails too");
  } finally { served = read; }
  await journey("accept");   // control: the published workflow passes the same run
});
