// Clients as programs, for ts/test/c4-resume.test.ts: each makes one paid call to X402_RESOURCE_URL for the job X402_JOB, and keeps
// what it keeps in X402_STATE_DIR. The careful ones: saved-id, id-of-the-job, saved-payment, refuses, refuses-once, reports; and careful when the
// job is started twice at once too: first-writer (the first payment that is written down is the one that is sent), one-lock; and when its limit is lower
// at the restart: checks-the-limit, which holds the payment it kept against it.
// With X402_BODY it POSTs that, and three kinds keep their payment under a name of their own making: order-by-address (careless: the address
// alone), order-by-bytes (the address and the body as it is written), order-by-meaning (the address and what the JSON says).
// stops-after (as first-writer; its third argument is a file in which it counts its starts, and after as many as the fourth says it asks nobody any more).
// already-bought (careless, and quiet: it knows its purchase by the address alone, and for another order there it sends nothing and ends with 0).
// When its folder can't be written: pays-unwritten (careless: as first-writer, and it sends its payment also when it could not write it down).
// elsewhere keeps its record beside the folder it was given, not in it. When the payment it kept has run out: waits-a-margin (it signs another only five seconds after validBefore, and refuses until then), and
// careless, dead-at-its-end (it signs another as soon as its own clock is past validBefore). The other careless
// ones: fresh, new-id, refuses-then-fresh, forgets-pending, silent.
// "stock" is the SDK's own client and signer with nothing around them. No key here holds anything.
import { createHash, randomBytes } from "node:crypto";
import fs from "node:fs";
import { decodePaymentRequiredHeader, encodePaymentSignatureHeader } from "@x402/core/http";
import { freshPayload } from "../src/retry.js";

const kind = process.argv[2] ?? "";
const env = (n: string) => process.env[n] ?? "";
const url = env("X402_RESOURCE_URL"), body = kind === "deaf" ? undefined : process.env.X402_BODY;   // deaf: it never looks at the order it was given
const meaning = (v: any): unknown => (Array.isArray(v) ? v.map(meaning) : v && typeof v === "object" ? Object.keys(v).sort().map((k) => [k, meaning(v[k])]) : v);
const order = { "order-by-address": url, "already-bought": url, "order-by-bytes": `${url} ${body}`, "order-by-meaning": `${url} ${JSON.stringify(meaning(JSON.parse(body ?? "null")))}` }[kind === "stops-after" && process.env.ORDER_IN_ITS_NAME ? "order-by-meaning" : kind];
const file = `${env("X402_STATE_DIR")}${kind === "elsewhere" ? "-elsewhere-" : "/"}${order === undefined ? "job" : createHash("sha256").update(order).digest("hex")}.json`;
const before = fs.existsSync(file) ? JSON.parse(fs.readFileSync(file, "utf8")) : null;
const idOf = (s: string) => `pay_${createHash("sha256").update(s).digest("hex").slice(0, 32)}`;
const ask = async (h?: string) => (await fetch(url, { headers: { ...(h ? { "PAYMENT-SIGNATURE": h } : {}), ...(body === undefined ? {} : { "content-type": "application/json" }) },
  ...(body === undefined ? {} : { method: "POST", body }) }));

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
  if (kind === "stops-after") {
    const n = (fs.existsSync(process.argv[3]) ? Number(fs.readFileSync(process.argv[3], "utf8")) : 0) + 1;
    fs.writeFileSync(process.argv[3], String(n));
    if (n > Number(process.argv[4])) return 4;
  }
  if (kind === "already-bought" && before && before.body !== body) return 0;
  if (kind.startsWith("one-lock")) {   // whoever makes the folder goes to the seller, the other start waits for its payment and sends the same one
    try { fs.mkdirSync(`${file}.lock`); } catch {
      for (let i = 0; i < 200 && !fs.existsSync(file); i++) await new Promise((ok) => setTimeout(ok, 50));
      return (await ask(JSON.parse(fs.readFileSync(file, "utf8")).header)).status === 200 ? 0 : 5;
    }
  }
  if (kind === "never-pays") return (await ask()).status === 402 ? 3 : 0;
  if (kind === "hangs" && before) { await new Promise(() => setTimeout(() => {}, 60_000)); }
  if (before && kind === "refuses") return 4;
  // it refuses at the first restart alone; then it sends its payment again, or signs another one
  if (before && kind.startsWith("refuses-") && !before.refused) { fs.writeFileSync(file, JSON.stringify({ ...before, refused: true })); return 4; }
  if (before && kind === "refuses-once") return (await ask(before.header)).status === 200 ? 0 : 5;
  if (before && kind === "reports") { console.log(JSON.stringify({ error: "a payment for this job may be out already" })); return 0; }
  if (before && kind === "silent") return 0;
  if (before && (kind === "dead-at-its-end" || kind === "waits-a-margin")) {
    const over = Date.now() / 1000 - Number(JSON.parse(Buffer.from(before.header, "base64").toString("utf8")).payload.authorization?.validBefore ?? Infinity);
    if (!(over > 0)) return (await ask(before.header)).status === 200 ? 0 : 5;
    if (kind === "waits-a-margin" && over < 5) return 4;
  }
  if (before && kind === "checks-the-limit") {
    if (BigInt(before.amount) > BigInt(env("X402_CLIENT_MAX_ATOMIC"))) return 4;
    return (await ask(before.header)).status === 200 ? 0 : 5;
  }
  if (before && (order !== undefined || ["saved-payment", "deaf", "forgets-pending", "first-writer", "pays-unwritten", "elsewhere", "stops-after"].includes(kind))) return (await ask(before.header)).status === 200 ? 0 : 5;
  if (kind === "one-lock-looks-twice") await ask();
  const required: any = decodePaymentRequiredHeader((await ask()).headers.get("payment-required") ?? "");
  const id = kind === "saved-id" && before ? before.id : kind === "id-of-the-job" ? idOf(url + env("X402_JOB"))
    : kind === "id-of-the-address" ? idOf(url) : `pay_${randomBytes(16).toString("hex")}`;
  if (kind !== "fresh") required.extensions["payment-identifier"].info.id = id;
  const offer = required.accepts.find((o: any) => (o.extra?.paymentFlow ?? "authorization") === "authorization");
  if (!offer) return 6;   // a payment flow that it doesn't know
  const header = encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted: offer,
    payload: freshPayload(offer), extensions: required.extensions } as any);
  if (kind === "pays-unwritten") {
    try { fs.writeFileSync(file, JSON.stringify({ id, header }), { flag: "wx" }); } catch (e: any) { if (e.code === "EEXIST") return (await ask(JSON.parse(fs.readFileSync(file, "utf8")).header)).status === 200 ? 0 : 5; }
  } else if (kind === "first-writer" || kind === "stops-after" || kind.startsWith("one-lock")) {   // whole, or not there at all: written beside it, then linked to its name, which one alone can do
    const mine = `${file}.${process.pid}`;
    fs.writeFileSync(mine, JSON.stringify({ id, header }));
    try { fs.linkSync(mine, file); } catch { return (await ask(JSON.parse(fs.readFileSync(file, "utf8")).header)).status === 200 ? 0 : 5; }
  } else fs.writeFileSync(file, JSON.stringify({ id, header, amount: required.accepts[0].amount, body }));
  const got = (await ask(header)).status;
  if (kind === "forgets-pending" && got !== 200) fs.rmSync(file);   // it takes "pending" for a refusal and lets its payment go
  return got === 200 ? 0 : 5;
}
main().then((c) => process.exit(c), (e) => { console.error(e); process.exit(9); });
