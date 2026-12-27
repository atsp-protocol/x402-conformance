// XC-357: the server asks the one coordinator around every run, and falls back to its own queue when it cannot. The real
// coordinator of the front Worker over loopback, two servers' worth of admissions, no chain and no key.
import assert from "node:assert/strict";
import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { after, test } from "node:test";
import { Admission, admissionFromEnv } from "../src/admission.js";
import { handler } from "../src/http.js";
import { setAdmission, setRunQueue } from "../src/paid.js";
import { BusyError, RunQueue, TARGET_CAP } from "../src/queue.js";

const at = (p: string) => new URL(`../../../../deploy/cloudflare/mcp-container/src/${p}`, import.meta.url).href;
const { Coordinator, LEASE_MS } = await import(at("coordinator.mjs"));
const SECRET = "a-secret-for-the-test";
const sleep = (ms: number) => new Promise((ok) => setTimeout(ok, ms));
const servers: Server[] = [];
async function listen(f: Parameters<typeof createServer>[1]): Promise<string> {
  const s = createServer(f as any);
  servers.push(s);
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  return `http://127.0.0.1:${(s.address() as AddressInfo).port}`;
}
after(() => { setAdmission(null); for (const s of servers) { s.closeAllConnections(); s.close(); } });

/** The coordinator behind HTTP, as the front serves it; `fault` makes it answer otherwise. */
async function coordinator() {
  const clock = { t: 0 }, fresh = () => new Coordinator({ now: () => Date.now() + clock.t, log: () => {} });
  let c = fresh();
  const said: any[] = [], state: { fault: "" | "hang" | "500" | "junk" } = { fault: "" };
  const url = await listen(async (q, r) => {
    const parts: Buffer[] = [];
    try { for await (const x of q) parts.push(x as Buffer); } catch { return; }
    said.push(JSON.parse(Buffer.concat(parts).toString()));
    if (state.fault === "hang") return;
    if (state.fault === "500") { r.writeHead(500).end(); return; }
    if (state.fault === "junk") { r.writeHead(200, { "content-type": "application/json" }).end("{}"); return; }
    const a: Response = await c.handle(new Request("https://x.invalid/_coordinator", { method: "POST", headers: q.headers as any, body: Buffer.concat(parts) }), SECRET);
    const body: any = a.status === 200 ? { ...(await a.json() as any) } : {};
    if (body.ask_again_ms) body.ask_again_ms = 10;   // the test's clock
    if (body.renew_ms) body.renew_ms = 20;
    r.writeHead(a.status, { "content-type": "application/json" }).end(JSON.stringify(body));
  });
  return { get c() { return c; }, clock, restart: () => { c = fresh(); }, url, said, state, ops: () => said.map((m) => m.op) };
}
const HOST = "shop.example";

