// XC-264: P4 flags a leading zero in an amount, with the verdict and the words of the Python command.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { check402, P4 } from "../src/resource.js";

const SRC = fileURLToPath(new URL("../../../src", import.meta.url));
const AMOUNTS = ["010000", "0010", "01", "10000", "0", "000", "1"];
const offer = (amount: string) => ({ x402Version: 2, resource: { url: "http://127.0.0.1/paid" }, accepts: [{ scheme: "exact",
  network: "eip155:84532", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", payTo: "0x209693Bc6afc0C5328bA36FaF03C514EF312287C",
  amount, maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2" } }] });

test("P4 flags a leading zero and gives the verdict and the words of the Python command", () => {
  const answers = AMOUNTS.map((a) => ({ status: 402, headers: { "payment-required": Buffer.from(JSON.stringify(offer(a))).toString("base64") }, body: "{}" }));
  const mine = answers.map((a) => check402(a as any).find((r) => r.check === P4)!);
  assert.deepEqual(mine.map((r) => r.pass), [false, false, false, true, true, true, true]);
  for (const i of [0, 1, 2]) assert.match(JSON.stringify(mine[i].detail), new RegExp(`amount '${AMOUNTS[i]}' has a leading zero`));
  const code = "import json,sys; from x402conf import harness as H\n" +
    "print(json.dumps([H._amount_finding({'amount': a, 'network': 'eip155:84532', 'scheme': 'exact'}, 'amount', 2) for a in json.loads(sys.argv[1])]))";
  const py = spawnSync("python3", ["-c", code, JSON.stringify(AMOUNTS)], { env: { ...process.env, PYTHONPATH: SRC }, encoding: "utf8" });
  assert.equal(py.status, 0, py.stderr);
  (JSON.parse(py.stdout) as [string | null, string | null][]).forEach(([problem, warning], i) => {
    assert.equal(problem === null, mine[i].pass, AMOUNTS[i]);
    for (const said of [problem, warning]) if (said) assert.ok(JSON.stringify(mine[i].detail).includes(said), `${AMOUNTS[i]}: ${said}`);
  });
});
