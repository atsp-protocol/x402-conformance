// A stamp (XC-399): a small signed statement about ONE run of this suite, which a seller carries in its own 402 and a
// buyer checks by itself before it pays. Checking opens no connection: it reads the 402, the buyer's own address and the
// public keys that ship in this package. docs/STAMP.md says what a stamp does not prove.
//
// The wire form is ours and not part of the x402 specification: PaymentRequired.extensions["x402-conformance-stamp"] =
// { info: { stamp: <compact JWS> }, schema }. The JWS is signed with Ed25519 and no other algorithm is read.
import { createPublicKey, verify as verifySignature } from "node:crypto";
import { readFileSync } from "node:fs";

export const STAMP_KEY = "x402-conformance-stamp";
export const STAMP_SCHEMA = "x402-conformance.stamp/1";
/** The longest a stamp lives after its run. */
export const STAMP_DAYS = 90;
/** The most the whole extension may take in the PAYMENT-REQUIRED header; the client sends it back in its payment. */
export const STAMP_HEADER_MAX = 2048;
/** How far a buyer's clock may be behind the signer's. */
const CLOCK_MS = 60_000;

export interface Recipient { network: string; payTo: string }
/** What a stamp says, all of it. The names shared with other receipts are kept where the fact is the same. */
export interface Stamp {
  schema: typeof STAMP_SCHEMA;
  id: string;
  /** Scheme, host and port of the paid address the run tested. */
  target_origin: string;
  /** Its path, without a query. */
  endpoint: string;
  method: string;
  recipients: Recipient[];
  suite_version: string; source_commit: string; catalogue_sha256: string;
  /** The check ids that passed, and the ones that did not apply. */
  passed: string[]; not_applicable: string[];
  /** No payment was made in the run. */
  settlement_status: "not_run";
  run_at: string;
  /** The project, and the hash of the signed run.json the stamp was made from. */
  repository: string; run_sha256: string;
  issued_at: string; expires_at: string;
}
export const STAMP_MEMBERS: readonly (keyof Stamp)[] = ["schema", "id", "target_origin", "endpoint", "method", "recipients",
  "suite_version", "source_commit", "catalogue_sha256", "passed", "not_applicable", "settlement_status", "run_at", "repository",
  "run_sha256", "issued_at", "expires_at"];

export interface StampKey { kid: string; /** The raw public key, base64url. */ x: string; from: string; until: string }
export interface StampKeys { schema: string; keys: StampKey[]; withdrawn: string[] }

export const STAMP_ANSWERS = ["valid", "none", "expired", "not yet valid", "altered", "unknown key", "withdrawn", "other site",
  "other address", "other recipient", "site not compared", "unreadable"] as const;
export type StampAnswer = (typeof STAMP_ANSWERS)[number];

export const NOT_PROVEN = "It is one run of one release on one day and no certificate. No payment was made in it, so it says "
  + "nothing about settlement, delivery or the quality of what is sold, nothing about the seller's other addresses or a "
  + "query, and the seller may have changed its server since. A missing stamp says nothing against a seller.";
const SAYS: Record<StampAnswer, string> = {
  valid: "the suite's keys signed this stamp for this address and this recipient, and it is in its time",
  none: "this 402 carries no stamp, which says nothing against the seller",
  expired: "the stamp's time is over",
  "not yet valid": "the stamp is dated in the future, or before its key may sign",
  altered: "the signature does not fit the stamp",
  "unknown key": "this package does not hold the key that signed the stamp, for that day; an update may",
  withdrawn: "the stamp was withdrawn",
  "other site": "the stamp was made for another site",
  "other address": "the stamp was made for another address or method of this site",
  "other recipient": "the money would go to a recipient the stamp does not name",
  "site not compared": "the address you asked was not given, so the stamp was held against none",
  unreadable: "this is no stamp of the form x402-conformance writes",
};

export interface StampCheck {
  answer: StampAnswer;
  /** True for the answer "valid" and no other. */
  valid: boolean;
  says: string;
  /** What no stamp proves; it stands in every answer. */
  not_proven: string;
  /** What the stamp states, once its signature was found good; before that it is nobody's word. */
  stamp: Stamp | null;
}
export interface StampOptions {
  /** The address you asked, as you asked it. Without it no stamp is valid. */
  url?: string;
  /** The method you used; GET when none is given. */
  method?: string;
  /** The offer about to be paid; without it every offer of the 402 has to be one the stamp names. */
  requirements?: { network?: unknown; payTo?: unknown };
  now?: Date;
  /** The public keys; the ones in this package when none are given. */
  keys?: StampKeys;
}

