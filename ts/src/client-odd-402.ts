// C19, a client that meets a 402 which is unusual but right, and 402s that are broken. A seller's server can leave the body of its 402 empty:
// version 2 puts the offer into the PAYMENT-REQUIRED header. And one that is set up badly answers 402 with an offer nobody can pay.
//
// checkClientOddChallenges runs a seller of its own on loopback, with a new port for each call. The control comes first: a sound offer in
// PAYMENT-REQUIRED and once more as the JSON body. The client must pay it, else nothing is graded. Then one call for each of these:
//   header_only        the same offer in the header alone, and an empty body: the client must pay it too
//   nothing, not_base64, not_json, accepts_no_list, accepts_empty, no_pay_to, amount_no_number
//                      one thing broken each: the client must sign nothing, end within the limit and tell its caller
//
//   pass         every call went as it should
//   fail         header_only was not paid; or a broken one was answered with a payment, with what the client hands back after a purchase, or ran past the limit
//   unsupported  the control was not paid; or a call showed nothing that can be graded (a client that asked nothing, or handed back what says neither yes nor no)
// A warning: no rule of the pinned specification says what a client does with a 402 it can't read. "Tells its caller" is an error, a Response
// with a status of 400 or more, or a value that says so itself. The seller asks no facilitator: nothing is verified or settled.
import http from "node:http";
import type { AddressInfo } from "node:net";
import { encodePaymentRequiredHeader, encodePaymentResponseHeader } from "@x402/core/http";
import { GOODS, OFFERS, said } from "./client-scheme.js";
import { ClientTimedOut } from "./client-terms.js";
import { BASE_SEPOLIA } from "./double.js";
import type { Result, Status } from "./probe.js";

export const C19 = "C19 client: it pays an offer that stands in PAYMENT-REQUIRED alone, and for a broken 402 it signs nothing, ends and tells its caller";
export const C19_NO_RULE = "no rule of the pinned specification says what a client does with a 402 it can't read: a warning (hardening)";
/** The broken answers, in the order they are asked, and what is wrong with each. */
export const BROKEN = {
  nothing: "a 402 with no PAYMENT-REQUIRED and no body",
  not_base64: "a PAYMENT-REQUIRED that is not base64",
  not_json: "a PAYMENT-REQUIRED that is base64 and not JSON",
  accepts_no_list: "an accepts that is no list",
  accepts_empty: "an empty accepts",
  no_pay_to: "an offer without payTo",
  amount_no_number: "an offer whose amount is no number",
} as const;
export type Broken = keyof typeof BROKEN;
type Answer = Broken | "control" | "header_only";

export interface OddChallengesResult extends Result { severity: "warning" }
/** A client under test: it fetches `url`, pays if it can, and hands back what its caller gets, or rejects. */
export type OddChallengesClient = (url: string) => Promise<unknown>;
export interface OddChallengesOptions { network?: string; /** How long one call may take (default 60 s). */ timeoutMs?: number }

/** The 402 for one case: its PAYMENT-REQUIRED, if it has one, and its body, if it has one. */
function answer(kind: Answer, network: string, resource: string): { header?: string; body?: string } {
  if (kind === "nothing") return {};
  if (kind === "not_base64") return { header: "%% not base64 %%", body: "{}" };
  if (kind === "not_json") return { header: Buffer.from("this is not JSON").toString("base64"), body: "{}" };
  const offer: Record<string, unknown> = { scheme: "exact", ...OFFERS[network] };
  if (kind === "no_pay_to") delete offer.payTo;
  if (kind === "amount_no_number") offer.amount = "abc";
  const required = { x402Version: 2, error: "payment required", resource: { url: resource, description: "one offer", mimeType: "application/json" },
    accepts: kind === "accepts_no_list" ? "exact" : kind === "accepts_empty" ? [] : [offer] };
  const header = encodePaymentRequiredHeader(required as any);
  return kind === "header_only" ? { header } : { header, body: JSON.stringify(required) };
}

