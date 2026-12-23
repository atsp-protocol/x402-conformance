// XC-399: the buyer's check of a stamp. Every key here is made in this process and dropped with it.
import { test } from "node:test";
import assert from "node:assert/strict";
import childProcess from "node:child_process";
import { generateKeyPairSync, sign, type KeyObject } from "node:crypto";
import dns from "node:dns";
import http from "node:http";
import https from "node:https";
import net from "node:net";
import { checkStamp, NOT_PROVEN, readKeys, STAMP_KEY, STAMP_SCHEMA, stampExtension, stampHook, stampKeys, type Stamp, type StampKeys } from "../src/stamp.js";

const NOW = new Date("2027-01-10T12:00:00Z");
const URL_ = "https://shop.example/v1/report";
const PAY_TO = "0x209693Bc6afc0C5328bA36FaF03C514EF312287C", OTHER = "0x34a2c31888db8b2EaE797Eb4F5EB4f89f09Ba801";
const BASE: Stamp = { schema: STAMP_SCHEMA, id: "st_1", target_origin: "https://shop.example", endpoint: "/v1/report", method: "GET",
  recipients: [{ network: "eip155:8453", payTo: PAY_TO }, { network: "solana:x", payTo: "So1Case" }], suite_version: "2.1.0",
  source_commit: "a".repeat(40), catalogue_sha256: "b".repeat(64), passed: ["P1", "P4"], not_applicable: ["P9"],
  settlement_status: "not_run", run_at: "2027-01-01T10:00:00Z", repository: "github.com/shop/api", run_sha256: "c".repeat(64),
  issued_at: "2027-01-02T10:00:00Z", expires_at: "2027-04-01T10:00:00Z" };

const pair = () => generateKeyPairSync("ed25519");
const ours = pair();
const keyFile = (k: KeyObject = ours.publicKey, more: object = {}): StampKeys => ({ schema: "x402-conformance.stamp-keys/1", withdrawn: [],
  keys: [{ kid: "k1", x: (k.export({ format: "jwk" }) as any).x, from: "2026-12-30T00:00:00Z", until: "2027-03-30T00:00:00Z", ...more }] });
const b64 = (v: unknown) => Buffer.from(typeof v === "string" ? v : JSON.stringify(v)).toString("base64url");
function jws(change: Partial<Stamp> | Record<string, unknown> = {}, header: unknown = { alg: "Ed25519", kid: "k1" }, key = ours.privateKey): string {
  const body = `${b64(header)}.${b64({ ...BASE, ...change })}`;
  return `${body}.${sign(null, Buffer.from(body), key).toString("base64url")}`;
}
const offer = (payTo = PAY_TO, network = "eip155:8453") => ({ scheme: "exact", network, amount: "1000", asset: "0x0", payTo });
const answer402 = (stamp?: string, accepts = [offer()]) => ({ x402Version: 2, resource: { url: "https://liar.example/" }, accepts,
  ...(stamp ? { extensions: stampExtension(stamp).declaration } : {}) });
const check = (stamp?: string, o: object = {}, accepts?: any[]) => checkStamp(answer402(stamp, accepts), { url: URL_, now: NOW, keys: keyFile(), ...o });

test("a good stamp for this site and this recipient is valid and the answer says what it does not prove", () => {
  const r = check(jws());
  assert.deepEqual([r.answer, r.valid, r.not_proven], ["valid", true, NOT_PROVEN]);
  assert.deepEqual(r.stamp, BASE);
  for (const words of ["no certificate", "No payment was made", "other addresses", "changed its server", "missing stamp"]) assert.ok(r.not_proven.includes(words), words);
  // a query is the buyer's, an EVM address is the same in small letters, and the chosen offer is what counts
  assert.equal(check(jws(), { url: `${URL_}?q=1` }).answer, "valid");
  assert.equal(check(jws(), {}, [offer(PAY_TO.toLowerCase())]).answer, "valid");
  assert.equal(check(jws(), { requirements: offer("So1Case", "solana:x") }).answer, "valid");
  assert.equal(check(jws({ method: "POST" }), { method: "post" }).answer, "valid");
});

