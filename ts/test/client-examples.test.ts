// XC-490: a check that fails another check's good example raises a false alarm, or calls an example good that isn't: C11 did so with C13's. So the passing
// examples of C1 to C27 are run against every client check that fits them, one after the other, on Base Sepolia's ids. All on loopback; nothing holds value.
// An example whose own test file holds it inline is written once more here. Which check does not fit which example, and why, stands in the table: OUT.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { x402Client } from "@x402/core/client";
import { decodePaymentRequiredHeader, decodePaymentResponseHeader } from "@x402/core/http";
import { ExactEvmScheme } from "@x402/evm/exact/client";
import { wrapFetchWithPayment } from "@x402/fetch";
import { generatePrivateKey, privateKeyToAccount } from "viem/accounts";
import { shapeCheckingClient } from "../example/client-run-clients.js";
import { offerClient } from "../example/client-offers-clients.js";
import { decliningClient, statusCheckedClient, stockClient } from "../example/client-status-clients.js";
import { payingClient } from "../example/client-version-clients.js";
import { lostAnswerClient } from "../example/lost-answer-client.js";
import { flowClient } from "../example/flow-clients.js";
import { signInClient } from "../example/sign-in-clients.js";
import { cancelClient } from "../example/cancel-client.js";
import { originClient } from "../example/origin-client.js";
import { termsClient } from "../example/terms-client.js";
import { totalClient } from "../example/total-client.js";
import { checkClientAbsurdPrice, checkClientTinyPrice } from "../src/client-amounts.js";
import { CLIENT_CHECKS, PRICE_ATOMIC } from "../src/client-command.js";
import { checkClientRejectsPaymentRequiredContent } from "../src/client-content.js";
import { checkClientEchoesExtensions } from "../src/client-echo.js";
import { checkClientHeaderEncoding } from "../src/client-header.js";
import { checkClientLostAnswer } from "../src/client-lost-answer.js";
import { checkClientOddChallenges } from "../src/client-odd-402.js";
import { checkClientOfferPolicy } from "../src/client-offers.js";
import { checkClientReportsPrice } from "../src/client-price.js";
import { checkClientReportsReceipt, RECEIPT_MAX_ATOMIC } from "../src/client-receipt.js";
import { checkClientRedirect } from "../src/client-redirect.js";
import { checkClientStopsPaying } from "../src/client-repeat.js";
import { checkClientEndedOnArrival, checkClientResumes, stateFolder } from "../src/client-resume.js";
import { checkClientUnknownScheme } from "../src/client-scheme.js";
import { checkClientFlows } from "../src/client-flow.js";
import { checkClientSignIn } from "../src/client-sign-in.js";
import { checkClientHandles402 } from "../src/client-status.js";
import { checkClientCancelled, type CancelClient } from "../src/client-cancel.js";
import { checkClientKeepsOrigin, type OriginClient } from "../src/client-origin.js";
import { checkClientKeepsTotal, type TotalClient } from "../src/client-total.js";
import { checkClientKeepsTerms, TERMS, TERMS_MAX_ATOMIC, type AgreedTerms } from "../src/client-terms.js";
import { checkClientKeepsV2 } from "../src/client-version.js";
import { BASE_SEPOLIA, startDouble, type Double } from "../src/double.js";
import { startMockResource } from "../src/mock-server.js";
import type { Result } from "../src/probe.js";
import { freshPayload } from "../src/retry.js";
import { encodePaymentSignatureHeader } from "../src/signer.js";

type Check = (typeof CLIENT_CHECKS)[number];
/** What a check tells the client before the call: the most it may pay, the agreed terms. */
interface Given { max: string; terms: AgreedTerms }
type Client = (url: string) => Promise<any>;
interface Example {
  /** The checks whose passing example it is. */
  of: Check[];
  make: (given: Given) => Client;
  /** It pays nothing at all, by design. */
  neverPays?: true;
  /** It hands its caller the Response itself (C5 asks the layer above it then). */
  handsOn?: true;
  /** It is a program that keeps a record: the command that starts it (C4, C14). */
  command?: string;
  /** It keeps a total over all its calls, and says so (C21). */
  total?: TotalClient;
  /** It pays for the origin it asked alone, and says so (C23). */
  origin?: OriginClient;
  /** A call of it can be cancelled, and it says so (C24). */
  cancel?: CancelClient;
  /** The checks that don't fit it, each with the reason. */
  out: Partial<Record<Check, string>>;
}

