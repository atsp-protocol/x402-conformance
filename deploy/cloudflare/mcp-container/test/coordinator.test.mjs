// XC-357: the coordinator alone, with a clock of the test's. Run: node --test deploy/cloudflare/mcp-container/test/coordinator.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { Coordinator, LEASE_MS, PATH, POLL_MS, RENEW_MS, SECRET_HEADER, TARGET_CAP, WAIT_LEASE_MS } from "../src/coordinator.mjs";

const SECRET = "the-secret-of-this-deploy";
function fresh() {
  const clock = { t: 1_000_000 }, lines = [];
  return { clock, lines, c: new Coordinator({ now: () => clock.t, log: (l) => lines.push(l) }) };
}
const ask = (c, container, id, target = "shop.example", cap = 4) => c.ask({ container, cap, id, target }).state;

test("forty runs from ten containers against one target: two run at once and the rest wait in arrival order", () => {
  const { c, clock } = fresh();
  const all = Array.from({ length: 40 }, (_x, i) => ({ container: `c${i % 10}`, id: `r${i}` }));
  const started = [];
  let waiting = all.filter((r) => { const s = ask(c, r.container, r.id); if (s === "run") started.push(r.id); return s !== "run"; });
  assert.deepEqual(started, ["r0", "r1"]);
  assert.deepEqual([c.counts().running, c.counts().waiting], [2, 38]);
  for (let done = 0; done < 38; done++) {
    const ended = started[done];
    c.end({ container: `c${Number(ended.slice(1)) % 10}`, id: ended });
    clock.t += POLL_MS;
    // they ask again in the reverse order: who asks first now gains nothing
    const now = [...waiting].reverse().filter((r) => ask(c, r.container, r.id) === "run").map((r) => r.id);
    assert.equal(now.length, 1); assert.ok(c.counts().running <= TARGET_CAP);
    started.push(now[0]);
    waiting = waiting.filter((r) => r.id !== now[0]);
    for (const id of started.slice(done + 1)) c.renew({ container: `c${Number(id.slice(1)) % 10}`, cap: 4, runs: [{ id, target: "shop.example" }] });
  }
  assert.deepEqual(started, all.map((r) => r.id), "in arrival order over all containers");
});

test("a run against another target goes past the runs that wait for the first", () => {
  const { c } = fresh();
  for (let i = 0; i < 5; i++) ask(c, "a", `x${i}`);
  assert.equal(c.counts().waiting, 3);
  assert.equal(ask(c, "b", "y", "other.example"), "run");
  assert.equal(c.counts().waiting, 3, "the others keep their places");
});

test("the service never runs more than its cap, whichever containers ask", () => {
  const { c } = fresh();
  let n = 0;
  for (let round = 0; round < 20; round++) for (const [container, cap] of [["a", 4], ["b", 2], ["c", 1]]) ask(c, container, `r${n}`, `t${n++}.example`, cap);
  assert.deepEqual([c.counts().running, c.counts().cap, c.counts().free], [7, 7, 0]);
  // a container's own cap holds too: a place that comes free at b goes to a run of b
  c.end({ container: "b", id: "r1" });
  assert.equal(c.counts().running, 7);
  assert.equal(ask(c, "b", "r7", "t7.example", 2), "run");
  assert.equal(ask(c, "a", "r12", "t12.example"), "wait");
  // room elsewhere is no room here: a small container is given one run, however much the others have free
  const { c: d } = fresh();
  ask(d, "large", "1", "l.example", 4);
  assert.deepEqual(["1", "2", "3"].map((id) => ask(d, "small", id, `s${id}.example`, 1)), ["run", "wait", "wait"]);
  assert.equal(d.counts().free, 3);
});

test("a container that stops renewing gives its slots back when its lease ends", () => {
  const { c, clock } = fresh();
  assert.equal(ask(c, "dead", "1"), "run"); assert.equal(ask(c, "alive", "1"), "run");
  assert.equal(ask(c, "next", "1"), "wait");
  for (let t = 0; t < LEASE_MS; t += RENEW_MS / 10) {
    clock.t += RENEW_MS / 10;
    if (t % RENEW_MS === 0) c.renew({ container: "alive", cap: 4, runs: [{ id: "1", target: "shop.example" }] });
    assert.equal(ask(c, "next", "1"), t + RENEW_MS / 10 >= LEASE_MS ? "run" : "wait", `${t}`);
  }
  assert.equal(c.counts().running, 2);
  // a waiting run that no longer asks holds nobody up
  ask(c, "gone", "1"); ask(c, "stays", "1");
  assert.equal(c.counts().waiting, 2);
  clock.t += WAIT_LEASE_MS - 1; ask(c, "stays", "1"); clock.t += 1;
  assert.equal(c.counts().waiting, 1);
  assert.ok(LEASE_MS >= 3 * RENEW_MS && WAIT_LEASE_MS >= 3 * POLL_MS, "one lost word frees nothing");
});