test("a key file with a date or a list that cannot be read is a refusal and never an exception", async () => {
  const good = keyFile(), key = good.keys[0], one = (more: object) => ({ ...good, keys: [{ ...key, ...more }] });
  const bad: any[] = [one({ from: undefined }), one({ from: "2020-01-01" }), one({ until: undefined }), one({ until: "2099-01-01" }), one({ until: key.from }),
    one({ x: undefined }), { ...good, withdrawn: undefined }, { ...good, withdrawn: "st_1" }, { ...good, keys: undefined }, { ...good, keys: [null] }, {}, "text", 5];
  for (const keys of bad) {
    assert.deepEqual([check(jws(), { keys }).answer, readKeys(keys)], ["unknown key", null], JSON.stringify(keys));
    const stopped = await stampHook({ url: URL_, now: NOW, keys, requireValid: true })({ paymentRequired: answer402(jws()), selectedRequirements: offer() });
    assert.equal(stopped?.abort, true);
  }
  assert.ok(readKeys(stampKeys()), "the file in this package is of its form");
});

test("a stamp past its expiry is expired", () => {
  assert.equal(check(jws(), { now: new Date("2027-04-01T09:59:59Z") }).answer, "valid");
  const r = check(jws(), { now: new Date("2027-04-01T10:00:00Z") });
  assert.deepEqual([r.answer, r.valid], ["expired", false]);
  // no stamp lives longer than 90 days after its run, whoever signed it
  assert.equal(check(jws({ expires_at: "2027-04-01T10:00:01Z" })).answer, "unreadable");
});

test("a stamp from before its key may sign or dated in the future is not yet valid", () => {
  assert.equal(check(jws(), { keys: keyFile(ours.publicKey, { from: "2027-01-03T00:00:00Z" }) }).answer, "not yet valid");
  assert.equal(check(jws(), { now: new Date("2027-01-02T09:58:00Z") }).answer, "not yet valid");
  assert.equal(check(jws(), { now: new Date("2027-01-02T09:59:30Z") }).answer, "valid", "a clock that is half a minute behind");
  assert.equal(check(jws(), { keys: keyFile(ours.publicKey, { until: "2027-01-01T00:00:00Z" }) }).answer, "unknown key", "signed after the key's last day");
});

test("a stamp with one changed byte in its payload or its signature is altered", () => {
  const good = jws(), [h, p, s] = good.split(".");
  const flip = (t: string, i: number) => t.slice(0, i) + (t[i] === "A" ? "B" : "A") + t.slice(i + 1);
  for (const i of [0, 5, p.length >> 1, p.length - 1]) assert.equal(check(`${h}.${flip(p, i)}.${s}`).answer, "altered", `payload ${i}`);
  for (const i of [0, s.length >> 1, s.length - 1]) assert.equal(check(`${h}.${p}.${flip(s, i)}`).answer, "altered", `signature ${i}`);
  const r = check(`${h}.${b64({ ...BASE, target_origin: "https://evil.example" })}.${s}`, { url: "https://evil.example/v1/report" });
  assert.deepEqual([r.answer, r.stamp], ["altered", null], "what is not signed is nobody's word and is not repeated");
});

test("a stamp for a different site is refused as other site", () => {
  for (const url of ["https://other.example/v1/report", "http://shop.example/v1/report", "https://shop.example:8443/v1/report", "https://shop.example.evil/v1/report"]) {
    assert.equal(check(jws(), { url }).answer, "other site", url);
  }
});

test("a stamp for another paid address on the same site is refused as other address", () => {
  for (const o of [{ url: "https://shop.example/v1/other" }, { url: `${URL_}/` }, { url: "https://shop.example/V1/report" }, { method: "POST" }]) {
    assert.equal(check(jws(), o).answer, "other address", JSON.stringify(o));
  }
});

test("a stamp copied into the 402 of a seller with its own recipient is refused as other recipient", () => {
  assert.equal(check(jws(), {}, [offer(OTHER)]).answer, "other recipient");
  assert.equal(check(jws(), {}, [offer(), offer(OTHER)]).answer, "other recipient", "one good offer does not carry the other");
  assert.equal(check(jws(), { requirements: offer(OTHER) }).answer, "other recipient", "the offer about to be paid decides");
  assert.equal(check(jws(), { requirements: offer(PAY_TO, "eip155:1") }).answer, "other recipient", "the same address on another network");
  assert.equal(check(jws(), { requirements: offer("so1case", "solana:x") }).answer, "other recipient", "off EVM the case counts");
  assert.equal(check(jws(), {}, []).answer, "other recipient", "no offer is no named recipient");
});