test("a full run asks the coordinator before it starts and tells it when it has ended", async () => {
  const k = await coordinator();
  const one = new Admission({ url: k.url, secret: SECRET }), two = new Admission({ url: k.url, secret: SECRET });
  const q1 = new RunQueue(4, 5_000), q2 = new RunQueue(4, 5_000);
  // asked, run, renewed while it runs, ended
  await one.run(q1, async () => { assert.deepEqual(k.ops(), ["ask"], "asked first"); assert.equal(k.c.counts().running, 1); await sleep(300); }, HOST);
  await sleep(30);
  assert.equal(k.ops()[0], "ask"); assert.equal(k.ops().at(-1), "end"); assert.equal(k.c.counts().running, 0);
  // over two containers no more than the target's cap, in arrival order
  let now = 0, peak = 0;
  const order: number[] = [];
  const runs: Promise<void>[] = [];
  for (let i = 0; i < 8; i++) {
    const [a, q] = i % 2 ? [two, q2] : [one, q1];
    runs.push(a.run(q, async () => { order.push(i); peak = Math.max(peak, ++now); await sleep(40); now--; }, HOST));
    while (k.said.filter((m) => m.op === "ask" && m.target === HOST).length < i + 2) await sleep(2);
  }
  await Promise.all(runs);
  assert.equal(peak, TARGET_CAP, "each container alone would have run two");
  // places are given in arrival order (coordinator.test.mjs holds that exactly); a run hears of its place when it next asks,
  // so two that were given theirs at the same time may start in either order, and nobody overtakes more than that
  assert.equal(order.length, 8);
  order.forEach((run, place) => assert.ok(Math.abs(run - place) < TARGET_CAP, `${order}`));
  // a run that fails, one that is stopped while it runs and one that is stopped while it waits all give their places back
  await assert.rejects(one.run(q1, async () => { throw new Error("the target is gone"); }, HOST), /the target is gone/);
  const stop = new AbortController(), hold = [one.run(q1, () => sleep(200), HOST), two.run(q2, () => sleep(200), HOST)];
  await sleep(40);
  const waits = one.run(q1, async () => assert.fail("it never starts"), HOST, stop.signal);
  await sleep(40);
  assert.equal(k.c.counts().waiting, 1);
  stop.abort(new Error("the caller left"));
  await assert.rejects(waits, /the caller left/);
  await sleep(40);
  assert.equal(k.c.counts().waiting, 0);
  const stop2 = new AbortController(), running = one.run(q1, () => sleep(5_000), "other.example", stop2.signal);
  await sleep(40);
  stop2.abort(new Error("the time is up"));
  await assert.rejects(running, /the time is up/);
  await Promise.all(hold);
  await sleep(40);
  assert.deepEqual([k.c.counts().running, k.c.counts().waiting], [0, 0]);
  // the longest wait is the queue's, whoever it is waited for
  const short = new RunQueue(4, 120), held = [one.run(q1, () => sleep(400), HOST), two.run(q2, () => sleep(400), HOST)];
  await sleep(30);
  const t = Date.now();
  await assert.rejects(new Admission({ url: k.url, secret: SECRET }).run(short, async () => {}, HOST), (e: Error) => e instanceof BusyError && !e.message.includes(HOST));
  assert.ok(Date.now() - t < 350, `${Date.now() - t}`);
  await Promise.all(held);
  await sleep(40);
  // through the server itself
  const target = await listen((_q, r) => { r.writeHead(404).end(); }), base = await listen(handler);
  setRunQueue(new RunQueue(4, 5_000)); setAdmission(one);
  const before = k.said.length;
  assert.equal((await fetch(`${base}/check?url=${encodeURIComponent(`${target}/paid`)}`)).status, 200);
  await sleep(30);
  assert.deepEqual(k.ops().slice(before), ["ask", "end"]);
  setAdmission(null);
  // nothing is asked unless the front has set both
  assert.equal(admissionFromEnv({}), null);
  assert.equal(admissionFromEnv({ X402_COORDINATOR_URL: "https://mcp.example/_coordinator" }), null);
  assert.ok(admissionFromEnv({ X402_COORDINATOR_URL: "https://mcp.example/_coordinator", X402_COORDINATOR_SECRET: "s" }));
  assert.throws(() => admissionFromEnv({ X402_COORDINATOR_SECRET: "s" }), /MCP_BASE/, "a secret that cannot be used stops the start");
  assert.throws(() => admissionFromEnv({ X402_COORDINATOR_URL: "http://mcp.example/", X402_COORDINATOR_SECRET: "s" }), /https/);
});

