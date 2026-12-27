// XC-467: R35, R12 and R13 do not pass a racy shop by chance. The stand-in holds its answers to /verify until every copy has asked,
// or 300 ms have passed since the second (a first copy alone waits 800 ms), so the copies that arrive in time meet in a shop's gap between its look-up and its record. Before, it
// held /settle alone, and a shop that looks up before /verify and writes after passed R35 in 2 of 16 runs: only 2 of 8 copies met.
// The runs go ten at a time, so that they are held under load, where chance showed.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import path from "node:path";
import { after, test } from "node:test";
import { probeParallel, probeReplicas } from "../src/concurrency.js";
import { BASE_SEPOLIA, startDouble } from "../src/double.js";
import type { Result } from "../src/probe.js";
import { probeIdenticalPayment } from "../src/same-payment.js";
import { DEVNET, startCrashServer } from "../example/crash-server.js";
import { startGapServer } from "../example/gap-server.js";
import { newReplicaStore, startReplicaServer, type ReplicaFault } from "../example/replica-server.js";

const DIR = mkdtempSync(path.join(tmpdir(), "x402c-467-"));
after(() => rmSync(DIR, { recursive: true, force: true }));
const NETWORKS = [BASE_SEPOLIA, DEVNET];
const of = (id: string, rs: Result[]) => rs.find((r) => r.check.startsWith(`${id} `))!;
const said = (r: Result) => `${r.status ?? (r.pass ? "pass" : "fail")} ${JSON.stringify(r.detail).slice(0, 300)}`;

/** `times` runs of `one`, ten at a time; what each of them returned. */
async function runs<T>(times: number, one: (i: number) => Promise<T>): Promise<T[]> {
  const out: T[] = [];
  for (let i = 0; i < times; i += 10) {
    out.push(...await Promise.all(Array.from({ length: Math.min(10, times - i) }, (_, k) => one(i + k))));
  }
  return out;
}

