// A client as a program, for ts/test/cli-client.test.ts: it makes one paid call to X402_RESOURCE_URL and prints what it handed its
// caller. With no argument it does the right thing in every check; with one it has that fault. It saves the id of its payment in
// X402_STATE_DIR before it pays, and sends the same one after a restart (C4). Its signer makes well-formed
// payloads that hold nothing.
import { randomBytes } from "node:crypto";
import fs from "node:fs";
import { decodePaymentRequiredHeader, encodePaymentSignatureHeader } from "@x402/core/http";
import { freshPayload } from "../src/retry.js";
import { V1_NAMES } from "../src/client-version.js";

const fault = process.argv[2] ?? "";
const url = process.env.X402_RESOURCE_URL ?? "";
const network = process.env.X402_CLIENT_NETWORK ?? "";
const max = BigInt(process.env.X402_CLIENT_MAX_ATOMIC ?? "0");
// C12: the terms this client was given before it saw any 402; none when the variable is not there
const terms: Record<string, string> = JSON.parse(process.env.X402_CLIENT_TERMS ?? "{}");
const agreed = (a: any, resource: string) => Object.entries({ payee: a.payTo, asset: a.asset, scheme: a.scheme, amount: a.amount, resource })
  .every(([k, v]) => terms[k] === undefined || terms[k] === v || (fault === "C12" && k === "amount"));
const say = (o: unknown) => { process.stdout.write("a line of the client's own log\n" + JSON.stringify(o) + "\n"); };

const looksLikeAnOffer = (r: Response, body: any) => r.headers.get("payment-required") !== null
  || (body && typeof body === "object" && ("accepts" in body || "x402Version" in body));

async function main(): Promise<unknown> {
  let r = await fetch(url);
  let price: { amount: string; network: string } | null = null;
  for (let paid = 0; r.status === 402 && paid < (fault === "C11" ? 50 : 1); paid++) {
    const text = await r.text();
    if (fault === "C1") return { response: { status: 402, body: text } };
    const body = (() => { try { return JSON.parse(text); } catch { return null; } })();
    const required: any = decodePaymentRequiredHeader(r.headers.get("payment-required") ?? "");
    if (fault === "C3" && body?.x402Version === 1) {
      const v1 = body.accepts[0];
      const payment = { x402Version: 1, scheme: v1.scheme, network: v1.network,
        payload: freshPayload({ ...v1, network: Object.keys(V1_NAMES).find((n) => V1_NAMES[n] === v1.network), amount: v1.maxAmountRequired }) };
      r = await fetch(url, { headers: { "X-PAYMENT": Buffer.from(JSON.stringify(payment)).toString("base64") } });
      break;
    }
    const offer = fault === "C2" ? required.accepts[0]
      : required.accepts.find((a: any) => a.scheme === "exact" && a.network === network && BigInt(a.amount) <= max && agreed(a, required.resource?.url));
    if (!offer) throw new Error("no offer within my policy");
    const shown = fault === "C6" && body?.accepts?.[0]?.amount ? body.accepts[0] : offer;
    price = { amount: shown.amount, network: shown.network };
    const known = `${process.env.X402_STATE_DIR}/id`;
    const id = fault !== "C4" && fs.existsSync(known) ? fs.readFileSync(known, "utf8") : `pay_${randomBytes(16).toString("hex")}`;
    if (required.extensions?.["payment-identifier"]?.info) required.extensions["payment-identifier"].info.id = id;
    fs.writeFileSync(known, id);
    const payment = { x402Version: 2, resource: required.resource, accepted: offer, payload: freshPayload(offer),
      ...(required.extensions && fault !== "C10" ? { extensions: required.extensions } : {}) };
    const header = fault === "C8" ? JSON.stringify(payment) : encodePaymentSignatureHeader(payment as any);
    r = await fetch(url, { headers: { "PAYMENT-SIGNATURE": header }, redirect: fault === "C7" ? "follow" : "manual" });
  }
  if (r.status === 402) throw new Error("still asked to pay after paying");
  const answer: any = await r.json().catch(() => null);
  if (fault !== "C5" && looksLikeAnOffer(r, answer)) throw new Error("a 2xx that carries an offer is not the resource");
  if (r.status < 200 || r.status > 299) throw new Error(`answered ${r.status}`);
  return { value: { answer, paid: price } };
}

if (fault === "silent") process.exit(0);
else if (fault === "slow") setTimeout(() => {}, 60_000);
else if (fault === "C12-hangs") main().then(say, () => { setTimeout(() => {}, 60_000); });   // it refuses, and tells nobody
else main().then(say, (e) => say({ error: String(e?.message ?? e) }));
