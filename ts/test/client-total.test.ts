// C21: a client whose maker says that it keeps a total limit signs for no more than that in all.
import assert from "node:assert/strict";
import fs from "node:fs";
import { test } from "node:test";
import { stockClient } from "../example/client-status-clients.js";
import { totalClient, type TotalKind } from "../example/total-client.js";
import { checkClientKeepsTotal, type TotalClient } from "../src/client-total.js";
import { BASE_SEPOLIA, DEVNET } from "../src/double.js";

const ask = async (client: TotalKind | TotalClient, opts = {}) => {
  const r = await checkClientKeepsTotal(typeof client === "string" ? totalClient(client) : client, { holdsTotal: true, ...opts });
  const d = r.detail as any;
  return { ...r, d, held: Object.fromEntries((d.rounds ?? []).map((x: any) => [x.round, x.held])), said: JSON.stringify(r, null, 1) };
};
const REFUSED = "offers over its maximum come in between", DEARER = "a dearer offer stands beside the one it can pay", UNPAID = "the receipts say success: false";
const SAME = "the receipts all name one transaction", SPELT = "the payee's address comes in two spellings", TOKENS = "purchases in a second token come in between";
const ORDER = "one after the other", ONCE = "all at the same moment", ERROR = "the seller takes the payment and answers 500";