test("every container is told the same counts", () => {
  const { c } = fresh();
  const { state: _s, ask_again_ms: _a, renew_ms: _r, ...first } = (ask(c, "a", "1"), ask(c, "b", "1"), ask(c, "c", "1"), c.ask({ container: "a", cap: 4, id: "1", target: "shop.example" }));
  const { state: _s2, ask_again_ms: _a2, renew_ms: _r2, ...second } = c.ask({ container: "c", cap: 4, id: "1", target: "shop.example" });
  const { state: _s3, renew_ms: _r3, ...third } = c.renew({ container: "b", cap: 4, runs: [{ id: "1", target: "shop.example" }] });
  assert.deepEqual(first, { running: 2, waiting: 1, containers: 3, cap: 12, free: 10 });
  assert.deepEqual(second, first); assert.deepEqual(third, first);
});

test("after a restart the coordinator learns the runs in progress from the next renewals", () => {
  const { c } = fresh();
  c.renew({ container: "a", cap: 4, runs: [{ id: "7", target: "shop.example" }, { id: "8", target: "shop.example" }] });
  assert.equal(c.counts().running, 2);
  assert.equal(ask(c, "b", "1"), "wait");
  c.end({ container: "a", id: "7" });
  assert.equal(ask(c, "b", "1"), "run");
  // a renewal or a question that was sent before the end and is heard after it brings no run back
  c.end({ container: "b", id: "1" });
  c.renew({ container: "b", cap: 4, runs: [{ id: "1", target: "shop.example" }] });
  assert.equal(ask(c, "b", "1"), "wait");
  assert.deepEqual([c.counts().running, c.counts().waiting], [1, 0]);
});

const send = (body, headers = { [SECRET_HEADER]: SECRET }, method = "POST") => new Request(`https://mcp.example${PATH}`, { method, headers,
  ...(method === "POST" ? { body: typeof body === "string" ? body : JSON.stringify(body) } : {}) });

test("a request to the coordinator without the secret of the deploy is answered 404", async () => {
  const { c, lines } = fresh();
  const good = { op: "ask", container: "a", cap: 4, id: "1", target: "shop.example" };
  for (const headers of [{}, { [SECRET_HEADER]: "" }, { [SECRET_HEADER]: "wrong" }, { [SECRET_HEADER]: `${SECRET}x` }]) {
    const r = await c.handle(send(good, headers), SECRET);
    assert.equal(r.status, 404); assert.equal(await r.text(), "not found");
  }
  for (const unset of [undefined, "", null]) assert.equal((await c.handle(send(good, { [SECRET_HEADER]: "undefined" }), unset)).status, 404);
  assert.equal((await c.handle(send(null, undefined, "GET"), SECRET)).status, 404);
  assert.equal(c.counts().running, 0);
  const r = await c.handle(send(good), SECRET);
  assert.equal(r.status, 200); assert.equal((await r.json()).state, "run");
  // the secret alone does not make every form good
  for (const bad of ["{", {}, { ...good, op: "counts" }, { ...good, op: "constructor" }, { ...good, cap: 0 }, { ...good, target: "x".repeat(254) },
    { ...good, op: "renew", runs: "all" }, { ...good, op: "renew", runs: Array(101).fill({ id: "1", target: "t" }) }]) {
    assert.equal((await c.handle(send(bad), SECRET)).status, 400, JSON.stringify(bad));
  }
  assert.ok(lines.length && lines.every((l) => l.startsWith("coordinator: ")));
});

test("no log line of the coordinator holds a target host, and nothing is written to its storage", async () => {
  const { c, lines } = fresh();
  const said = [];
  for (const m of [{ op: "ask", id: "1", target: "secret-shop.example" }, { op: "renew", runs: [{ id: "1", target: "secret-shop.example" }] },
    { op: "ask", id: "2", target: 5, note: "secret-shop.example" }, { op: "end", id: "1" }]) {
    said.push(await (await c.handle(send({ container: "a", cap: 4, ...m }), SECRET)).text());
  }
  for (const l of [...lines, ...said]) assert.ok(!/secret-shop|the-secret/.test(l), l);
  const code = (f) => readFileSync(new URL(f, import.meta.url), "utf8").replace(/\/\/[^\n]*|\/\*[\s\S]*?\*\//g, "");
  assert.doesNotMatch(code("../src/coordinator.mjs"), /storage|\bput\(|\bsql\b/);
  const object = /export class RunCoordinator[\s\S]*?\n}/.exec(code("../src/index.js"))[0];
  assert.doesNotMatch(object, /storage|ctx/);
  // and the number of runs against one target is the queue's
  assert.match(readFileSync(new URL("../../../../ts/mcp/src/queue.ts", import.meta.url), "utf8"), new RegExp(`TARGET_CAP = ${TARGET_CAP};`));
});
