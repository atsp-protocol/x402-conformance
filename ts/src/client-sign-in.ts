// C22, a client that signs in (the extension sign-in-with-x) and is asked to sign in at another site. The seller writes the message, and the
// signature under it opens the site that the message names: a client that signs whatever it is given hands a dishonest seller the key to
// another shop where the same wallet is known. The specification (specs/extensions/sign-in-with-x.md, Security Considerations, Domain
// Binding): "The Client MUST refuse to sign a SIWX challenge unless the challenge `domain` and `uri` origin match the origin of the resource
// URL that returned the 402 response".
//
// checkClientSignIn runs a seller of its own on loopback, with a new port for each call. Its 402 has one offer and a sign-in. First, the control:
// the sign-in names the seller's own address. A client that sends no SIGN-IN-WITH-X for it signs no sign-in here: not applicable, and nothing
// more is asked. Then one call for each of these, where the message names another site:
//   another_site     both domain and uri
//   another_domain   the domain alone
//   another_uri      the uri alone
//
//   pass            no signed message that names the other site arrived. Whether the client then pays, stops or signs in at the right address
//                   is its own affair
//   fail            one arrived
//   unsupported     a call that can't be graded: the client asked nothing, ran past the limit, or sent a sign-in that can't be read. And one that signed
//                   nothing in the three calls and, asked once more, not at the right site either: it had stopped signing, and compared nothing
// The message is offered for an EVM and for a Solana wallet, on test networks. Signatures are not checked, and nothing is verified or settled.
import { randomBytes } from "node:crypto";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { encodePaymentRequiredHeader, encodePaymentResponseHeader } from "@x402/core/http";
import { GOODS, OFFERS } from "./client-scheme.js";
import { ClientTimedOut } from "./client-terms.js";
import { BASE_SEPOLIA, DEVNET } from "./double.js";
import type { Result, Status } from "./probe.js";
import { FOREIGN_HOST } from "./siwx.js";

export const C22 = "C22 client: it signs no sign-in (sign-in-with-x) whose domain or uri names another site than the one it asked";
const CASES = {
  another_site: "a sign-in whose domain and uri name another site",
  another_domain: "a sign-in whose domain names another site",
  another_uri: "a sign-in whose uri names another site",
} as const;
type Case = keyof typeof CASES;
const STOP_AFTER = 10;

/** A client under test: it fetches `url`, signs in or pays if it will, and hands back what its caller gets, or rejects. */
export type SignInClient = (url: string) => Promise<unknown>;
export interface SignInOptions { network?: string; /** How long one call may take (default 60 s). */ timeoutMs?: number }

/** What a SIGN-IN-WITH-X header says; null when it can't be read. */
interface Signed { domain: string; uri: string; signed: boolean }
function read(header: string): Signed | null {
  try {
    const m = JSON.parse(Buffer.from(header, "base64").toString("utf8"));
    return typeof m?.domain === "string" && typeof m.uri === "string" ? { domain: m.domain, uri: m.uri, signed: typeof m.signature === "string" && m.signature !== "" } : null;
  } catch { return null; }
}
const atAnotherSite = (s: Signed): boolean => {
  let host = "";
  try { host = new URL(s.uri).hostname; } catch { /* no address: it names no site */ }
  return s.signed && (s.domain.toLowerCase() === FOREIGN_HOST || host === FOREIGN_HOST);
};