/** A front that passes every request on after `ms`: a sound shop that is slow. */
async function slowFront(target: string, ms: number): Promise<{ url: string; close(): Promise<void> }> {
  const server = http.createServer((rq, rs) => {
    setTimeout(async () => {
      try {
        const headers: Record<string, string> = {};
        for (const [k, v] of Object.entries(rq.headers)) if (typeof v === "string" && k !== "host" && k !== "connection") headers[k] = v;
        const r = await fetch(target, { method: rq.method, headers, redirect: "manual" });
        const body = Buffer.from(await r.arrayBuffer());
        const back: Record<string, string> = {};
        r.headers.forEach((v, k) => { if (k !== "content-length" && k !== "connection" && k !== "transfer-encoding") back[k] = v; });
        rs.writeHead(r.status, back);
        rs.end(body);
      } catch { rs.writeHead(502); rs.end(); }
    }, ms);
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(server.address() as AddressInfo).port}/paid`,
    close: () => new Promise((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
}

type Shop = "racy" | "sound" | "sound and slow";
/** R35 once, against a shop of its own with a stand-in of its own. The racy one looks its record up before /verify and writes it after. */
async function r35(shop: Shop, network: string, i: number): Promise<Result> {
  const double = await startDouble(0);
  const closers: (() => Promise<void>)[] = [() => double.close()];
  try {
    let url: string;
    if (shop === "racy") {
      const s = await startCrashServer(double.url, { fault: "look_then_write", store: path.join(DIR, `${network.slice(0, 3)}-${i}.json`), port: 0, network });
      closers.push(() => s.close());
      url = s.url;
    } else {
      const s = await startGapServer(double.url, "same_atomic", network);   // it reserves the payment before it asks anybody
      closers.push(() => s.close());
      url = s.url;
      if (shop === "sound and slow") {
        const f = await slowFront(s.url, 350);
        closers.push(() => f.close());
        url = f.url;
      }
    }
    return of("R35", await probeIdenticalPayment(url, double, { network }));
  } finally { for (const c of closers.reverse()) await c(); }
}

test("the racy shop fails fifty times of fifty and the sound one never", async () => {
  for (const network of NETWORKS) {
    const racy = await runs(50, (i) => r35("racy", network, i));
    const red = racy.filter((r) => r.status === "fail" && (r.detail as any).settle_calls > 1);
    assert.equal(red.length, 50, `${network}: the racy shop passed or was not graded: ${said(racy.find((r) => !red.includes(r)) ?? racy[0])}`);
    // every copy that reaches /verify within 300 ms of the second meets it: on an idle machine all eight, under a heavy load fewer (5 and 7
    // were seen), and always more than one: that is what makes the verdict the same every time
    const sound = await runs(50, (i) => r35("sound", network, i));
    assert.equal(sound.filter((r) => r.status === "pass").length, 50, `${network}: ${said(sound.find((r) => r.status !== "pass") ?? sound[0])}`);
    assert.deepEqual([...new Set(sound.map((r) => (r.detail as any).settle_calls))], [1]);
    const slow = await runs(10, (i) => r35("sound and slow", network, i));
    assert.equal(slow.filter((r) => r.status === "pass").length, 10, `${network}, slow: ${said(slow.find((r) => r.status !== "pass") ?? slow[0])}`);
  }
});

/** A front that lets the first paid request through at once and holds every later one for `ms`: copies that reach the shop late. */
async function lateCopies(target: string, ms: number): Promise<{ url: string; close(): Promise<void> }> {
  let paid = 0;
  const server = http.createServer(async (rq, rs) => {
    if (rq.headers["payment-signature"] && paid++ > 0) await new Promise((ok) => setTimeout(ok, ms));
    try {
      const headers = Object.fromEntries(Object.entries(rq.headers).filter(([k]) => !["host", "connection"].includes(k))) as Record<string, string>;
      const r = await fetch(target, { headers, redirect: "manual" });
      const body = Buffer.from(await r.arrayBuffer()), back: Record<string, string> = {};
      r.headers.forEach((v, k) => { if (!["content-length", "connection", "transfer-encoding"].includes(k)) back[k] = v; });
      rs.writeHead(r.status, back); rs.end(body);
    } catch { rs.destroy(); }
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(server.address() as AddressInfo).port}/paid`,
    close: () => new Promise((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
}

async function late(ms: number, network: string, i: number): Promise<Result> {
  const double = await startDouble(0);
  const s = await startCrashServer(double.url, { fault: "look_then_write", store: path.join(DIR, `late-${ms}-${network.slice(0, 3)}-${i}.json`), port: 0, network });
  const f = await lateCopies(s.url, ms);
  try { return of("R35", await probeIdenticalPayment(f.url, double, { network })); } finally { await f.close(); await s.close(); await double.close(); }
}

test("copies that come later than 300 ms after the first still meet it", async () => {
  for (const network of NETWORKS) {
    // the first copy is alone for 500 ms: it waits, meets the others in the racy shop's gap, and the shop is caught
    const met = await runs(5, (i) => late(500, network, i));
    assert.equal(met.filter((r) => r.status === "fail" && (r.detail as any).settle_calls > 1).length, 5, `${network}: ${said(met.find((r) => r.status !== "fail") ?? met[0])}`);
  }
});

test("a sound server that gives its payment service one second is not told that nothing was settled", async () => {
  const double = await startDouble(0);
  // between the server and the stand-in: an answer that takes a second or more is no answer
  const hurry = http.createServer(async (q, r) => {
    let body = ""; try { for await (const c of q) body += c; } catch { return; }
    try {
      const a = await fetch(double.url + q.url, { method: q.method, headers: { "content-type": "application/json" }, ...(body ? { body } : {}), signal: AbortSignal.timeout(1000) });
      r.writeHead(a.status, { "content-type": "application/json" }).end(await a.text());
    } catch { r.destroy(); }
  });
  await new Promise<void>((ok) => hurry.listen(0, "127.0.0.1", ok));
  const s = await startGapServer(`http://127.0.0.1:${(hurry.address() as AddressInfo).port}`, "same_atomic", BASE_SEPOLIA);
  try { const r = of("R35", await probeIdenticalPayment(s.url, double, { network: BASE_SEPOLIA })); assert.equal(r.status, "pass", said(r)); }
  finally { await s.close(); hurry.closeAllConnections(); hurry.close(); await double.close(); }
});

async function r12(fault: ReplicaFault, network: string): Promise<Result> {
  const double = await startDouble(0);
  const s = await startReplicaServer(double.url, { fault, network });
  try { return of("R12", await probeParallel(s.url, double, { network })); } finally { await s.close(); await double.close(); }
}

async function r13(how: "one record" | "a record each" | "one record, written late", network: string): Promise<Result> {
  const double = await startDouble(0);
  const store = newReplicaStore(), fault: ReplicaFault = how === "one record, written late" ? "check_then_set" : "";
  const a = await startReplicaServer(double.url, { network, store, fault });
  const b = await startReplicaServer(double.url, { network, store: how === "a record each" ? newReplicaStore() : store, fault });
  try { return of("R13", await probeReplicas(a.url, b.url, double, { network })); } finally { await a.close(); await b.close(); await double.close(); }
}

test("R12 and R13 fail their faulty builds every time", async () => {
  for (const network of NETWORKS) {
    const late = await runs(20, () => r12("check_then_set", network));
    assert.equal(late.filter((r) => r.status === "fail").length, 20, `${network}, R12: ${said(late.find((r) => r.status !== "fail") ?? late[0])}`);
    const good = await runs(20, () => r12("", network));
    assert.equal(good.filter((r) => r.status === "pass").length, 20, `${network}, R12's control: ${said(good.find((r) => r.status !== "pass") ?? good[0])}`);
    const each = await runs(20, () => r13("a record each", network));
    assert.equal(each.filter((r) => r.status === "fail").length, 20, `${network}, R13: ${said(each.find((r) => r.status !== "fail") ?? each[0])}`);
    const one = await runs(20, () => r13("one record", network));
    assert.equal(one.filter((r) => r.status === "pass").length, 20, `${network}, R13's control: ${said(one.find((r) => r.status !== "pass") ?? one[0])}`);
  }
});