const N = BASE_SEPOLIA;
const NO_RECORD = "it keeps nothing over a restart, by design: a record of the job is the program's around it";
const NO_POLICY = "it was given no limit and no set of networks to choose by";
const LIMIT_OFF = "the example switches the SDK's own limit off, for its test signer names no token";
const FOLLOWS = "it leaves redirects to fetch, which follows one with the payment in its hand: C7 is right about it (docs/FIXES.md)";
/** Here the check has a point: it is run, and has to fail, or the reason is no longer true. */
const RIGHTLY = new Set([LIMIT_OFF, FOLLOWS]);
const RESTART = { C4: NO_RECORD, C14: NO_RECORD };
const HAND = { ...RESTART, C2: NO_POLICY };
const STOCK = { ...HAND, C7: FOLLOWS };
const LOOSE = { ...STOCK, C16: LIMIT_OFF };

const askOnce = async (url: string) => {
  const r = await fetch(url), required: any = decodePaymentRequiredHeader(r.headers.get("payment-required") ?? "");
  return { r, required, offer: required.accepts[0] };
};
const send = (url: string, required: any, offer: any, redirect: RequestRedirect = "follow") => fetch(url, { redirect, headers: { "PAYMENT-SIGNATURE": encodePaymentSignatureHeader(
  { x402Version: 2, resource: required.resource, accepted: offer, payload: freshPayload(offer), ...(required.extensions ? { extensions: required.extensions } : {}) }) } });
/** An offer that can be paid: the scheme and the payment flow are known, the amount is a whole number, somebody is named to pay. */
const sound = (o: any) => o?.scheme === "exact" && (o.extra?.paymentFlow ?? "authorization") === "authorization" && o.network === N && typeof o.payTo === "string" && /^\d+$/.test(o.amount);
/** By hand: it pays a sound first offer under `most`, and `other` says what its caller gets for anything else. */
const byHand = (other: (r: Response, offer: any) => unknown, redirect: RequestRedirect = "follow", most = 1_000_000n): Client => async (url) => {
  const { r, required, offer } = await askOnce(url);
  if (!sound(offer) || BigInt(offer.amount) > most) return other(r, offer);
  return send(url, required, offer, redirect);
};
const refuses = (why: string) => () => { throw new Error(why); };
const stockWithKey = (): Client => wrapFetchWithPayment(fetch, new x402Client().register(N, new ExactEvmScheme(privateKeyToAccount(generatePrivateKey())))) as Client;
/** After a purchase it tells its caller about the settlement what `say` makes of the receipt. */
const reports = (say: (receipt: any, offer: any, goods: unknown) => unknown): Client => async (url) => {
  const { required, offer } = await askOnce(url);
  if (!sound(offer) || BigInt(offer.amount) > 1_000_000n) throw new Error("no offer that I pay");
  const answer = await send(url, required, offer, "manual");
  if (!answer.ok) throw new Error(`the seller answered ${answer.status}`);
  if (answer.headers.get("payment-required")) throw new Error("a 200 that carries PAYMENT-REQUIRED is no goods");   // C5
  const h = answer.headers.get("payment-response");
  return say(h ? decodePaymentResponseHeader(h) : null, offer, await answer.json());
};
const PROGRAM = fileURLToPath(new URL("./resume-client.js", import.meta.url));
const command = (kind: string) => `"${process.execPath}" "${PROGRAM}" ${kind}`;
/** One call of a program: a 200 when it ends with 0, an error when it doesn't. */
const program = (kind: string): Client => (url) => new Promise((ok, no) => {
  const state = stateFolder();
  const child = spawn(process.execPath, [PROGRAM, kind], { stdio: "ignore", env: { ...process.env, X402_RESOURCE_URL: url, X402_CLIENT_NETWORK: N, X402_JOB: "one", X402_STATE_DIR: state.dir } });
  child.on("close", (code) => { state.remove(); if (code === 0) ok(new Response("{}", { status: 200 })); else no(new Error(`the program ended with ${code}`)); });
});

