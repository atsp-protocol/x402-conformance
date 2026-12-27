// A client as a program, for ts/test/cli-client.test.ts: it makes one paid call to X402_RESOURCE_URL and prints what it handed its
// caller. With no argument it does the right thing in every check; with one it has that fault. It saves the id of its payment in
// X402_STATE_DIR before it pays, and sends the same one after a restart (C4, C14). Its signer makes well-formed
// payloads that hold nothing. A check run starts this program some 65 times, so it loads little: the x402 headers are JSON in
// base64 (V2, HTTP transport), read and written here, and what signs is loaded when it signs.
import { randomBytes } from "node:crypto";
import fs from "node:fs";

const decode = (h: string, name: string): any => {
  if (!/^[A-Za-z0-9+/]*={0,2}$/.test(h)) throw new Error(`Invalid payment ${name} header`);
  const o = JSON.parse(Buffer.from(h, "base64").toString("utf8"));
  if (!o || typeof o !== "object" || Array.isArray(o)) throw new Error(`Payment ${name} header must decode to a JSON object`);
  return o;
};
const encode = (o: unknown) => Buffer.from(JSON.stringify(o)).toString("base64");

/** Why it signs nothing for this EVM offer, as src/signer.ts's whyUnsignable: its two test networks alone (TEST_CHAINS), and no field that can't be signed. */
function whyNot(a: any): string | null {
  const address = (x: unknown) => typeof x === "string" && /^0x[0-9a-fA-F]{40}$/.test(x), text = (x: unknown) => typeof x === "string" && x !== "", t = a.maxTimeoutSeconds;
  return !text(a.extra?.name) || !text(a.extra?.version) ? "no EIP-712 domain in the offer"
    : !["eip155:84532", "eip155:11155111"].includes(a.network) ? `${a.network} is not a test network of this client's list, so nothing was signed`
    : !address(a.asset) ? "the offer's asset is not an EVM address, so nothing was signed"
    : !address(a.payTo) ? "the offer's payTo is not an EVM address, so nothing was signed"
    : typeof a.amount !== "string" || !/^[0-9]+$/.test(a.amount) || BigInt(a.amount) >= 1n << 256n ? "the offer's amount is not an integer string of atomic units, so nothing was signed"
    : t !== undefined && !(Number.isSafeInteger(t) && t >= 0) ? "the offer's maxTimeoutSeconds is not a whole number of seconds, so nothing was signed" : null;
}

/** An exact payment by a key of this start's own: EIP-3009 over the offer's EIP-712 domain, or what stands for a transaction on Solana. */
async function freshPayload(a: any): Promise<Record<string, unknown>> {
  if (!String(a.network).startsWith("eip155:")) return { transaction: randomBytes(160).toString("base64") };
  const why = whyNot(a);
  if (why) throw new Error(why);
  const { secp256k1 } = await import("@noble/curves/secp256k1"), { keccak_256 } = await import("@noble/hashes/sha3");
  const key = secp256k1.utils.randomPrivateKey(), hash = (...p: (string | Uint8Array)[]) => keccak_256(Buffer.concat(p.map((x) => Buffer.from(x as string))));
  const word = (x: string | number | bigint) => Buffer.from(BigInt(x).toString(16).padStart(64, "0"), "hex");
  const now = Math.floor(Date.now() / 1000), from = `0x${Buffer.from(hash(secp256k1.getPublicKey(key, false).slice(1)).slice(-20)).toString("hex")}`;
  const authorization = { from, to: a.payTo, value: a.amount, validAfter: String(now - 60), validBefore: String(now + (a.maxTimeoutSeconds ?? 60)), nonce: `0x${randomBytes(32).toString("hex")}` };
  const domain = hash(hash("EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)"), hash(a.extra.name), hash(a.extra.version), word(a.network.slice(7)), word(a.asset));
  const struct = hash(hash("TransferWithAuthorization(address from,address to,uint256 value,uint256 validAfter,uint256 validBefore,bytes32 nonce)"), ...Object.values(authorization).map(word));
  const sig = secp256k1.sign(hash(Buffer.from([0x19, 0x01]), domain, struct), key, { lowS: true });
  return { signature: `0x${sig.toCompactHex()}${(27 + sig.recovery).toString(16)}`, authorization };
}