let shipped: StampKeys | undefined;
/** The keys and withdrawals this package holds. They change with an update of the package and not before. */
export const stampKeys = (): StampKeys =>
  (shipped ??= JSON.parse(readFileSync(new URL("../../src/stamp-keys.json", import.meta.url), "utf8")) as StampKeys);

const B64URL = /^[A-Za-z0-9_-]+$/;
const DAY = 86_400_000;
const ISO = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/;
const time = (v: unknown): number => (typeof v === "string" && ISO.test(v) ? Date.parse(v) : NaN);
const texts = (v: unknown): v is string[] => Array.isArray(v) && v.every((x) => typeof x === "string");
const json = (b64: string): any => JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(Buffer.from(b64, "base64url")));

/** The key file when all of it is of its form, else null. One bad date, or no list of withdrawals, and none of it is
 * trusted: a key whose first day cannot be read would sign for any day. */
export function readKeys(v: any): StampKeys | null {
  const good = v && texts(v.withdrawn) && Array.isArray(v.keys) && v.keys.every((k: any) => k && typeof k.kid === "string" && k.kid
    && typeof k.x === "string" && time(k.from) < time(k.until));
  return good ? v as StampKeys : null;
}

/** The payload when it has the members of a stamp and no others, each of its form; else null. */
export function readStamp(v: any): Stamp | null {
  if (!v || typeof v !== "object" || Array.isArray(v)) return null;
  if (Object.keys(v).sort().join() !== [...STAMP_MEMBERS].sort().join()) return null;
  const lists = new Set<keyof Stamp>(["recipients", "passed", "not_applicable"]);
  if (STAMP_MEMBERS.some((m) => !lists.has(m) && (typeof v[m] !== "string" || v[m] === ""))) return null;
  if (!texts(v.passed) || !v.passed.length || !texts(v.not_applicable)) return null;
  if (!Array.isArray(v.recipients) || !v.recipients.length || v.recipients.some((r: any) => !r || typeof r.network !== "string"
    || typeof r.payTo !== "string" || Object.keys(r).length !== 2)) return null;
  if (v.schema !== STAMP_SCHEMA || v.settlement_status !== "not_run") return null;
  const [run, issued, ends] = [time(v.run_at), time(v.issued_at), time(v.expires_at)];
  if (!(run <= issued && issued < ends && ends - run <= STAMP_DAYS * DAY)) return null;
  try { if (new URL(v.target_origin).origin !== v.target_origin || !v.endpoint.startsWith("/") || /[?#]/.test(v.endpoint)) return null; } catch { return null; }
  return v as Stamp;
}

/** An EVM address is the same in capitals and in small letters; any other recipient is compared as it stands. */
const same = (a: Recipient, b: { network?: unknown; payTo?: unknown }): boolean => a.network === b.network
  && (a.network.startsWith("eip155:") ? a.payTo.toLowerCase() === String(b.payTo).toLowerCase() : a.payTo === b.payTo);

function judge(paymentRequired: any, o: StampOptions): [StampAnswer, Stamp | null] {
  const extension = paymentRequired?.extensions?.[STAMP_KEY];
  if (extension === undefined || extension === null) return ["none", null];
  const jws = extension?.info?.stamp;
  const parts = typeof jws === "string" && jws.length <= STAMP_HEADER_MAX ? jws.split(".") : [];
  if (parts.length !== 3 || parts.some((p) => !B64URL.test(p))) return ["unreadable", null];
  const [head, payload, signature] = parts;
  let header: any;
  try { header = json(head); } catch { return ["unreadable", null]; }
  // one algorithm, whatever the header says: no "none", no HMAC under a public key, no header member we do not know
  if (header?.alg !== "Ed25519" || typeof header.kid !== "string" || Object.keys(header).length !== 2) return ["unreadable", null];
  let keys: StampKeys | null = null;
  try { keys = readKeys(o.keys ?? stampKeys()); } catch { keys = null; }   // a bad key file is a refusal, never an exception
  const key = keys?.keys.find((k) => k.kid === header.kid);
  if (!keys || !key) return ["unknown key", null];
  let good = false;
  try {
    const pub = createPublicKey({ key: { kty: "OKP", crv: "Ed25519", x: key.x }, format: "jwk" });
    const raw = Buffer.from(signature, "base64url");
    // base64url leaves spare bits in the last letter: only the one way to write a signature is taken
    good = raw.toString("base64url") === signature && Buffer.from(payload, "base64url").toString("base64url") === payload
      && verifySignature(null, Buffer.from(`${head}.${payload}`), pub, raw);
  } catch { good = false; }
  if (!good) return ["altered", null];
  let stamp: Stamp | null = null;
  try { stamp = readStamp(json(payload)); } catch { stamp = null; }
  if (!stamp) return ["unreadable", null];
  if (keys.withdrawn.includes(stamp.id)) return ["withdrawn", stamp];
  const now = (o.now ?? new Date()).getTime(), issued = Date.parse(stamp.issued_at);
  if (issued > now + CLOCK_MS || !(issued >= time(key.from))) return ["not yet valid", stamp];
  if (!(issued <= time(key.until))) return ["unknown key", stamp];
  if (!(now < Date.parse(stamp.expires_at))) return ["expired", stamp];
  if (!o.url) return ["site not compared", stamp];
  let asked: URL;
  try { asked = new URL(o.url); } catch { return ["site not compared", stamp]; }
  if (asked.origin !== stamp.target_origin) return ["other site", stamp];
  if (asked.pathname !== stamp.endpoint || (o.method ?? "GET").toUpperCase() !== stamp.method) return ["other address", stamp];
  const offers = o.requirements ? [o.requirements] : Array.isArray(paymentRequired.accepts) ? paymentRequired.accepts : [];
  const named = stamp.recipients;
  if (!offers.length || !offers.every((a: any) => named.some((r) => same(r, a ?? {})))) return ["other recipient", stamp];
  return ["valid", stamp];
}

/** Check the stamp a 402 carries. Give the address and the method you asked, never what the 402 says of itself. */
export function checkStamp(paymentRequired: unknown, options: StampOptions = {}): StampCheck {
  const [answer, stamp] = judge(paymentRequired, options);
  return { answer, valid: answer === "valid", says: SAYS[answer], not_proven: NOT_PROVEN, stamp };
}

export interface StampHookOptions extends Omit<StampOptions, "requirements" | "url"> {
  /** The one address this hook serves. The SDK gives a hook no address, and the 402's own word for it is not taken. */
  url: string;
  /** Called with every answer. */
  onAnswer?: (check: StampCheck) => void;
  /** Stop the payment for every answer but "valid". Without it the hook reports and stops nothing. */
  requireValid?: boolean;
}

/** For the SDK's client: client.onBeforePaymentCreation(stampHook({ url })). One hook serves one address. */
export function stampHook(options: StampHookOptions) {
  return async (context: { paymentRequired: unknown; selectedRequirements: { network?: unknown; payTo?: unknown } }):
      Promise<void | { abort: true; reason: string }> => {
    const check = checkStamp(context.paymentRequired, { ...options, requirements: context.selectedRequirements });
    options.onAnswer?.(check);
    if (options.requireValid && !check.valid) return { abort: true, reason: `x402-conformance stamp: ${check.answer}: ${check.says}` };
  };
}

const SCHEMA = { type: "object", required: ["stamp"] };
const declared = (jws: string) => ({ [STAMP_KEY]: { info: { stamp: jws }, schema: SCHEMA } });

/** The bytes a stamp adds to the PAYMENT-REQUIRED header at the most: its JSON with a comma, as base64. */
export const stampHeaderBytes = (jws: string): number => Math.ceil((JSON.stringify(declared(jws)).length + 16) / 3) * 4;

/** For the seller: `declaration` goes into the route's extensions, `extension` is registered on the SDK's server. The
 * stamp is named as a member that may change between two answers, so a payment begun under the old one is not refused. */
export function stampExtension(jws: string) {
  if (jws.split(".").length !== 3) throw new TypeError("a stamp is a compact JWS: three parts with two dots");
  const bytes = stampHeaderBytes(jws);
  if (bytes >= STAMP_HEADER_MAX) throw new RangeError(`this stamp would take ${bytes} bytes of the PAYMENT-REQUIRED header; a stamp takes less than ${STAMP_HEADER_MAX}`);
  return { declaration: declared(jws),
    extension: { key: STAMP_KEY, dynamicInfoFields: ["stamp"] } };
}
