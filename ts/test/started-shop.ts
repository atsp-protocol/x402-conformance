// What `live --start` and `resource --start` run in start-option.test.ts: a stock shop that prints while it works, with a helper in its own
// process group that doesn't hear SIGTERM. NOTES is a folder it leaves its notes in. MODE: "silent" never opens its port, "ends" stops before it
// does, "asks" sends the stand-in a /verify and a /settle of its own, which no unpaid run gives it a reason for.
import { spawn } from "node:child_process";
import { appendFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { startTwoNetworkShop } from "./two-network-shop.js";

const { NOTES, MODE, PORT, X402_FACILITATOR_URL: facilitator, FACILITATOR_URL: own } = process.env as Record<string, string>;
const note = (name: string, text: string) => writeFileSync(path.join(NOTES, name), text);
const helper = spawn(process.execPath, ["-e", "process.on('SIGTERM', () => {}); console.log('ready'); setInterval(() => {}, 1000)"], { stdio: ["ignore", "pipe", "ignore"] });
await new Promise((ok) => helper.stdout.once("data", ok));
note("facilitator", `${facilitator} ${own ?? ""}`);
note("pids", `${process.pid} ${helper.pid}`);
console.log('{"verdict": "pass", "printed": "by the shop"}');
console.error("a line on stderr");
process.stdout.write("no line end");
if (MODE === "ends") process.exit(3);
if (MODE === "asks") {
  const body = JSON.stringify({ x402Version: 2, paymentPayload: { accepted: { network: "eip155:84532" }, payload: { transaction: "x" } }, paymentRequirements: { network: "eip155:84532", amount: "1" } });
  for (const at of ["/verify", "/settle"]) appendFileSync(path.join(NOTES, "said"), await (await fetch(facilitator + at, { method: "POST", body })).text() + "\n");
}
if (MODE !== "silent") await startTwoNetworkShop(facilitator, ["eip155:8453", "eip155:84532"], { port: Number(PORT) });
setInterval(() => console.log("still open"), 200);