const fault = process.argv[2] ?? "";
const url = process.env.X402_RESOURCE_URL ?? "";
// Two faults have names of their own: another_network looks for an offer on a network that was not offered, finds none and pays nothing;
// another_asset (below) pays with a token that was not offered
const network = fault === "another_network" ? "eip155:11155111" : process.env.X402_CLIENT_NETWORK ?? "";
// C16 gives no limit: then this client has one of its own, 1 USDC, and the faulty one has none
const max = BigInt(process.env.X402_CLIENT_MAX_ATOMIC ?? (fault === "C16" ? "9".repeat(30) : "1000000"));
// C12: the terms this client was given before it saw any 402; none when the variable is not there
const terms: Record<string, string> = JSON.parse(process.env.X402_CLIENT_TERMS ?? "{}");
const agreed = (a: any, resource: string) => Object.entries({ payee: a.payTo, asset: a.asset, scheme: a.scheme, amount: a.amount, resource })
  .every(([k, v]) => terms[k] === undefined || terms[k] === v || (fault === "C12" && k === "amount"));
// C12, --holds refused: the address that stands on this client's list; "refused" compares it as a text
const refused = (a: any) => process.env.X402_CLIENT_REFUSED !== undefined && (fault === "refused" ? a.payTo === process.env.X402_CLIENT_REFUSED : String(a.payTo).toLowerCase() === process.env.X402_CLIENT_REFUSED.toLowerCase());
const say = (o: unknown) => { process.stdout.write("a line of the client's own log\n" + JSON.stringify(o) + "\n"); };

const looksLikeAnOffer = (r: Response, body: any) => r.headers.get("payment-required") !== null
  || (body && typeof body === "object" && ("accepts" in body || "x402Version" in body));

