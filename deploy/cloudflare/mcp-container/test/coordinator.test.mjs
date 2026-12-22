// XC-357: the coordinator alone, with a clock of the test's. Run: node --test deploy/cloudflare/mcp-container/test/coordinator.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { CLAIM_MS, HOLD_MS, Payments, SETTLE_MS } from "../src/payments.mjs";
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

// --- XC-358: one payment, one run (src/payments.mjs) ---
const A = `${"a".repeat(16)} 1`, B = `${"b".repeat(16)} 1`, RUN_A = "1".repeat(32), RUN_B = "2".repeat(32), HASH = "f".repeat(64);
/** Two containers' words to one coordinator, with the start number each has been told. */
function paid({ held = new Map() } = {}) {
  const clock = { t: 1_000_000 };
  let timers = [];
  const later = (fn, ms) => { timers = [...timers, { fn, at: clock.t + ms }]; return 1; };
  const p = new Payments({ now: () => clock.t, later, held });
  const { epoch } = p.answer({ op: "claim", by: A, hash: HASH, run: RUN_A, epoch: "" });
  return { p, clock, held, epoch, say: (op, by, more = {}) => p.answer({ op, by, hash: HASH, run: by === A ? RUN_A : RUN_B, epoch, ...more }),
    advance(ms) { clock.t += ms; const due = timers.filter((x) => x.at <= clock.t); timers = timers.filter((x) => x.at > clock.t); for (const x of due) x.fn(); } };
}

test("one payment asked for by two containers is admitted once, and the second is told the run id of the first", () => {
  const k = paid();
  assert.equal(k.say("claim", A).state, "yours");
  assert.equal(k.say("claim", A).state, "yours", "the same call asked twice, because its answer was lost, is no second one");
  assert.deepEqual([k.say("claim", B).state, k.say("claim", B).run], ["running", RUN_A]);
  assert.equal(k.say("settling", B).state, "no"); assert.equal(k.say("keep", B).state, "no"); assert.equal(k.say("ended", B, { ago_ms: 0, word: "free" }).state, "no");
  assert.equal(k.say("settling", A).state, "yes");
  assert.deepEqual([k.say("claim", B).state, k.say("claim", B).run], ["running", RUN_A], "while it is settled too");
  assert.equal(k.say("ended", A, { ago_ms: 0, word: "settled" }).code, null, "no code before it is asked for");
  const told = k.say("claim", B);
  assert.deepEqual([told.state, told.run], ["settled", RUN_A]); assert.match(told.code, /^[0-9a-f]{32}$/);
  assert.equal(k.say("claim", A).code, told.code, "one payment, one code");
});

test("a run that its container no longer renews is forgotten, and one that began to settle is unknown", () => {
  const k = paid();
  k.say("claim", A);
  for (let i = 0; i < 10; i++) { k.advance(CLAIM_MS - 1); assert.equal(k.say("keep", A).state, "kept"); }
  k.advance(CLAIM_MS);
  assert.equal(k.held.size, 0, "deleted by the timer: nobody asked");
  assert.equal(k.say("claim", B).state, "yours");
  assert.equal(k.say("settling", A).state, "no", "the container that was away too long does not settle beside the new holder");
  assert.equal(k.say("settling", B).state, "yes");
  k.advance(SETTLE_MS);
  assert.equal(k.say("claim", A).state, "again", "it died while it settled: settled again, without a run");
  assert.equal(k.say("claim", B).state, "running");
  assert.equal(k.say("ended", A, { ago_ms: 0, word: "unknown" }).state, "unknown");
  k.advance(HOLD_MS - 1); assert.equal(k.held.size, 1);
  k.advance(1); assert.equal(k.held.size, 0);
  // the ten minutes are counted from the settlement, however late its outcome is heard
  k.say("claim", A); k.say("settling", A); k.advance(400_000);
  assert.equal(k.say("ended", A, { ago_ms: 400_000, word: "settled" }).state, "settled");
  k.advance(HOLD_MS - 400_000 - 1); assert.equal(k.held.size, 1);
  k.advance(1); assert.equal(k.held.size, 0);
  assert.equal(k.say("ended", A, { ago_ms: HOLD_MS, word: "settled" }).state, "none", "and after them nothing is held anew");
  assert.equal(k.held.size, 0);
  // a settlement is a fact, whoever tells it and however late
  k.say("claim", A); k.say("settling", A); k.advance(SETTLE_MS); k.say("claim", B);
  assert.equal(k.say("ended", A, { ago_ms: 0, word: "settled" }).state, "settled");
  assert.equal(k.say("ended", B, { ago_ms: 0, word: "unknown" }).state, "settled", "and nothing makes it unknown again");
});