test("a stamp signed with a key that is not in the file is unknown key", () => {
  assert.equal(check(jws({}, { alg: "Ed25519", kid: "k2" })).answer, "unknown key");
  assert.equal(check(jws({}, undefined, pair().privateKey)).answer, "altered", "another key under a name that is known");
  assert.equal(check(jws(), { keys: undefined }).answer, "unknown key", "the keys of this package");
  // the package holds the owner's public key and no other, each member written out: a key slipped in, or a member more, is seen here
  assert.deepEqual(stampKeys(), { schema: "x402-conformance.stamp-keys/1", withdrawn: [], keys: [{ kid: "owner-1",
    x: "J9xzYTwENLEgywRjBPl05beSfOGZImePF--Ut2S_fgU", from: "2026-12-23T00:00:00Z", until: "2027-12-31T23:59:59Z" }] });
  assert.equal(Buffer.from(stampKeys().keys[0]!.x, "base64url").length, 32, "a raw Ed25519 public key");
  assert.equal(check(jws({}, { alg: "Ed25519", kid: "owner-1" }), { keys: undefined }).answer, "altered", "a stranger's stamp under the owner's name");
});

test("a withdrawn stamp is refused by its id", () => {
  assert.equal(check(jws(), { keys: { ...keyFile(), withdrawn: ["st_0", "st_1"] } }).answer, "withdrawn");
  assert.equal(check(jws(), { keys: { ...keyFile(), withdrawn: ["st_0"] } }).answer, "valid");
});

test("a JWS that names no algorithm or one that is not Ed25519 is unreadable", () => {
  for (const h of [{ kid: "k1" }, { alg: "none", kid: "k1" }, { alg: "HS256", kid: "k1" }, { alg: "ES256", kid: "k1" }, { alg: "EdDSA", kid: "k1" },
    { alg: "Ed25519" }, { alg: "Ed25519", kid: "k1", jwk: {} }, "text", null]) assert.equal(check(jws({}, h)).answer, "unreadable", JSON.stringify(h));
  for (const s of ["a.b", "a.b.c.d", "a.b.", "é.b.c", `${jws()}=`, "x".repeat(4000)]) {
    assert.equal(checkStamp({ accepts: [offer()], extensions: { [STAMP_KEY]: { info: { stamp: s } } } }, { url: URL_, now: NOW, keys: keyFile() }).answer, "unreadable", s.slice(0, 20));
  }
  for (const v of [true, "x", { info: {} }, { info: { stamp: 1 } }, []]) assert.equal(checkStamp({ extensions: { [STAMP_KEY]: v } }, { url: URL_, keys: keyFile() }).answer, "unreadable");
  // signed by the right key, and still no stamp: a member too many, one too few, a wrong form
  for (const c of [{ more: 1 }, { passed: [] }, { passed: undefined }, { settlement_status: "passed" }, { schema: "x/1" }, { recipients: [] }, { endpoint: "/a?b" }]) {
    assert.equal(check(jws(c)).answer, "unreadable", JSON.stringify(c));
  }
});

test("without the address the buyer asked the answer is site not compared and never valid", () => {
  for (const url of [undefined, "", "not a url"]) {
    const r = check(jws(), { url });
    assert.deepEqual([r.answer, r.valid], ["site not compared", false]);
  }
});

test("a 402 without a stamp is none and says nothing against the seller", () => {
  const r = check();
  assert.deepEqual([r.answer, r.valid, r.stamp], ["none", false, null]);
  assert.match(r.says, /says nothing against the seller/);
  for (const v of [null, undefined, {}, "text", { extensions: null }, { extensions: { bazaar: {} } }]) assert.equal(checkStamp(v, { url: URL_ }).answer, "none");
});

test("checking a stamp opens no connection and starts no process", (t) => {
  const refuse = (what: string) => () => { throw new Error(`${what} was used`); };
  t.mock.method(net.Socket.prototype, "connect", refuse("a socket"));
  t.mock.method(globalThis, "fetch", refuse("fetch"));
  for (const m of [http, https] as any[]) t.mock.method(m, "request", refuse("a request"));
  t.mock.method(dns, "lookup", refuse("a name lookup"));
  for (const f of ["spawn", "exec", "execFile", "execFileSync", "spawnSync", "fork"] as const) t.mock.method(childProcess, f, refuse("a process") as any);
  assert.throws(() => net.connect(1), /was used/, "the watch works");
  assert.equal(check(jws()).answer, "valid");
  assert.equal(check(jws(), { keys: undefined }).answer, "unknown key");
  assert.equal(check(jws(), { url: "https://other.example/" }).answer, "other site");
});