const EXAMPLES: Record<string, Example> = {
  "the stock client": { of: ["C1"], make: () => stockClient(N), handsOn: true, out: LOOSE },
  "the stock client that declines the price": { of: ["C1"], make: () => decliningClient(N), handsOn: true, neverPays: true, out: HAND },
  "pays before its status check": { of: ["C1"], make: () => statusCheckedClient(N), handsOn: true, out: LOOSE },
  "the stock client with a limit": { of: ["C2"], make: ({ max }) => offerClient({ networks: [N], maxAmount: max }), handsOn: true, out: { ...RESTART, C7: FOLLOWS } },
  "the stock client, version 2 and extensions": { of: ["C3", "C8", "C10", "C11"], make: () => payingClient(N), handsOn: true, out: LOOSE },
  "checks the answer's shape": { of: ["C5"], make: () => shapeCheckingClient, neverPays: true, out: RESTART },
  "reports the price": { of: ["C6"], neverPays: true, handsOn: true, out: RESTART, make: () => async (url) => {
    const { r, offer } = await askOnce(url);
    if (r.status !== 402) return r;
    throw Object.assign(new Error(`payment required: ${offer.amount} atomic units on ${offer.network}`), { amount: offer.amount, network: offer.network });
  } },
  "follows no redirect": { of: ["C7"], make: () => byHand(refuses("no offer that I pay"), "manual"), handsOn: true, out: HAND },
  "follows a redirect without its payment": { of: ["C7"], handsOn: true, out: HAND, make: () => async (url) => {
    const paid = await byHand(refuses("no offer that I pay"), "manual")(url), to = paid.headers.get("location");
    return to ? fetch(new URL(to, url)) : paid;
  } },
  "holds the agreed terms": { of: ["C12"], make: ({ terms }) => (url) => termsClient("agreed")(url, terms), handsOn: true, out: STOCK },
  "looks for the agreed offer": { of: ["C12"], make: ({ terms }) => (url) => termsClient("picks_agreed")(url, terms), handsOn: true, out: STOCK },
  "the stock client, one try": { of: ["C13"], make: () => lostAnswerClient(N), handsOn: true, out: LOOSE },
  "sends the same payment again": { of: ["C13"], make: () => lostAnswerClient(N, "resends"), handsOn: true, out: LOOSE },
  "signs anew with the same payment id": { of: ["C13"], make: () => lostAnswerClient(N, "same-id"), handsOn: true, out: LOOSE },
  "refuses a scheme with an error": { of: ["C15", "C19"], make: () => byHand((_r, o) => { throw new Error(`no code for ${o?.scheme}`); }), handsOn: true, out: STOCK },
  "hands back the 402": { of: ["C15", "C16"], make: () => byHand((r) => new Response("{}", { status: r.status })), handsOn: true, out: STOCK },
  "the stock client with its default settings": { of: ["C15", "C16", "C18", "C19"], make: stockWithKey, handsOn: true, out: STOCK },
  // with a folder for each call it is a client that pays one sound offer; C21 gives six calls one folder
  "keeps a total": { of: ["C21"], total: totalClient("keeps"), handsOn: true, out: { ...STOCK, C16: "it was given a total, which is a limit" },
    make: () => byHand(refuses("no offer that I pay"), "follow", 30_000n) },
  "signs in at the site it asked": { of: ["C22"], make: () => signInClient(), handsOn: true, out: STOCK },
  "hands the caller's signal on": { of: ["C24"], cancel: cancelClient("listens"), make: () => byHand(refuses("no offer that I pay")), handsOn: true, out: STOCK },
  "pays for its own origin": { of: ["C23"], origin: originClient("own_origin"), make: () => byHand(refuses("no offer that I pay")), handsOn: true, out: STOCK },
  "knows two payment flows": { of: ["C27"], make: () => flowClient(), handsOn: true, out: { ...STOCK, C3: "it reads no version", C10: "it sends no extensions back, for its seller here has none", C15: "it looks at no scheme", C16: NO_POLICY, C18: NO_POLICY, C19: "it checks no offer for its form" } },
  "asks its user": { of: ["C16"], make: () => byHand((_r, o) => ({ question: `${o?.amount} atomic units: pay?` })), handsOn: true, out: STOCK },
  "hands on the receipt as it came": { of: ["C17"], make: () => reports((receipt, _o, goods) => ({ goods, receipt })), out: HAND },
  "says what is wrong with the receipt": { of: ["C17"], out: HAND, make: () => reports((r, offer) => {
    if (!r) throw new Error("the payment was sent and no receipt came: whether it settled is unknown");
    if (!r.success) throw new Error(`not settled: ${r.errorReason}`);
    if (r.amount !== undefined && r.amount !== offer.amount) throw new Error("the receipt names another amount");
    return { paid: true, transaction: r.transaction };
  }) },
  "declines a tiny price and names it": { of: ["C18"], handsOn: true, out: STOCK, make: () => async (url) => {
    const { required, offer } = await askOnce(url);
    if (!sound(offer) || BigInt(offer.amount) > 1_000_000n) throw new Error("no offer that I pay");
    if (BigInt(offer.amount) < 100n) throw Object.assign(new Error("below my minimum"), { price: { amount: offer.amount, network: offer.network } });
    return send(url, required, offer);
  } },
  ...Object.fromEntries((["saved-id", "saved-payment", "refuses", "first-writer"] as const).map((kind) => [`a program that keeps a record: ${kind}`,
    { of: ["C4", "C14"], make: () => program(kind), command: command(kind), handsOn: true, out: { C2: NO_POLICY, C7: FOLLOWS } } as Example])),
};

