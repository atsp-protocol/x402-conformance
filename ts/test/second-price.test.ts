// XC-439: P4 gives the same warning on a second price in one offer as the Python command, word for word, in both versions.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { check402 } from "../src/resource.js";

const V2 = { scheme: "exact", network: "eip155:84532", amount: "1000", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
  payTo: "0x789Df09f16803E86c01b6DF944eDB852504a1510", maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2" } };
const { amount, ...rest } = V2;
const V1 = { ...rest, network: "base-sepolia", maxAmountRequired: amount, resource: "http://127.0.0.1/paid", description: "d", mimeType: "text/plain" };
const OTHERS = ["99999", "0", "1000", "0001000", "9".repeat(5000), "", "1.5", "$0.02", "99999\n", "\u0661", 99999, null, ["5"], { a: "1" }];

test("P4 gives the warning of the Python command on a second price", () => {
  const bodies = OTHERS.flatMap((v) => [{ x402Version: 2, resource: { url: "u" }, accepts: [V2, { ...V2, maxAmountRequired: v }] },
    { x402Version: 2, resource: { url: "u" }, accepts: [{ ...V2, amount: "abc", maxAmountRequired: v }] },
    { x402Version: 1, error: "e", accepts: [V1, { ...V1, amount: v }] }]);
  const asked = bodies.map((b) => ({ headers: b.x402Version === 2 ? { "payment-required": Buffer.from(JSON.stringify(b)).toString("base64") } : {},
    body: JSON.stringify(b) }));
  const mine = asked.map((a) => { const r: any = check402({ status: 402, ...a } as any).find((x) => x.check.startsWith("P4 "));
    return [r.pass, r.detail.warnings ?? []]; });
  const code = `import json, sys
from x402conf import harness as H
out = []
for a in json.load(sys.stdin):
    r = next(x for x in H.check_402({"status": 402, "headers": a["headers"], "body": a["body"].encode()}) if x["check"].startswith("P4 "))
    out.append([r["pass"], r["detail"].get("warnings", [])])
print(json.dumps(out))`;
  const p = spawnSync("python3", ["-c", code], { input: JSON.stringify(asked), encoding: "utf8",
    env: { ...process.env, PYTHONPATH: fileURLToPath(new URL("../../../src", import.meta.url)) } });
  assert.equal(p.status, 0, p.stderr);
  assert.deepEqual(mine, JSON.parse(p.stdout));
  const said = mine.filter(([, w]) => w.some((x: any) => x.warning.startsWith("the offer states two prices")));
  assert.equal(said.length, 6, "99999, 0 and the long number, in version 2 and in version 1, and nothing else");
});