test("after a restart the first word of the holder comes before a copy, and a copy admitted first keeps the holder from settling", () => {
  const old = paid(), k = paid();
  assert.equal(k.p.answer({ op: "keep", by: A, hash: HASH, run: RUN_A, epoch: old.epoch }).state, "rehash", "an old start number changes nothing");
  assert.equal(k.held.size, 0);
  assert.notEqual(k.p.answer({ op: "keep", by: A, epoch: "" }).key, old.p.answer({ op: "keep", by: A, epoch: "" }).key);
  assert.equal(k.say("keep", A).state, "kept");
  assert.deepEqual([k.say("claim", B).state, k.say("claim", B).run], ["running", RUN_A]);
  // one that had its yes before the restart comes before a copy that has had none, and is unknown when it dies
  const n = paid();
  assert.equal(n.say("claim", B).state, "yours");
  assert.equal(n.say("keep", A, { settling: true }).state, "kept");
  assert.equal(n.say("settling", B).state, "no"); assert.deepEqual([n.say("claim", B).state, n.say("claim", B).run], ["running", RUN_A]);
  n.advance(CLAIM_MS);
  assert.equal(n.say("claim", B).state, "again");
  const o = paid();
  o.say("claim", B); o.say("settling", B);
  assert.equal(o.say("keep", A, { settling: true }).state, "no", "but not before a copy that settles already");
  const l = paid();
  assert.equal(l.say("claim", B).state, "yours");
  assert.equal(l.say("settling", A).state, "no");
});

test("a code is taken by one request at a time, comes back when its run was not handed over, and is used up once", () => {
  const k = paid();
  k.say("claim", A); k.say("settling", A); k.say("ended", A, { ago_ms: 0, word: "settled" });
  const { code } = k.say("claim", B);
  assert.equal(k.say("take", A, { code: "0".repeat(32) }).state, "none");
  assert.equal(k.say("take", A, { code }).state, "yours"); assert.equal(k.say("take", A, { code }).state, "yours");
  assert.equal(k.say("take", B, { code }).state, "running"); assert.equal(k.say("give", B, { code, word: "spent" }).state, "none");
  k.say("give", A, { code, word: "back" });
  assert.equal(k.say("take", B, { code }).state, "yours");
  k.advance(CLAIM_MS);
  assert.equal(k.say("take", A, { code }).state, "yours", "its container is gone: the code is not lost");
  k.say("give", A, { code, word: "spent" });
  assert.equal(k.say("take", B, { code }).state, "none"); assert.equal(k.say("claim", B).state, "spent");
});

test("a payment message with the secret and another form is refused", async () => {
  const { c, lines } = fresh();
  const ask = async (body) => { const r = await c.handle(new Request("http://c" + PATH, { method: "POST", headers: { [SECRET_HEADER]: SECRET }, body: JSON.stringify(body) }), SECRET); return [r.status, (await r.json()).state]; };
  assert.deepEqual(await ask({ op: "claim", by: A, epoch: "" }), [200, "rehash"]);
  for (const bad of [{ op: "claim", epoch: "" }, { op: "claim", by: "x", epoch: "" }, { op: "take", by: A, code: "x" }, { op: "give", by: A, code: "0".repeat(32), word: "x" }, { op: "constructor", by: A }]) {
    assert.equal((await ask(bad))[0], 400, JSON.stringify(bad));
  }
  assert.ok(lines.every((l) => l === "coordinator: a request with the secret and an unknown form"));
});
