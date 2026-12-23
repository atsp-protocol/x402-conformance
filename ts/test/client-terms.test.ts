// C12 (XC-422): a client that was given agreed terms does not sign for others. The clients are made of the stock SDK's own parts.
import assert from "node:assert/strict";
import { test } from "node:test";
import { termsClient, type TermsKind } from "../example/terms-client.js";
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