test("with the coordinator out of reach the container's own queue decides, and a log line says so", async () => {
  const k = await coordinator();
  for (const fault of ["gone", "secret", "hang", "500", "junk"] as const) {
    const lines: string[] = [];
    k.state.fault = fault === "gone" || fault === "secret" ? "" : fault;
    const a = new Admission({ url: fault === "gone" ? "http://127.0.0.1:9/" : k.url, secret: fault === "secret" ? "wrong" : SECRET, callMs: 80, restMs: 400, log: (l) => lines.push(l) });
    const q = new RunQueue(4, 5_000), asked = k.said.length, t = Date.now();
    let now = 0, peak = 0;
    await a.run(q, async () => {}, HOST);
    assert.ok(Date.now() - t < 1_000, fault);
    await Promise.all(Array.from({ length: 6 }, (_x, i) => a.run(q, async () => { peak = Math.max(peak, ++now); await sleep(15); now--; }, i < 5 ? HOST : "other.example")));
    assert.equal(peak, TARGET_CAP + 1, `${fault}: the own queue's caps, no more and no less`);
    assert.equal(lines.length, 1, `${fault}: ${lines}`);
    assert.match(lines[0], /^coordinator: out of reach, this container's own queue decides/);
    assert.doesNotMatch(lines[0], /shop\.example|wrong|a-secret|127\.0\.0\.1/);
    assert.ok(k.said.length - asked <= 1, `${fault}: it is left alone for a while`);
  }
  // when it is back it is asked again
  k.state.fault = "500";
  const lines: string[] = [], a = new Admission({ url: k.url, secret: SECRET, restMs: 60, log: (l) => lines.push(l) }), q = new RunQueue(4, 5_000);
  await a.run(q, async () => {}, HOST);
  k.state.fault = "";
  await sleep(80);
  await a.run(q, async () => { assert.equal(k.c.counts().running, 1); }, HOST);
  assert.equal(lines.length, 1);
  // lost while a run waits: the own queue takes it on
  const held = [a.run(q, () => sleep(150), HOST), new Admission({ url: k.url, secret: SECRET }).run(new RunQueue(4, 5_000), () => sleep(150), HOST)];
  await sleep(40);
  let ran = false;
  const waits = a.run(q, async () => { ran = true; }, HOST);
  await sleep(30);
  assert.equal(ran, false);
  k.state.fault = "500";
  await waits;
  assert.equal(ran, true); assert.equal(lines.length, 2);
  await Promise.all(held);
});

test("a run that has its place and waits in the own queue keeps the place, however long, and gives it back in every way out", async () => {
  const k = await coordinator(), one = new Admission({ url: k.url, secret: SECRET, log: () => {} }), q = new RunQueue(2, 5_000);
  let open = () => {}, now = 0, peak = 0;
  const shut = new Promise<void>((ok) => { open = ok; }), run = async () => { peak = Math.max(peak, ++now); await sleep(40); now--; };
  // the own queue is full with runs the coordinator never heard of, as after a time in which it was away
  const own = [q.run(() => shut), q.run(() => shut)], held = [one.run(q, run, HOST), one.run(q, run, HOST)];
  while (k.c.counts().running < 2) await sleep(5);
  // others, over more than two leases, and over a restart of the coordinator
  const others = [0, 1].map(() => new Admission({ url: k.url, secret: SECRET, log: () => {} }).run(new RunQueue(4, 5_000), run, HOST));
  const leases = async () => { for (let i = 0; i < 8; i++) { k.clock.t += LEASE_MS / 3; await sleep(60); assert.equal(k.c.counts().running, 2, `after ${i + 1} thirds of a lease`); assert.equal(now, 0, "nobody else has started"); } };
  await leases();
  k.restart();
  await sleep(80);
  await leases();
  open();
  await Promise.all([...own, ...held, ...others]);
  assert.equal(peak, TARGET_CAP, "never more than the cap against one target");
  await sleep(40);
  assert.deepEqual([k.c.counts().running, k.c.counts().waiting], [0, 0]);
  // the ways out while it waits inside: its caller leaves, and its longest wait is over
  let free = () => {};
  const full = new Promise<void>((ok) => { free = ok; }), s = new RunQueue(2, 1_500), mine = [s.run(() => full), s.run(() => full)], stop = new AbortController();
  const never = async () => assert.fail("it never starts");
  const leaves = assert.rejects(one.run(s, never, HOST, stop.signal), /the caller left/);
  const busy = assert.rejects(one.run(s, never, "other.example"), (e: Error) => e instanceof BusyError);
  while (k.c.counts().running < 2) await sleep(5);
  stop.abort(new Error("the caller left"));
  await leaves; await busy;
  await sleep(60);
  assert.equal(k.c.counts().running, 0, "both places are free again");
  const said = k.said.length;
  await sleep(100);
  assert.equal(k.said.length, said, "and nobody renews them any more");
  free(); await Promise.all(mine);
});