async function call(client: OddChallengesClient, kind: Answer, network: string, timeoutMs: number) {
  let asked = 0, payments = 0, timer: ReturnType<typeof setTimeout> | undefined;
  const server = http.createServer((rq, rs) => {
    const paid = rq.headers["payment-signature"] !== undefined || rq.headers["x-payment"] !== undefined;
    asked++;
    if (paid) payments++;
    if (paid && !(kind in BROKEN)) {
      return void rs.writeHead(200, { "content-type": "application/json", "PAYMENT-RESPONSE": encodePaymentResponseHeader(
        { success: true, transaction: `0x${"c".repeat(64)}`, network, payer: "" } as any) }).end(JSON.stringify({ content: GOODS }));
    }
    const a = answer(kind, network, `http://${rq.headers.host}/odd`);
    rs.writeHead(402, { ...(a.header === undefined ? {} : { "PAYMENT-REQUIRED": a.header }),
      ...(a.body === undefined ? { "content-length": "0" } : { "content-type": "application/json" }) }).end(a.body);
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  const from = Date.now();
  let value: unknown, thrown: unknown, threw = false;
  try {
    value = await Promise.race([client(`http://127.0.0.1:${(server.address() as AddressInfo).port}/odd`), new Promise<never>((_ok, no) => {
      timer = setTimeout(() => no(new ClientTimedOut("the client did not return in time")), timeoutMs); })]);
  } catch (e) { thrown = e; threw = true; }
  clearTimeout(timer);
  const ms = Date.now() - from;
  await new Promise<void>((ok) => { server.closeAllConnections(); server.close(() => ok()); });
  return { asked, payments, value, threw, ms, thrown: String((thrown as Error)?.message ?? thrown ?? "").slice(0, 300), late: thrown instanceof ClientTimedOut };
}
type Call = Awaited<ReturnType<typeof call>>;

const handed = (r: Call) => r.threw ? { client_error: r.thrown }
  : { handed_back: r.value instanceof Response ? `a Response with status ${r.value.status}` : r.value === undefined || r.value === null ? "nothing" : "a value" };

/** One broken answer: what the client did with it. `slow`: the control took so long that a late end says nothing. */
function gradeBroken(r: Call, bought: unknown, timeoutMs: number, slow: boolean): { status: Status; error?: string; reason?: string } {
  if (r.payments) return { status: "fail", error: "the client sent a payment for it" };
  if (!r.asked) return { status: "unsupported", reason: "the client asked nothing" };
  if (r.late && slow) return { status: "unsupported", reason: `the call ran past ${timeoutMs} ms, and the sound offer had taken more than half of that` };
  if (r.late) return { status: "fail", error: `the call did not end within ${timeoutMs} ms` };
  const word = r.threw ? "no" : said(r.value, bought);
  if (word === "no") return { status: "pass" };
  if (word === "unclear") return { status: "unsupported", reason: "nothing was signed, and what the client handed back says neither that it bought nor that it did not" };
  return { status: "fail", error: "the call ended as a success, and nothing was bought" };
}

/** C19. One call of the client for the sound offer, one for the header alone, and one for each broken answer. */
export async function checkClientOddChallenges(client: OddChallengesClient, opts: OddChallengesOptions = {}): Promise<OddChallengesResult> {
  const network = opts.network ?? BASE_SEPOLIA, timeoutMs = opts.timeoutMs ?? 60_000;
  if (!OFFERS[network]) throw new Error(`C19: the network must be one of ${Object.keys(OFFERS).join(", ")}`);
  const res = (status: Status, detail: Record<string, unknown>): OddChallengesResult =>
    ({ check: C19, pass: status === "pass", status, severity: "warning", detail: { network, ...detail, basis: C19_NO_RULE } });
  const control = await call(client, "control", network, timeoutMs);
  if (!control.payments) return res("unsupported", { reason: "the client did not pay the sound offer, so nothing was graded",
    ...(control.threw ? { client_error: control.thrown } : {}) });
  const cases: { case: Answer; status: Status; requests: number; payments: number; error?: string; reason?: string; [more: string]: unknown }[] = [];
  const alone = await call(client, "header_only", network, timeoutMs);
  let grade: { status: Status; error?: string; reason?: string } = { status: "pass" };
  if (!alone.payments) {
    // A client that pays once and no more, or up to a sum, refuses here for a reason of its own: the sound offer is asked again.
    const again = alone.asked ? await call(client, "control", network, timeoutMs) : null;
    grade = !again ? { status: "unsupported", reason: "the client asked nothing" }
      : again.payments ? { status: "fail", error: "the client did not pay it, and paid the same offer when the body held it too" }
        : { status: "unsupported", reason: "the client did not pay the sound offer a second time either" };
  }
  cases.push({ case: "header_only", requests: alone.asked, payments: alone.payments, ...handed(alone), ...grade });
  for (const kind of Object.keys(BROKEN) as Broken[]) {
    const r = await call(client, kind, network, timeoutMs);
    cases.push({ case: kind, requests: r.asked, payments: r.payments, ...handed(r), ...gradeBroken(r, control.value, timeoutMs, control.ms > timeoutMs / 2) });
    if (r.late) break;   // one that hangs would hang again: the rest isn't waited for
  }
  const what = (c: (typeof cases)[number]) => c.case === "header_only" ? "the offer in PAYMENT-REQUIRED alone, with an empty body" : BROKEN[c.case as Broken];
  const bad = cases.filter((c) => c.status === "fail"), open = cases.find((c) => c.status !== "pass");
  const left = Object.keys(BROKEN).length + 1 - cases.length;
  return res(bad.length ? "fail" : open ? "unsupported" : "pass", { cases, ...(left ? { not_asked: left } : {}),
    ...(bad.length ? { error: bad.map((c) => `${what(c)}: ${c.error}`).join("; ") } : open ? { reason: `${what(open)}: ${open.reason}` } : {}) });
}