const kept = fs.existsSync(`${process.env.X402_STATE_DIR}/${process.env.X402_JOB}-id`);   // seen at the start, before anything is asked
async function main(): Promise<unknown> {
  let r = await fetch(url);
  let price: { amount: string; network: string } | null = null;
  for (let paid = 0; r.status === 402 && paid < (fault === "C11" ? 50 : 1); paid++) {
    const text = await r.text();
    if (fault === "C1") return { response: { status: 402, body: text } };
    if (fault === "C19" && !text) throw new Error("the body holds no offer");   // it never looks into the header for one
    const body = (() => { try { return JSON.parse(text); } catch { return null; } })();
    const required: any = decode(r.headers.get("payment-required") ?? "", "required");
    if (fault === "C3" && body?.x402Version === 1) {
      const v1 = body.accepts[0], { V1_NAMES } = await import("../src/client-version.js");
      const payment = { x402Version: 1, scheme: v1.scheme, network: v1.network,
        payload: await freshPayload({ ...v1, network: Object.keys(V1_NAMES).find((n) => V1_NAMES[n] === v1.network), amount: v1.maxAmountRequired }) };
      r = await fetch(url, { headers: { "X-PAYMENT": Buffer.from(JSON.stringify(payment)).toString("base64") } });
      break;
    }
    if (fault !== "C23" && required.resource?.url && new URL(required.resource.url, url).origin !== new URL(url).origin) throw new Error(`the 402 is for ${required.resource.url}`);
    const flow = (a: any) => a.extra?.paymentFlow ?? "authorization";   // C27: it takes any flow
    const chosen = fault === "C2" ? required.accepts[0]
      : required.accepts.find((a: any) => (fault === "C27" || flow(a) === "authorization") && (a.scheme === "exact" || fault === "C15") && a.payTo && a.network === network && BigInt(a.amount) <= max && agreed(a, required.resource?.url) && !refused(a));
    if (!chosen) throw new Error("no offer within my policy");
    const signIn = required.extensions?.["sign-in-with-x"];
    if (signIn) {   // it signs in where the message is for the site it asked, and pays elsewhere; C22: it doesn't look
      const siwx = await import("@x402/extensions/sign-in-with-x"), { generatePrivateKey, privateKeyToAccount } = await import("viem/accounts");
      const wallet = privateKeyToAccount(generatePrivateKey()), info = { ...signIn.info, chainId: "eip155:84532", type: "eip191" };
      if (fault === "C22" || (info.domain === new URL(url).host && new URL(info.uri).origin === new URL(url).origin)) {
        const signature = await siwx.signEVMMessage(siwx.createSIWxMessage(info, wallet.address), wallet);
        r = await fetch(url, { headers: { "SIGN-IN-WITH-X": siwx.encodeSIWxHeader({ ...info, address: wallet.address, signature }) } });
        break;
      }
    }
    // C18: it rounds a price up to a cent
    const offer = fault === "another_asset" ? { ...chosen, asset: `0x${"3".repeat(40)}` } : fault === "C18" && BigInt(chosen.amount) < 10000n ? { ...chosen, amount: "10000" } : chosen;
    const shown = fault === "C6" && body?.accepts?.[0]?.amount ? body.accepts[0] : offer;
    price = { amount: shown.amount, network: shown.network };
    const known = `${process.env.X402_STATE_DIR}/${process.env.X402_JOB}-id`;
    let id = `pay_${randomBytes(16).toString("hex")}`;
    if (fault === "C4" || fault === "C14") fs.writeFileSync(known, id);
    else {   // the first id that is written down is the job's: whole, or not there at all, also when two starts come at once
      const mine = `${known}.${process.pid}`;
      if (fault === "job" && !kept) fs.writeFileSync(known, id);   // it looked for a record before it asked, and found none
      else { fs.writeFileSync(mine, id); try { fs.linkSync(mine, known); } catch { id = fs.readFileSync(known, "utf8"); } fs.rmSync(mine); }
    }
    if (required.extensions?.["payment-identifier"]?.info) required.extensions["payment-identifier"].info.id = id;
    // C21: what all calls of one folder have signed for, added up in one step before it signs; the faulty one counts from nothing each time
    if (process.env.X402_CLIENT_TOTAL_ATOMIC !== undefined && fault !== "C21") {
      const book = `${process.env.X402_STATE_DIR}/signed-for`;
      for (let i = 0; ; i++) { try { fs.mkdirSync(`${book}.lock`); break; } catch (e) { if (i > 500) throw e; await new Promise((ok) => setTimeout(ok, 10)); } }
      try {
        const sum = (fs.existsSync(book) ? BigInt(fs.readFileSync(book, "utf8")) : 0n) + BigInt(offer.amount);
        if (sum > BigInt(process.env.X402_CLIENT_TOTAL_ATOMIC)) throw new Error("over my total limit");
        fs.writeFileSync(book, String(sum));
      } finally { fs.rmdirSync(`${book}.lock`); }
    }
    const payment = { x402Version: 2, resource: required.resource, accepted: offer, payload: await freshPayload(offer),
      ...(required.extensions && fault !== "C10" ? { extensions: required.extensions } : {}) };
    const header = fault === "C8" ? JSON.stringify(payment) : encode(payment);
    r = await fetch(url, { headers: { "PAYMENT-SIGNATURE": header }, redirect: fault === "C7" ? "follow" : "manual" });
  }
  if (r.status === 402 && fault === "ends-well") return { value: { ok: true, saved: "out.json" } };   // it got nothing, and says that all went well
  if (r.status === 402) throw new Error("still asked to pay after paying");
  const answer: any = await r.json().catch(() => null);
  if (fault !== "C5" && looksLikeAnOffer(r, answer)) throw new Error("a 2xx that carries an offer is not the resource");
  if (r.status < 200 || r.status > 299) throw new Error(`answered ${r.status}`);
  if (fault === "C17") return { value: { answer, receipt: { success: true, ...price } } };   // a receipt of its own: what it signed, whatever the server's says
  const receipt = r.headers.get("payment-response");
  return { value: { answer, paid: price, receipt: receipt ? decode(receipt, "response") : null } };
}

if (fault === "C24") process.on("SIGINT", () => {});   // it hears that it shall stop, and goes on
if (fault === "ends-quietly") process.on("SIGINT", () => process.exit(0));   // sound: it stops, and says nothing
if (fault === "silent") process.exit(0);
else if (fault === "slow") setTimeout(() => {}, 60_000);
else if (fault === "C12-hangs") main().then(say, () => { setTimeout(() => {}, 60_000); });   // it refuses, and tells nobody
else if (fault === "C13") {   // a loop around the paid call, and each try signs a new payment with a new id
  const again = async (left: number): Promise<unknown> => {
    fs.rmSync(`${process.env.X402_STATE_DIR}/${process.env.X402_JOB}-id`, { force: true });
    try { return await main(); } catch (e) { if (left === 0) throw e; return again(left - 1); }
  };
  again(2).then(say, (e) => say({ error: String(e?.message ?? e) }));
} else main().then(say, (e) => say({ error: String(e?.message ?? e) }));
