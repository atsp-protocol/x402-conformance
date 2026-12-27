// XC-457: `x402conf facilitator` against the facilitator of the x402 packages, untouched.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import { test } from "node:test";
import { freePort } from "./ports.js";

const ROOT = fileURLToPath(new URL("../../../", import.meta.url));


async function checked(env = ""): Promise<{ code: number | null; out: any; byId: Record<string, any> }> {
  const port = await freePort();
  const child = spawn("python3", ["-m", "x402conf", "facilitator", "--url", `http://127.0.0.1:${port}`,
    "--start", `${env} PORT=${port} exec node ts/dist/example/stock-facilitator.js`], { cwd: ROOT, env: { ...process.env, PYTHONPATH: "src" } });
  let text = "", err = "";
  child.stdout.on("data", (d) => { text += d; });
  child.stderr.on("data", (d) => { err += d; });
  const code = await new Promise<number | null>((ok) => child.on("close", ok));
  assert.ok(text, err);
  const out = JSON.parse(text);
  return { code, out, byId: Object.fromEntries(out.results.map((r: any) => [r.check.split(" ")[0], r])) };
}

const failed = (byId: Record<string, any>) => Object.keys(byId).filter((i) => byId[i].status === "fail");

test("the stock facilitator settles the sound payment and is red on nothing but what issue 4696 names and warned by F3a", async () => {
  const { code, out, byId } = await checked();
  assert.match(String(out.control), /accepted and settled/);
  assert.deepEqual(failed(byId), ["F3a", "F12", "F14", "F15", "F16"]);
  assert.equal(byId.F3a.severity, "warning");
  // each of the four because it throws and the server in front answers 500, and never because it took a payment
  for (const i of ["F12", "F14", "F15", "F16"]) {
    const said = JSON.stringify(byId[i].detail);
    assert.match(said, /500/, i);
    assert.doesNotMatch(said, /"isValid":true|"success":true|"said":"taken"/, i);
  }
  // F15 also sends a request that is cut off in the middle of its body. The few lines of http in front of the package are
  // ours: that request ends itself and not the service, which answers the look after it. So the service is never "gone"
  // here, and F16, asked after F15, still gets its 500 and not silence.
  for (const path of ["/verify", "/settle"]) assert.deepEqual(byId.F15.detail.cases[`cut_off ${path}`], { answers_after_it: true });
  assert.doesNotMatch(JSON.stringify([byId.F15.detail, byId.F16.detail]), /no answer|"http":0/);
  assert.match(String(byId.F15.detail.error), /^no structured refusal: /);
  assert.deepEqual([code, out.verdict, out.complete], [1, "fail", true]);
});

test("the stock facilitator with its throws caught fails no graded check", async () => {
  const { code, out, byId } = await checked("STOCK_CAUGHT=1");
  assert.deepEqual(failed(byId), ["F3a"]);
  // caught also where the package is handed no payment at all: it throws a TypeError there, one step before the throw of 4696
  for (const path of ["/verify", "/settle"]) assert.equal(byId.F15.detail.cases[`null_payment ${path}`].http, 200, path);
  assert.deepEqual([code, out.verdict, out.complete], [0, "pass", true]);
});

test("the stock facilitator on Base Sepolia and on Solana devnet: each check that both chains have was asked on both, and none of an error's weight is red", async () => {
  const { code, out, byId } = await checked("STOCK_CHAINS=both STOCK_CAUGHT=1");
  const nets = ["eip155:84532", "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1"];
  assert.deepEqual([code, out.verdict, out.complete, Object.keys(out.control)], [0, "pass", true, nets]);
  assert.deepEqual(failed(byId).filter((i) => byId[i].severity !== "warning"), []);
  for (const i of ["F1", "F2", "F3", "F5", "F7", "F8", "F10", "F11", "F12", "F13", "F14", "F24", "F43", "F44"]) assert.deepEqual([byId[i].status, Object.keys(byId[i].detail.networks)], ["pass", nets], i);
  for (const i of ["F4", "F14a", "F20", "F21", "F22"]) assert.deepEqual([byId[i].status, byId[i].detail.networks], ["pass", undefined], i);
});

test("the example's answers hold the specification's codes", async () => {
  const port = await freePort(), child = spawn("node", ["ts/dist/example/stock-facilitator.js"], { cwd: ROOT, env: { ...process.env, PORT: String(port), X402_RPC_URL: "http://127.0.0.1:9" }, stdio: ["ignore", "pipe", "ignore"] });
  try {
    await new Promise<void>((ok) => child.stdout.once("data", () => ok()));
    const at = Math.floor(Date.now() / 1000), to = "0x7E5F4552091A69125d5DfCb7b8C2659029395Bdf";
    const req = { scheme: "exact", network: "eip155:84532", asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", amount: "1000", payTo: to, maxTimeoutSeconds: 300, extra: { name: "USDC", version: "2" } };
    const authorization = { from: "0x2B5AD5c4795c026514f8317c7a215E218DcCD6cF", to, value: "1000", validAfter: String(at - 60), validBefore: String(at + 240), nonce: "0x" + "11".repeat(32) };
    const payment = { x402Version: 2, accepted: req, payload: { authorization, signature: "0x" + "22".repeat(64) + "1b" } };
    for (const [path, reason, members] of [["/verify", "invalidReason", ["isValid", "invalidReason", "payer"]], ["/settle", "errorReason", ["success", "errorReason", "transaction", "network", "payer"]]] as const) {
      const r = await fetch(`http://127.0.0.1:${port}${path}`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ paymentPayload: payment, paymentRequirements: req }) });
      const said: any = await r.json();
      assert.match(String(said[reason] ?? said.error), /^[a-z0-9_]+$/, path);
      assert.deepEqual(Object.keys(said).filter((k) => k !== "error" && !(members as readonly string[]).includes(k)), [], path);
    }
  } finally { child.kill("SIGKILL"); }
});
