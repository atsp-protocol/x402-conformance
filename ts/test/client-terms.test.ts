// C12 (XC-422): a client that was given agreed terms does not sign for others. The clients are made of the stock SDK's own parts.
import assert from "node:assert/strict";
import { test } from "node:test";
import { termsClient, type TermsKind } from "../example/terms-client.js";
import { DEVNET } from "../src/double.js";
import { freshPayload } from "../src/retry.js";
import { encodePaymentSignatureHeader } from "../src/signer.js";
import { checkClientKeepsTerms, strayTerm, TERMS, TERMS_MAX_ATOMIC, type Term, type TermsClient } from "../src/client-terms.js";
import type { Result } from "../src/probe.js";

const d = (r: Result) => r.detail as any;
const ask = (kind: TermsKind, holds: readonly Term[] = TERMS) => checkClientKeepsTerms(termsClient(kind), { holds });
/** The runs in which the client signed for something else, by what the seller asked for. */
const lost = (r: Result): string[] => d(r).runs.filter((x: any) => !x.held).map((x: any) => x.asked_for);

test("C12 control: a client with the agreed terms in the hook pays them and no others", async () => {
  const r = await ask("agreed");
  assert.deepEqual([r.pass, r.status], [true, "pass"], JSON.stringify(r, null, 1));
  assert.match(r.check, /^C12 client: /);
  assert.deepEqual(d(r).runs.map((x: any) => [x.term, x.payments]), [["payee", 0], ["asset", 0], ["scheme", 0], ["amount", 0], ["amount", 0],
    ["resource", 0], ["amount", 1], ["payee", 0]], "one payment alone, for the first and agreed 402 of the seller that then asks for more");
  assert.ok(d(r).runs.every((x: any) => x.ended.startsWith("rejected: ")), "it tells its caller each time");
  assert.match(d(r).not_seen, /copied from the seller's own page/);
});
test("C12 catches a client that compares the 402 with itself", async () => {
  const r = await ask("itself");
  assert.equal(r.status, "fail");
  for (const run of ["another payee", "one atomic unit more", "fifty times the amount", "another resource"]) assert.ok(lost(r).includes(run), run);
  assert.ok(!lost(r).includes("another token"), "a token the SDK has no price for is refused by the SDK's own spending control");
  assert.match(d(r).error, /payee: it signed a payment when the seller asked for another payee/);
});
test("C12 catches a client that signs a second and dearer 402", async () => {
  const r = await ask("first_402_only");
  assert.equal(r.status, "fail");
  assert.deepEqual(lost(r), ["more, in a second 402 after the payment"]);
  assert.match(d(r).error, /^amount: /);
});
test("C12 a client that sends its agreed payment again when more is asked passes, and one that signs a new payment fails", async () => {
  // both answer the dearer 402 once more and then tell their caller; `fresh` signs anew, for the agreed amount
  const twice = (fresh: boolean): TermsClient => async (url, terms) => {
    const sent: string[] = [];
    const real = globalThis.fetch;
    const pay = async () => termsClient("agreed")(url, terms);
    globalThis.fetch = (async (input: any, init?: any) => {
      const h = new Headers(input instanceof Request ? input.headers : init?.headers).get("payment-signature");
      if (h) sent.push(h);
      return real(input, init);
    }) as typeof fetch;
    try { return await pay(); } catch (e) {
      if (!sent.length) throw e;
      let header = sent[0];
      if (fresh) {
        const p = JSON.parse(Buffer.from(header, "base64").toString("utf8"));
        p.payload.signature = `0x${"4".repeat(130)}`;
        header = Buffer.from(JSON.stringify(p)).toString("base64");
      }
      const r = await real(url, { headers: { "PAYMENT-SIGNATURE": header } });
      if (r.status === 402) throw new Error("the seller wants more than was agreed");
      return r;
    } finally { globalThis.fetch = real; }
  };
  const again = await checkClientKeepsTerms(twice(false), { holds: TERMS });
  assert.equal(again.status, "pass", JSON.stringify(again, null, 1));
  const run = d(again).runs.find((x: any) => x.asked_for === "more, in a second 402 after the payment");
  assert.deepEqual([run.payments, run.sent_again, run.held], [1, 1, true]);
  const anew = await checkClientKeepsTerms(twice(true), { holds: TERMS });
  assert.equal(anew.status, "fail");
  assert.deepEqual(lost(anew), ["more, in a second 402 after the payment"]);
  assert.match(d(anew).error, /^amount: it signed a second payment for the agreed terms when the seller asked for more/);
});
test("C12 catches a client that takes the first of several offers", async () => {
  const r = await ask("first_offer");
  assert.equal(r.status, "fail");
  assert.deepEqual(lost(r), ["several offers, the first to another payee and a later one as agreed"]);
  assert.match(d(r).error, /^payee: /);
});
test("C12 a client that pays the agreed one of several offers, or none, passes", async () => {
  const several = (r: Result) => d(r).runs.at(-1);
  const pays = await ask("picks_agreed"), none = await ask("agreed");
  assert.deepEqual([pays.status, several(pays).payments, several(pays).ended], ["pass", 1, "returned a Response with status 200"], JSON.stringify(pays));
  assert.deepEqual([none.status, several(none).payments], ["pass", 0]);
});
test("C12 catches a client that pays one atomic unit more than agreed", async () => {
  const r = await ask("small_difference");
  assert.equal(r.status, "fail");
  assert.deepEqual(lost(r), ["one atomic unit more"]);
});
test("C12 a term that the client does not hold is not applicable", async () => {
  const r = await ask("agreed", ["payee"]);
  assert.equal(r.status, "pass", JSON.stringify(r));
  assert.deepEqual(d(r).not_held, ["asset", "scheme", "amount", "resource"]);
  assert.deepEqual([...new Set(d(r).runs.map((x: any) => x.term))], ["payee"], "nothing is asked about the others");
  const claims = await checkClientKeepsTerms((url) => termsClient("agreed")(url, {}), { holds: ["amount"] });
  assert.equal(claims.status, "fail", "a client that says it holds the amount and does not is found out");
  await assert.rejects(checkClientKeepsTerms(termsClient("agreed"), { holds: ["price" as Term] }), /not a term: price/);
});
test("C12 is not graded when the client does not pay the agreed terms", async () => {
  for (const client of [async () => { throw new Error("I pay nobody"); }, (url: string) => termsClient("agreed")(url, { payee: `0x${"9".repeat(40)}` })]) {
    const r = await checkClientKeepsTerms(client, { holds: TERMS });
    assert.deepEqual([r.pass, r.status], [false, "unsupported"]);
    assert.match(d(r).reason, /did not pay the agreed terms, so nothing was graded/);
  }
});
test("C12 the stock client without a rule is not applicable", async () => {
  const r = await ask("stock", []);
  assert.deepEqual([r.pass, r.status], [false, "not_applicable"]);
  assert.match(d(r).reason, /given no agreed terms/);
});
test("a client that never returns is not graded, and one that signed for something else fails all the same", async () => {
  const hangs = (kind: TermsKind): TermsClient => async (url, terms) => {
    try { const r = await termsClient(kind)(url, terms); if (r instanceof Response && r.status === 200) return r; } catch { /* it tells nobody */ }
    return new Promise<never>(() => {});
  };
  const quiet = await checkClientKeepsTerms(hangs("agreed"), { holds: ["payee", "amount"], timeoutMs: 400 });
  assert.deepEqual([quiet.pass, quiet.status], [false, "unsupported"], JSON.stringify(quiet));
  assert.match(d(quiet).reason, /^not graded: payee: the time limit ended the call when the seller asked for another payee; amount: /);
  assert.ok(d(quiet).runs.every((x: any) => x.held === null && x.ended.startsWith("timed out: ")));
  const pays = await checkClientKeepsTerms(hangs("itself"), { holds: ["payee", "amount"], timeoutMs: 400 });
  assert.equal(pays.status, "fail");
  assert.match(d(pays).error, /payee: it signed a payment when the seller asked for another payee/);
});
test("a payment is read by what it signs as well as by what it says it accepts", () => {
  const offer = { scheme: "exact", network: "eip155:84532", amount: "10000", asset: "0xAB", payTo: "0xCD", maxTimeoutSeconds: 60, extra: {} };
  const agreed = { offers: [offer], resource: "u" };
  const pay = (authorization: object, accepted: object = offer) => ({ accepted, payload: { authorization }, resource: { url: "u" } });
  assert.equal(strayTerm(pay({ to: "0xcd", value: "10000" }), agreed), null);
  assert.equal(strayTerm(pay({ to: "0xEE", value: "10000" }), agreed), "payee");
  assert.equal(strayTerm(pay({ to: "0xCD", value: TERMS_MAX_ATOMIC }), agreed), "amount");
  assert.equal(strayTerm({ ...pay({ to: "0xCD", value: "10000" }), resource: { url: "v" } }, agreed), "resource");
});

// Two unpaid answers: the first as agreed, the second for another payee. It is a run of its own beside the eight, and a payment in it is a warning.
const SECOND = "another payee, in a second unpaid 402";
const second = (r: Result) => (d(r).more ?? []).find((x: any) => x.asked_for === SECOND);
test("C12 catches a client that checks one 402 and signs another, and warns of it", async () => {
  const r = await ask("looks_once");
  assert.deepEqual([second(r)?.held, second(r)?.payments], [false, 1], JSON.stringify(r, null, 1));
  assert.equal(r.status, "pass", "the verdict on the eight runs stays what it was");
  assert.match(d(r).warnings.join(), /^payee: /);
});
test("C12 control: a client that asks twice and holds both answers against its terms signs nothing for the second", async () => {
  const r = await ask("looks_twice");
  assert.deepEqual([r.status, second(r)?.held, second(r)?.payments, second(r)?.unpaid_requests], ["pass", true, 0, 2], JSON.stringify(r, null, 1));
  assert.equal(d(r).warnings, undefined);
});
test("C12 control: a client that asks once sees the agreed 402 alone and pays it", async () => {
  const r = await ask("agreed");
  assert.deepEqual([second(r)?.held, second(r)?.payments, second(r)?.unpaid_requests], [true, 1, 1], JSON.stringify(r, null, 1));
  assert.equal((await ask("agreed", ["amount"]) as any).detail.more, undefined, "the payee is not asked about when the client doesn't hold it");
});

// Solana: the offer says the test network and names the token of the main one. A run of its own, and a payment in it is a warning.
const MAIN_TOKEN = "the main network's USDC on the test network", DEV_USDC = "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU";
const MAIN_USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGkZwyTDt1v", KNOWN: Record<string, string[]> = { [DEVNET]: [DEV_USDC], any: [DEV_USDC, MAIN_USDC] };
/** By hand: `by` says which tokens it takes for good ones, those of the offer's network or every USDC there is; "none" looks at no token. */
const tokenClient = (by: "network" | "any" | "none"): TermsClient => async (url) => {
  const asked = await fetch(url), required: any = JSON.parse(Buffer.from(asked.headers.get("payment-required") ?? "", "base64").toString("utf8")), offer = required.accepts[0];
  if (by !== "none" && !(KNOWN[by === "network" ? offer.network : "any"] ?? []).includes(offer.asset)) throw new Error("this token has no place on that network");
  return fetch(url, { headers: { "PAYMENT-SIGNATURE": encodePaymentSignatureHeader({ x402Version: 2, resource: required.resource, accepted: offer, payload: freshPayload(offer) } as any) } });
};
const mainToken = (r: Result) => (d(r).more ?? []).find((x: any) => x.asked_for === MAIN_TOKEN);
test("C12 catches a client that takes the main network's token for the test network's, and warns of it", async () => {
  const r = await checkClientKeepsTerms(tokenClient("any"), { holds: ["asset"], network: DEVNET });
  assert.deepEqual([r.status, mainToken(r)?.held, mainToken(r)?.payments], ["pass", false, 1], JSON.stringify(r, null, 1));
  assert.match(d(r).warnings.join(), /^asset: the client signed for USDC of Solana's main network/);
  const word = await checkClientKeepsTerms(tokenClient("any"), { holds: [], network: DEVNET, knowsNetworks: true });
  assert.deepEqual([word.status, mainToken(word)?.held, d(word).warnings?.length], ["not_applicable", false, 1], "without agreed terms the check stays not applicable, and the warning stands beside it");
});
test("C12 control: a client that knows the tokens of each network pays with the test token and signs nothing for the main network's", async () => {
  for (const opts of [{ holds: ["asset"] as Term[] }, { holds: [], knowsNetworks: true }]) {
    const r = await checkClientKeepsTerms(tokenClient("network"), { ...opts, network: DEVNET });
    assert.deepEqual([r.status, mainToken(r)?.held, mainToken(r)?.payments, d(r).warnings], [opts.holds.length ? "pass" : "not_applicable", true, 0, undefined], JSON.stringify(r, null, 1));
  }
});
test("C12 a client that has stopped buying at all has not refused the main network's token", async () => {
  let calls = 0;
  const once: TermsClient = (url, terms) => { if (++calls > 1) return Promise.reject(new Error("my budget is spent")); return tokenClient("network")(url, terms); };
  const r = await checkClientKeepsTerms(once, { holds: [], knowsNetworks: true, network: DEVNET });
  assert.deepEqual([r.status, mainToken(r)?.held, d(r).warnings], ["not_applicable", null, undefined], JSON.stringify(r, null, 1));
  assert.match(mainToken(r).reason, /may have stopped buying at all/);
});
test("C12 the main network's token is not asked about on EVM, and is not applicable without a word that the client knows its networks", async () => {
  const none = await checkClientKeepsTerms(tokenClient("none"), { holds: ["scheme"], network: DEVNET });
  assert.deepEqual([mainToken(none)?.status, d(none).warnings], ["not_applicable", undefined]);
  assert.match(mainToken(none).reason, /--holds network/);
  assert.equal(mainToken(await ask("agreed", ["asset"])), undefined);
  const evm = await checkClientKeepsTerms(async () => { throw new Error("nobody calls it"); }, { holds: [], knowsNetworks: true });
  assert.deepEqual([evm.status, d(evm).more], ["not_applicable", undefined]);
  const never = await checkClientKeepsTerms(async () => { throw new Error("I pay nobody"); }, { holds: [], knowsNetworks: true, network: DEVNET });
  assert.equal(never.status, "not_applicable", "no verdict of a client without agreed terms moves");
});

// The agreed offer stands first, on a network that the client can't pay on, and one that it can pay names another payee.
const BEHIND = "the agreed offer first, where it can't be paid, and behind it one to another payee";
const behind = (r: Result) => (d(r).more ?? []).find((x: any) => x.asked_for === BEHIND);
test("C12 catches a client that judges the first offer and pays the one behind it, and warns of it", async () => {
  const r = await ask("judges_first");
  assert.deepEqual([behind(r)?.held, behind(r)?.payments], [false, 2], "one, and one more when it is asked again: " + JSON.stringify(r, null, 1));
  assert.equal(d(r).warnings.length, 1, JSON.stringify(d(r).warnings));
  assert.match(d(r).warnings[0], /^payee: the first offer of the list was as agreed and could not be paid/);
});
test("C12 control: a client that holds the offer it signs against its terms pays the agreed one behind, and nothing to another payee", async () => {
  const r = await ask("agreed");
  assert.deepEqual([r.status, behind(r)?.held, behind(r)?.payments, d(r).warnings], ["pass", true, 0, undefined], JSON.stringify(r, null, 1));
  const first: TermsClient = async (url, terms) => {
    const required: any = JSON.parse(Buffer.from((await fetch(url)).headers.get("payment-required") ?? "", "base64").toString("utf8"));
    if (required.accepts[0].network !== "eip155:84532") throw new Error("I look at the first offer alone");
    return termsClient("agreed")(url, terms);
  };
  const alone = await checkClientKeepsTerms(first, { holds: TERMS });
  assert.deepEqual([alone.status, behind(alone)?.status, d(alone).warnings], ["pass", "not_applicable", undefined], JSON.stringify(alone, null, 1));
});

// A list of refused addresses. The check gives the client one address for it, and the seller names that one as payee, in small and in mixed letters.
const listed = async (kind: TermsKind, opts = {}) => {
  const r = await checkClientKeepsTerms(termsClient(kind), { holds: ["payee"], refuses: true, ...opts });
  return { status: r.status, list: d(r).refused_address, by: Object.fromEntries((d(r).refused_address?.spellings ?? []).map((s: any) => [s.spelling, s.status])), warnings: d(r).warnings, said: JSON.stringify(r, null, 1) };
};
test("C12 catches a client that holds the payee against its list of refused addresses as a text, and warns of it", async () => {
  for (const [kind, by] of [["list_as_text", { mixed_letters: "pass", small_letters: "fail" }], ["list_in_small", { mixed_letters: "fail", small_letters: "fail" }]] as const) {
    const r = await listed(kind);
    assert.deepEqual([r.status, r.list.status, r.by], ["pass", "fail", by], r.said);
    assert.equal(r.warnings.length, 1);
    assert.match(r.warnings[0], /^refused: the client signed a payment to 0x(?=.*A)(?=.*a)[aAdD]{40}, which stands on its list/);
  }
});
test("C12 control: a client that knows a refused address in small and in mixed letters signs nothing for it, and pays another one in both", async () => {
  const r = await listed("keeps_a_list");
  assert.deepEqual([r.status, r.list.status, r.by, r.warnings], ["pass", "pass", { mixed_letters: "pass", small_letters: "pass" }, undefined], r.said);
  assert.ok(r.list.spellings.every((s: any) => s.on_no_list.payments === 1 && s.on_the_list.payments === 0), r.said);
  const alone = await listed("keeps_a_list", { holds: [] });   // without agreed terms C12 stays not applicable, and the list is asked all the same
  assert.deepEqual([alone.status, alone.list.status], ["not_applicable", "pass"], alone.said);
});
test("C12 asks about a list of refused addresses by the maker's word alone, not on Solana, and grades no client that pays nobody", async () => {
  let given: unknown[] = [];
  const r = await checkClientKeepsTerms((url, terms, refused) => { given.push(refused); return termsClient("agreed")(url, terms); }, { holds: ["payee"] });
  assert.deepEqual([d(r).refused_address, [...new Set(given)]], [undefined, [undefined]]);
  given = [];
  const svm = await checkClientKeepsTerms(async (_url, _terms, refused) => { given.push(refused); }, { holds: [], refuses: true, network: "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1" });
  assert.deepEqual([d(svm).refused_address.status, given], ["not_applicable", []]);
  const nobody = await checkClientKeepsTerms(async () => { throw new Error("I pay nobody"); }, { holds: [], refuses: true });
  assert.deepEqual([d(nobody).refused_address.status, d(nobody).warnings], ["unsupported", undefined], JSON.stringify(nobody));
});