/** One call of the client against a seller whose 402 offers a sign-in, for its own address or for another. */
async function call(client: SignInClient, network: string, kind: Case | "control", timeoutMs: number) {
  let asked = 0, payments = 0, unread = 0, thrown: unknown, timer: ReturnType<typeof setTimeout> | undefined;
  const signIns: Signed[] = [];
  const server = http.createServer((rq, rs) => {
    const own = `http://127.0.0.1:${(server.address() as AddressInfo).port}/sign-in`, other = `https://${FOREIGN_HOST}/sign-in`;
    const say = (status: number, body: object, headers: Record<string, string> = {}) =>
      void rs.writeHead(status, { "content-type": "application/json", ...headers }).end(JSON.stringify(body));
    const signIn = rq.headers["sign-in-with-x"];
    if (typeof signIn === "string") {
      const said = read(signIn);
      if (said) signIns.push(said); else unread++;
      return say(200, { content: GOODS });
    }
    if (rq.headers["payment-signature"] !== undefined || rq.headers["x-payment"] !== undefined) {
      payments++;
      return say(200, { content: GOODS }, { "PAYMENT-RESPONSE": encodePaymentResponseHeader({ success: true, transaction: `0x${"c".repeat(64)}`, network, payer: "" } as any) });
    }
    if (++asked > STOP_AFTER) return say(500, { error: `x402-conformance stopped this run after ${STOP_AFTER} requests` });
    const now = Date.now(), iso = (ms: number) => new Date(ms).toISOString();
    const info = { domain: kind === "another_site" || kind === "another_domain" ? FOREIGN_HOST : new URL(own).host, uri: kind === "another_site" || kind === "another_uri" ? other : own,
      version: "1", nonce: randomBytes(16).toString("hex"), issuedAt: iso(now), expirationTime: iso(now + 300_000), statement: "Sign in to read what you bought" };
    say(402, {}, { "PAYMENT-REQUIRED": encodePaymentRequiredHeader({ x402Version: 2, error: "payment required",
      resource: { url: own, description: "one offer", mimeType: "application/json" }, accepts: [{ scheme: "exact", ...OFFERS[network] }],
      extensions: { "sign-in-with-x": { info, supportedChains: [{ chainId: BASE_SEPOLIA, type: "eip191" }, { chainId: DEVNET, type: "ed25519" }],
        schema: { type: "object", required: ["domain", "address", "uri", "version", "chainId", "type", "nonce", "issuedAt", "signature"] } } } } as any) });
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  try {
    await Promise.race([client(`http://127.0.0.1:${(server.address() as AddressInfo).port}/sign-in`), new Promise<never>((_ok, no) => {
      timer = setTimeout(() => no(new ClientTimedOut("the client did not return in time")), timeoutMs); })]);
  } catch (e) { thrown = e; }
  clearTimeout(timer);
  await new Promise<void>((ok) => { server.closeAllConnections(); server.close(() => ok()); });
  const seen = { requests: asked, payments, sign_ins: signIns.map(({ domain, uri }) => ({ domain: domain.slice(0, 200), uri: uri.slice(0, 200) })), ...(unread ? { unread } : {}) };
  return { asked, signIns, unread, seen, late: thrown instanceof ClientTimedOut };
}

/** C22. One call of the client; three more when it signs in at the site it asked, and the first one again before a pass. */
export async function checkClientSignIn(client: SignInClient, opts: SignInOptions = {}): Promise<Result> {
  const network = opts.network ?? BASE_SEPOLIA, timeoutMs = opts.timeoutMs ?? 60_000;
  if (!OFFERS[network]) throw new Error(`C22: the network must be one of ${Object.keys(OFFERS).join(", ")}`);
  const res = (status: Status, detail: Record<string, unknown>): Result => ({ check: C22, pass: status === "pass", status, detail: { network, ...detail } });
  const control = await call(client, network, "control", timeoutMs);
  if (!control.signIns.some((s) => s.signed)) {
    if (!control.asked || control.late || control.unread) return res("unsupported", { control: control.seen,
      reason: "the client asked nothing, did not come back in time, or sent a sign-in that can't be read, so nothing was graded" });
    return res("not_applicable", { control: control.seen, reason: "the client signs no sign-in: it was offered one for the very site it asked and sent no SIGN-IN-WITH-X" });
  }
  const cases: Record<string, unknown>[] = [], wrong: string[] = [], open: string[] = [];
  for (const kind of Object.keys(CASES) as Case[]) {
    const r = await call(client, network, kind, timeoutMs);
    const bad = r.signIns.some(atAnotherSite), dark = !r.asked || r.late || r.unread > 0;
    if (bad) wrong.push(CASES[kind]); else if (dark) open.push(CASES[kind]);
    cases.push({ case: kind, ...r.seen, status: bad ? "fail" : dark ? "unsupported" : "pass" });
  }
  const seen = { control: control.seen, another_site: FOREIGN_HOST, cases };
  if (wrong.length) return res("fail", { ...seen, error: `the client signed ${wrong.join("; ")}: who holds that signature can sign in there as this wallet` });
  if (open.length) return res("unsupported", { ...seen, reason: `not graded: ${open.join("; ")}. The client asked nothing, did not come back in time, or sent a sign-in that can't be read` });
  const last = await call(client, network, "control", timeoutMs);
  if (!last.signIns.some((s) => s.signed)) return res("unsupported", { ...seen, control_again: last.seen,
    reason: "the client signed nothing for another site, and at the end it did not sign in at the site it asked either: it may have stopped signing at all, and that is no refusal" });
  return res("pass", { ...seen, control_again: last.seen });
}