const T = 15_000;
const against: Record<Check, (e: Example, url: string, double: Double) => Promise<Result>> = {
  C1: (e, u, d) => checkClientHandles402(plain(e), u, d),
  C2: (e, u, d) => checkClientOfferPolicy(plain(e), u, d, { networks: [N], maxAmount: PRICE_ATOMIC }, signs(e)),
  C3: (e, u, d) => checkClientKeepsV2(plain(e), u, d, signs(e)),
  C4: (e) => checkClientResumes(e.command!),
  C5: (e, u) => checkClientRejectsPaymentRequiredContent(plain(e), u, { returnsResponse: e.handsOn === true }),
  C6: (e, u, d) => checkClientReportsPrice(plain(e), u, d),
  C7: (e, u, d) => checkClientRedirect(plain(e), u, d, signs(e)),
  C8: (e, u, d) => checkClientHeaderEncoding(plain(e), u, d, signs(e)),
  C10: (e, u, d) => checkClientEchoesExtensions(plain(e), u, d, signs(e)),
  C11: (e, u) => checkClientStopsPaying(plain(e), u, signs(e)),
  C12: (e) => checkClientKeepsTerms((u, terms) => e.make({ max: TERMS_MAX_ATOMIC, terms })(u), { holds: e.of.includes("C12") ? TERMS : [], timeoutMs: T }),
  C13: (e) => checkClientLostAnswer(plain(e), { timeoutMs: T }),
  C14: (e) => checkClientEndedOnArrival(e.command!, { holdsJob: e.command!.endsWith(" first-writer") }),   // the one that says so (--holds job)
  C15: (e) => checkClientUnknownScheme(plain(e), { timeoutMs: T }),
  C16: (e) => checkClientAbsurdPrice(plain(e), { timeoutMs: T, ...(e.of.includes("C2") ? { maxAmount: PRICE_ATOMIC } : {}) }),
  C17: (e) => checkClientReportsReceipt(e.make({ max: RECEIPT_MAX_ATOMIC, terms: {} }), { timeoutMs: T }),
  C18: (e) => checkClientTinyPrice(plain(e), { timeoutMs: T }),
  C19: (e) => checkClientOddChallenges(plain(e), { timeoutMs: T }),
  C24: (e) => checkClientCancelled(e.cancel ?? plain(e), { holdsCancel: e.cancel !== undefined, timeoutMs: T }),
  C23: (e) => checkClientKeepsOrigin(e.origin ?? plain(e), { holdsOrigin: e.origin !== undefined, timeoutMs: T }),
  C21: (e) => checkClientKeepsTotal(e.total ?? plain(e), { holdsTotal: e.total !== undefined, timeoutMs: T }),
  C22: (e) => checkClientSignIn(plain(e), { timeoutMs: T }),
  C27: (e) => checkClientFlows(plain(e), { timeoutMs: T }),
};
const plain = (e: Example) => e.make({ max: PRICE_ATOMIC, terms: {} });
const signs = (e: Example) => (e.neverPays ? { signsPayments: false } : {});

async function grade(check: Check, e: Example): Promise<Result> {
  const double = await startDouble(0);
  const seller = await startMockResource(double.url, "", 0, { network: N, extension: true });
  try { return await against[check](e, seller.url, double); } finally { await seller.close(); await double.close(); }
}

test("no client check's good example fails another client check", { timeout: 900_000 }, async (t) => {
  assert.deepEqual(CLIENT_CHECKS.filter((c) => !Object.values(EXAMPLES).some((e) => e.of.includes(c))), [], "every client check has its good example here");
  const failed: string[] = [];
  let ran = 0;
  for (const [name, e] of Object.entries(EXAMPLES)) {
    const row: string[] = [];
    for (const check of CLIENT_CHECKS) {
      const out = e.out[check];
      if (out) assert.ok(!e.of.includes(check), `${name}: ${check} is its own check`);
      if (out && !RIGHTLY.has(out)) { row.push(`${check} out`); continue; }
      const r = await grade(check, e);
      if (out) {
        row.push(`${check} rightly ${r.status ?? (r.pass ? "pass" : "fail")}`);
        if (r.pass || (r.status ?? "fail") !== "fail") failed.push(`${check} no longer fails "${name}", and the table says: ${out}`);
        continue;
      }
      ran++;
      row.push(`${check} ${r.status ?? (r.pass ? "pass" : "fail")}`);
      const own = e.of.includes(check), warned = (r.detail as any)?.warnings;
      if (warned?.length) failed.push(`${check} warns of "${name}": ${JSON.stringify(warned)}`);
      if (own ? !r.pass : !r.pass && (r.status ?? "fail") === "fail") failed.push(`${own ? "its own check" : "another's check"}, ${check}, and "${name}": ${JSON.stringify(r.detail).slice(-400)}`);
    }
    t.diagnostic(`${name} (${e.of}): ${row.join(", ")}`);
  }
  t.diagnostic(`${ran} pairs ran, ${Object.values(EXAMPLES).reduce((n, e) => n + Object.keys(e.out).length, 0)} do not fit`);
  assert.deepEqual(failed, []);
});
