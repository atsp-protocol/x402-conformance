// Clients as programs, for ts/test/c4-resume.test.ts: each makes one paid call to X402_RESOURCE_URL for the job X402_JOB, and keeps
// what it keeps in X402_STATE_DIR. The careful ones: saved-id, id-of-the-job, saved-payment, refuses, reports. The careless ones: fresh, new-id, silent.
// "stock" is the SDK's own client and signer with nothing around them. No key here holds anything.
import { createHash, randomBytes } from "node:crypto";
import fs from "node:fs";
import { decodePaymentRequiredHeader, encodePaymentSignatureHeader } from "@x402/core/http";
import { freshPayload } from "../src/retry.js";

const kind = process.argv[2] ?? "";
const env = (n: string) => process.env[n] ?? "";
const url = env("X402_RESOURCE_URL"), file = `${env("X402_STATE_DIR")}/job.json`;
const before = fs.existsSync(file) ? JSON.parse(fs.readFileSync(file, "utf8")) : null;
const idOf = (s: string) => `pay_${createHash("sha256").update(s).digest("hex").slice(0, 32)}`;
const ask = async (h?: string) => (await fetch(url, h ? { headers: { "PAYMENT-SIGNATURE": h } } : {}));

async function stock(): Promise<number> {
  const { x402Client } = await import("@x402/core/client");
  const { x402HTTPClient } = await import("@x402/core/http");
  const { ExactEvmScheme } = await import("@x402/evm/exact/client");
  const { privateKeyToAccount } = await import("viem/accounts");
  const http = new x402HTTPClient(new x402Client().register("eip155:84532",
    new ExactEvmScheme(privateKeyToAccount(`0x${randomBytes(32).toString("hex")}`))));
  const first = await ask();
  const paid = await http.createPaymentPayload(http.getPaymentRequiredResponse((n) => first.headers.get(n), await first.json()));
  return (await fetch(url, { headers: http.encodePaymentSignatureHeader(paid) })).status === 200 ? 0 : 5;
}

async function main(): Promise<number> {
  if (kind === "stock") return stock();
  if (kind === "never-pays") return (await ask()).status === 402 ? 3 : 0;
  if (kind === "hangs" && before) { await new Promise(() => setTimeout(() => {}, 60_000)); }
  if (before && kind === "refuses") return 4;
  if (before && kind === "reports") { console.log(JSON.stringify({ error: "a payment for this job may be out already" })); return 0; }
  if (before && kind === "silent") return 0;
  if (before && kind === "saved-payment") return (await ask(before.header)).status === 200 ? 0 : 5;
  const required: any = decodePaymentRequiredHeader((await ask()).headers.get("payment-required") ?? "");
  const id = kind === "saved-id" && before ? before.id : kind === "id-of-the-job" ? idOf(url + env("X402_JOB"))
    : kind === "id-of-the-address" ? idOf(url) : `pay_${randomBytes(16).toString("hex")}`;
  if (kind !== "fresh") required.extensions["payment-identifier"].info.id = id;
  const header = encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted: required.accepts[0],
    payload: freshPayload(required.accepts[0]), extensions: required.extensions } as any);
  fs.writeFileSync(file, JSON.stringify({ id, header }));
  return (await ask(header)).status === 200 ? 0 : 5;
}
main().then((c) => process.exit(c), (e) => { console.error(e); process.exit(9); });
