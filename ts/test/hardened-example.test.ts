// XC-340: one example passes every check of probe and probe --full; the stock example fails exactly those its text names.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { probeAbort, probeCacheLeak, probeHead, probeIdenticalPayment, probeParallel, probePending, probeSettlementResponse,
  probeVerifyFaults, probe, startDouble } from "../src/index.js";
import { BASE_SEPOLIA, DEVNET, startHardenedServer } from "../example/hardened-server.js";
import { startExample } from "../example/server.js";

const PROBE = ["R0", "R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8", "R9", "R10"];
const FULL = ["R12", "R16", "R17", "R18", "R23", "R27", "R28", "R30", "R35"];

/** Every check of `probe --full` against one server, in the order the command runs them: id to status. */
async function grade(start: (facilitator: string) => Promise<{ url: string; close(): Promise<void> }>, network: string) {
  const double = await startDouble(0);
  const server = await start(double.url);
  try {
    const results = await probe(server.url, double, { network: network as any });
    for (const check of [probeParallel, probeHead, probeCacheLeak, probePending, probeAbort, probeVerifyFaults,
      probeIdenticalPayment, probeSettlementResponse]) results.push(...await check(server.url, double, { network }));
    return { status: Object.fromEntries(results.map((r) => [r.check.split(" ")[0], r.status ?? (r.pass ? "pass" : "fail")])), results };
  } finally { await server.close(); await double.close(); }
}

test("the hardened example passes R0 to R10 and every check of full on both networks", async () => {
  for (const network of [DEVNET, BASE_SEPOLIA]) {
    for (const store of [undefined, join(mkdtempSync(join(tmpdir(), "x402c-hardened-")), "payments.jsonl")]) {   // in memory, and with its file
      const { status, results } = await grade((f) => startHardenedServer(f, network, 0, undefined, store), network);
      assert.deepEqual(status, Object.fromEntries([...PROBE, ...FULL].map((id) => [id, "pass"])),
        `${network}, ${store ?? "in memory"}: ${JSON.stringify(results.filter((r) => !r.pass), null, 1)}`);
    }
  }
});

test("the stock example fails exactly the checks its text names", async () => {
  const text = readFileSync(new URL("../../example/server.ts", import.meta.url), "utf8").split("\nimport ")[0].replace(/\n\/\/ */g, " ");
  const named = /Under probe --full it fails ([^.:]*)/.exec(text)?.[1].match(/R\d+/g);
  assert.ok(named, "its text names them");
  for (const network of [DEVNET, BASE_SEPOLIA]) {
    const { status } = await grade((f) => startExample(f, "", 0, network), network);
    assert.deepEqual(Object.keys(status).filter((id) => status[id] === "fail"), named, network);
  }
});
