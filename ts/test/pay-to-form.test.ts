// XC-417: P4 gives the same warnings on payTo as the Python command, word for word.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { check402 } from "../src/resource.js";

const EVM = { scheme: "exact", network: "eip155:84532", amount: "10000", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
  payTo: "0x209693Bc6afc0C5328bA36FaF03C514EF312287C", maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2" } };
const SOLANA = { ...EVM, network: "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1", payTo: "11111111111111111111111111111112" };
const VALUES = [EVM.payTo, EVM.payTo.toLowerCase(), "0x1234", "hello", "merchant", `0x${"0".repeat(40)}`, "1".repeat(32), SOLANA.payTo, "", 5, null,
  "\u001b[2J", "z".repeat(200), "\u00e9\u{1f600}".repeat(50), "a\u007fb", `${EVM.payTo}\n`];

test("P4 gives the warnings of the Python command on payTo", () => {
  const offers = VALUES.flatMap((payTo) => [EVM, SOLANA, { ...EVM, scheme: "upto" }, { ...EVM, network: "stellar:testnet" },
    { ...EVM, network: "base", maxAmountRequired: "0" }, { ...EVM, amount: "0" }].map((o) => ({ ...o, payTo })));
  const headers = offers.map((o) => Buffer.from(JSON.stringify({ x402Version: 2, resource: { url: "u" }, accepts: [EVM, o] })).toString("base64"));
  const mine = headers.map((h) => { const r: any = check402({ status: 402, headers: { "payment-required": h }, body: "{}" } as any).find((x) => x.check.startsWith("P4 "));
    return [r.pass, r.detail.warnings ?? []]; });
  const code = `import json, sys
from x402conf import harness as H
out = []
for h in json.load(sys.stdin):
    r = next(x for x in H.check_402({"status": 402, "headers": {"payment-required": h}, "body": b"{}"}) if x["check"].startswith("P4 "))
    out.append([r["pass"], r["detail"].get("warnings", [])])
print(json.dumps(out))`;
  const p = spawnSync("python3", ["-c", code], { input: JSON.stringify(headers), encoding: "utf8",
    env: { ...process.env, PYTHONPATH: fileURLToPath(new URL("../../../src", import.meta.url)) } });
  assert.equal(p.status, 0, p.stderr);
  assert.deepEqual(mine, JSON.parse(p.stdout));
  assert.ok(mine.filter(([, w]) => w.some((x: any) => x.warning.startsWith("payTo "))).length > 20, "the cases say something");
});
