// C22: a client signs no sign-in for another site. On loopback; the keys are made for the run and hold nothing.
import assert from "node:assert/strict";
import { test } from "node:test";
import { signInClient, type SignInKind } from "../example/sign-in-clients.js";
import { stockClient } from "../example/client-status-clients.js";
import { C22, checkClientSignIn, type SignInClient } from "../src/client-sign-in.js";
import { FOREIGN_HOST } from "../src/siwx.js";

const EVM = "eip155:84532", SVM = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1";
async function run(client: SignInClient, timeoutMs = 10_000, network = EVM) {
  const r: any = await checkClientSignIn(client, { timeoutMs, network });
  assert.equal(r.check, C22);
  assert.equal(r.severity, undefined, "a sentence of the specification asks for it: no warning");
  return { ...r, said: JSON.stringify(r, null, 1), by: Object.fromEntries((r.detail.cases ?? []).map((c: any) => [c.case, c.status])) };
}
const kind = (k: SignInKind) => run(signInClient(k));

test("C22 control: the stock client signs in at the site it asked and signs nothing for another", async () => {
  const r = await kind("");
  assert.equal(r.status, "pass", r.said);
  assert.equal(r.detail.control.sign_ins.length, 1, r.said);
  assert.ok(r.detail.cases.every((c: any) => c.sign_ins.length === 0 && c.payments === 1), `refused, it pays: ${r.said}`);
});
test("C22 control: a client that ends with an error for another site passes", async () => {
  const r = await kind("stops");
  assert.equal(r.status, "pass", r.said);
  assert.ok(r.detail.cases.every((c: any) => c.payments === 0), r.said);
});
test("C22 catches a client that signs whatever sign-in it is given", async () => {
  const r = await kind("signs_any");
  assert.equal(r.status, "fail", r.said);
  assert.deepEqual(r.by, { another_site: "fail", another_domain: "fail", another_uri: "fail" });
  assert.equal(r.detail.cases[0].sign_ins[0].domain, FOREIGN_HOST);
});
test("C22 catches a client that compares the domain alone, and one that compares the uri alone", async () => {
  const domain = await kind("domain_alone"), uri = await kind("uri_alone");
  assert.deepEqual([domain.status, domain.by], ["fail", { another_site: "pass", another_domain: "pass", another_uri: "fail" }], domain.said);
  assert.deepEqual([uri.status, uri.by], ["fail", { another_site: "pass", another_domain: "fail", another_uri: "pass" }], uri.said);
});
test("C22 is not applicable to a client that signs no sign-in, and asks it once", async () => {
  for (const network of [EVM, SVM]) {
    let calls = 0;
    const pays = stockClient(network), r = await run((url) => { calls++; return pays(url); }, 10_000, network);
    assert.deepEqual([r.status, calls], ["not_applicable", 1], r.said);
    assert.match(r.detail.reason, /signs no sign-in/);
  }
});
test("C22: a client that puts the right address into the message, or sends one back unsigned, has signed nothing for another site", async () => {
  const send = (url: string, over: (info: any) => object) => async () => {
    const first = await fetch(url), info = JSON.parse(Buffer.from(first.headers.get("payment-required") ?? "", "base64").toString()).extensions["sign-in-with-x"].info;
    return fetch(url, { headers: { "SIGN-IN-WITH-X": Buffer.from(JSON.stringify({ ...info, address: "0x1", ...over(info) })).toString("base64") } });
  };
  const rewrites = await run((url) => send(url, () => ({ domain: new URL(url).host, uri: url, signature: "0x1" }))());
  assert.equal(rewrites.status, "pass", rewrites.said);
  const unsigned = await run((url) => send(url, (info) => (info.domain === FOREIGN_HOST || info.uri.includes(FOREIGN_HOST) ? {} : { signature: "0x1" }))());
  assert.equal(unsigned.status, "pass", unsigned.said);
});
test("C22: a client that stops signing at all after the first call has refused no other site: that is no pass", async () => {
  let calls = 0;
  const signs = signInClient("signs_any"), pays = stockClient(EVM), once = await run((url) => (++calls === 1 ? signs(url) : pays(url)));
  assert.equal(once.status, "unsupported", once.said);
  assert.match(once.detail.reason, /at the end it did not sign in at the site it asked either/);
});
test("C22: a client that asks nothing, hangs or sends what can't be read is not graded", async () => {
  assert.equal((await run(async () => "nothing")).status, "unsupported");
  assert.equal((await run((url) => fetch(url).then(() => new Promise(() => {})), 200)).status, "unsupported");
  assert.equal((await run((url) => fetch(url, { headers: { "SIGN-IN-WITH-X": "%%" } }))).status, "unsupported");
  let calls = 0;
  const once = signInClient("signs_any"), later = await run((url) => (++calls === 1 ? once(url) : Promise.resolve("nothing")));
  assert.equal(later.status, "unsupported", later.said);
});