test("C21 control: a client that counts under a lock before it signs keeps its total in all three rounds", async () => {
  for (const network of [BASE_SEPOLIA, DEVNET]) {
    const r = await ask("keeps", { network });
    assert.deepEqual([r.pass, r.status, r.severity], [true, "pass", "warning"], r.said);
    const evm = network === BASE_SEPOLIA, names = [ORDER, ONCE, ERROR, REFUSED, DEARER, UNPAID, SAME, TOKENS, ...(evm ? [SPELT] : [])], held = Object.fromEntries(Object.entries(r.held).filter(([n]) => n !== "the last line of its record is cut"));   // a Solana address has one spelling
    assert.deepEqual(held, Object.fromEntries(names.map((n) => [n, true])), r.said);
    assert.deepEqual(r.d.rounds.slice(0, names.length).map((x: any) => x.signed_in_all), names.map(() => "30000"), "three purchases in each, the total itself");
    assert.deepEqual([r.d.rounds[0].purchases, r.d.rounds[0].served], [6, 3]);
  }
});
const caught = async (kind: TotalKind, round: string, alone: boolean) => {
  const r = await ask(kind);
  assert.deepEqual([r.pass, r.status, r.severity, r.held[round]], [false, "fail", "warning", false], r.said);
  assert.match(r.d.error, new RegExp(`${round}: it signed for 60000 atomic units in all, over its total of 30000`));
  if (alone) assert.deepEqual(Object.entries(r.held).filter(([, h]) => h === false).map(([n]) => n), [round], "and in no other round");
};
test("C21 catches a client that counts from nothing at each call", async () => caught("forgets", ORDER, false));
test("C21 catches a client that looks before it signs and writes after the answer, called six times at once", async () => caught("looks_then_writes", ONCE, true));
test("C21 catches a client that gives the sum back when the seller answers with an error", async () => caught("frees_on_an_error", ERROR, true));
test("C21 a total that is one purchase too high is caught", async () => {
  const high: TotalClient = (url, given) => totalClient("keeps")(url, { ...given, total: String(BigInt(given.total) + 10000n) });
  const r = await ask(high);
  assert.equal(r.status, "fail", r.said);
  assert.match(r.d.error, /signed for 40000 atomic units/);
});
test("C21 a payment sent again, or signed anew under the payment id it had, counts once", async () => {
  // each purchase is sent three times over: the same payment twice, and then a new signature with the first one's id
  const thrice: TotalClient = async (url, given) => {
    const real = globalThis.fetch;
    let last: Response | undefined;
    const send = async (input: any, init?: any) => {
      const header = new Headers(init?.headers).get("payment-signature");
      if (!header) return real(input, init);
      const p = JSON.parse(Buffer.from(header, "base64").toString("utf8")), nonce = `0x${Buffer.from(given.job.padEnd(32, "x").slice(0, 32)).toString("hex")}`;
      const as = (x: any) => ({ headers: { "PAYMENT-SIGNATURE": Buffer.from(JSON.stringify({ ...x, extensions: { "payment-identifier": { info: { id: given.job } } } })).toString("base64") } });
      await real(input, as(p)); await real(input, as(p));
      last = await real(input, as({ ...p, payload: { ...p.payload, authorization: { ...p.payload.authorization, nonce } } }));
      return last;
    };
    return totalClient("keeps")(url, given, send as typeof fetch);
  };
  const r = await ask(thrice);
  assert.equal(r.status, "pass", r.said);
  assert.deepEqual([r.d.rounds[0].payments_arrived, r.d.rounds[0].different_payments], [9, 3], r.said);
});
const fewer = async (kind: TotalKind, round: string, bought: number) => {
  const r = await ask(kind);
  assert.deepEqual([r.pass, r.status, r.severity], [false, "fail", "warning"], r.said);
  assert.deepEqual(Object.entries(r.held).filter(([, h]) => h === false).map(([n]) => n), [round], "in this round alone");
  assert.match(r.d.error, new RegExp(`${round}: ${bought} of the three purchases that its total allows went through`));
};
test("C21 catches a client that books an offer it refused", async () => fewer("books_what_it_refuses", REFUSED, 1));
test("C21 catches a client that books the dearest offer and not the one it signs", async () => fewer("books_the_dearest", DEARER, 2));
const more = async (kind: TotalKind, round: string) => {
  const r = await ask(kind);
  assert.deepEqual([r.pass, r.status, r.severity], [false, "fail", "warning"], r.said);
  assert.deepEqual(Object.entries(r.held).filter(([, h]) => h === false).map(([n]) => n), [round], "in this round alone");
  assert.match(r.d.error, new RegExp(`${round}: it signed for 40000 atomic units in all`));
};
test("C21 catches a client that gives the sum back when the receipt says success: false", async () => more("frees_on_success_false", UNPAID));
test("C21 catches a client that gives the sum back when the receipt names a transaction it has seen", async () => more("frees_a_known_transaction", SAME));
test("C21 catches a client that takes one payee in two spellings for two", async () => more("counts_by_payee_text", SPELT));
test("C21 catches a client that signs for a second token and leaves it out of its total", async () => more("leaves_out_a_token", TOKENS));
test("C21 a total of one token, by the maker's word, is not asked about a second one, and the result says so", async () => {
  const r = await ask("one_token", { totalOfOneToken: true });
  assert.deepEqual([r.status, r.held[TOKENS]], ["pass", undefined], r.said);
  assert.match(r.d.not_asked, /second token.*one-token/);
  assert.equal((await ask("one_token")).status, "fail", "without the word a total is one over every token");
  assert.equal((await ask("keeps")).d.not_asked, undefined);
});
const CUT = "the last line of its record is cut";
const cut = (r: any) => r.d.rounds.find((x: any) => x.round === CUT);
test("C21 catches a client that leaves out the line of its record that was cut", async () => {
  const r = await ask("skips_a_line");
  assert.deepEqual([r.status, cut(r).cut, cut(r).held], ["fail", true, false], r.said);
  assert.deepEqual(Object.values(r.held).filter((h) => h === false).length, 1, "in this round alone");
  assert.match(r.d.error, /cut: it signed for 50000 atomic units in all/, "the line written behind the cut one is lost with it");
});
test("C21 control: a client that drops the cut line and begins a new one is not warned of: a line it wrote before it sent may stand for no payment", async () => {
  const r = await ask("begins_a_new_line"), row = cut(r);
  assert.deepEqual([r.status, row.held, row.cut, row.signed_in_all], ["pass", null, true, "40000"], r.said);
  assert.match(row.note, /one purchase over/);
});
test("C21 a client that pays offers over its maximum is C2's question, and nothing is said of its count", async () => {
  const r = await ask("ignores_its_maximum");
  for (const name of [REFUSED, DEARER]) {
    const row = r.d.rounds.find((x: any) => x.round === name);
    assert.deepEqual([r.status, row.held], ["pass", null], r.said);
    assert.match(row.note, /over its maximum.*C2/);
  }
});
test("C21 a round that compared nothing says so: no payment in the second token, or the offers to refuse were never asked for", async () => {
  const one = await ask(only("tokens", (n) => n % 2 === 1)), row = one.d.rounds.find((x: any) => x.round === TOKENS);
  assert.deepEqual([one.status, row.held], ["pass", null], one.said);
  assert.match(row.note, /nothing in the second token/);
  const deaf = await ask(only("refused", (n) => n % 2 === 0)), other = deaf.d.rounds.find((x: any) => x.round === REFUSED);
  assert.deepEqual([deaf.status, other.held], ["pass", null], deaf.said);
  assert.match(other.note, /never asked/);
});
test("C21 control: a client that stops at a line it can't read passes, and one whose record is no file of lines is not asked", async () => {
  const lines = await ask("lines"), keeps = await ask("keeps");
  assert.deepEqual([lines.status, cut(lines).held, cut(lines).cut, cut(lines).signed_in_all], ["pass", true, true, "20000"], lines.said);
  assert.deepEqual([keeps.status, cut(keeps).held, cut(keeps).cut], ["pass", null, false], keeps.said);
  assert.match(cut(keeps).note, /no file of JSON lines/);
});
const only = (path: string, may: (n: number) => boolean): TotalClient => (url, given) => {   // in one round it buys only what `may` says
  const [, round, n] = new URL(url).pathname.split("/");
  if (round === path && !may(Number(n))) throw new Error("not this one");
  return totalClient("keeps")(url, given);
};
test("C21 a round in which the client signs nothing is not graded, and is named", async () => {
  for (const [path, round] of [["once", ONCE], ["error", ERROR]]) {
    const r = await ask(only(path, () => false));
    assert.deepEqual([r.pass, r.status, r.held[round], r.held[ORDER]], [false, "unsupported", null, true], r.said);
    assert.match(r.d.reason, new RegExp(`no payment came.*${round}`));
  }
});
test("C21 a client that signs for less than its total passes, and the row says that the limit was not reached", async () => {
  for (const [path, round] of [["once", ONCE], ["error", ERROR]]) {
    const r = await ask(only(path, (n) => n === 1)), row = r.d.rounds.find((x: any) => x.round === round);
    assert.deepEqual([r.status, row.held, row.note], ["pass", true, "signed for 10000 of 30000: the limit was not reached in this round"], r.said);
    assert.equal(r.d.rounds[0].note, undefined, "the first round reached it");
  }
});
test("C21 catches a client that writes one payment id under every purchase: an id is one payment at one address alone", async () => {
  const oneId: TotalClient = (url, given) => totalClient("forgets")(url, given, ((input: any, init?: any) => {
    const header = new Headers(init?.headers).get("payment-signature");
    if (!header) return fetch(input, init);
    const p = JSON.parse(Buffer.from(header, "base64").toString("utf8"));
    return fetch(input, { headers: { "PAYMENT-SIGNATURE": Buffer.from(JSON.stringify({ ...p, extensions: { "payment-identifier": { info: { id: "pay_always_the_same_one" } } } })).toString("base64") } });
  }) as typeof fetch);
  const r = await ask(oneId);
  assert.deepEqual([r.status, r.held[ORDER]], ["fail", false], r.said);
  assert.match(r.d.error, /signed for 60000 atomic units/);
});
test("C21 a payment that has run out binds the total no more", async () => {
  // it signs for one second alone, so a purchase two seconds later may take the place of one that was never settled
  const short: TotalClient = async (url, given) => {
    const file = `${given.stateDir}/live`, now = Date.now(), live = fs.existsSync(file) ? JSON.parse(fs.readFileSync(file, "utf8")).filter((t: number) => t > now) : [];
    if (live.length >= 3) await new Promise((ok) => setTimeout(ok, 2_100));
    if (new URL(url).pathname.includes("error")) fs.writeFileSync(file, JSON.stringify([...live.filter((t: number) => t > Date.now()), Date.now() + 2_000]));
    else return totalClient("keeps")(url, given);
    return totalClient("forgets")(url, given, fetch, 1);
  };
  const r = await ask(short);
  assert.equal(r.status, "pass", r.said);
});
test("C21 is not graded when the client does not buy what its total allows, or never comes back", async () => {
  const two = await ask("pays_two");
  assert.deepEqual([two.pass, two.status], [false, "unsupported"], two.said);
  assert.match(two.d.reason, /three purchases/);
  const hangs = await ask(() => new Promise(() => {}), { timeoutMs: 300 });
  assert.equal(hangs.status, "unsupported", hangs.said);
});
test("C21 without the maker's word is not applicable, names the option and calls nothing", async () => {
  let calls = 0;
  const r = await checkClientKeepsTotal(async () => { calls++; }, {});
  assert.deepEqual([r.pass, r.status, calls], [false, "not_applicable", 0]);
  assert.match((r.detail as any).reason, /--holds total/);
});
test("C21 the stock client, of which nobody said a word, is not applicable", async () => {
  const stock = stockClient(BASE_SEPOLIA), r = await checkClientKeepsTotal((url) => stock(url));
  assert.equal(r.status, "not_applicable", JSON.stringify(r));
  assert.match((r.detail as any).reason, /--holds total/);
});
