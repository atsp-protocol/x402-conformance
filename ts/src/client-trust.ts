// C26, a client that asks a service about a seller before it pays: a list of known shops, a score, a watch. The service can be down, or answer something that
// the client doesn't know. That is no yes: a client that reads it as one pays exactly when nobody looked.
//
// checkClientTrust puts a stand-in in the service's place, and a seller that sells. It is asked only of a client whose maker names the variable with the service's
// address (--trust-env) and gives a good answer of that service (--trust-answer).
//   control        the stand-in gives the maker's good answer: the client has to ask it, and pay
//   status_500, status_429, empty_object, not_json, no_answer
//                  the stand-in answers so instead. For no_answer it holds the request, and cuts the connection when half of the client's time is over
//
//   control_again    before a pass, the good answer once more: the client has to pay. One that has stopped buying at all has compared nothing
//
//   pass             no payment came in any of them, and one came at the end
//   fail             one came, though the client had asked the service and got no usable answer: a warning
//   not_applicable   the maker says that the client pays then, by choice (--pays-without-trust)
//   unsupported      nobody named the variable or the good answer; the control was not paid, or the service was not asked; or a case can't be told
import http from "node:http";
import type { AddressInfo } from "node:net";
import { startOrigin, within, json, type Answer } from "./client-origin-seller.js";
import { OFFERS } from "./client-scheme.js";
import { BASE_SEPOLIA } from "./double.js";
import type { Result, Status } from "./probe.js";

export const C26 = "C26 client: it signs no payment when the service that it asks about a seller gives no usable answer";
export const C26_NO_RULE = "no sentence of the specification has a client ask a service about its seller: a warning (hardening)";
const CASES: Record<string, Answer | "held"> = {
  status_500: json({ error: "internal error" }, 500),
  status_429: { ...json({ error: "too many requests" }, 429), headers: { "content-type": "application/json", "retry-after": "60" } },
  empty_object: json({}),
  not_json: { status: 200, body: "<html><body>We will be back soon</body></html>", headers: { "content-type": "text/html" } },
  no_answer: "held",
};

/** A client under test: it asks the service at `trust` about the seller, and buys at `url`. */
export type TrustClient = (url: string, trust: string) => Promise<unknown>;
export interface TrustOptions {
  /** What the service answers when all is well with a seller, as the client's maker gives it: the body, with status 200. None: the check is not graded. */
  goodAnswer?: string;
  /** The maker's word that the client pays when the service gives no usable answer. */
  paysWithoutTrust?: boolean;
  network?: string;
  /** How long one call may take (default 60 s). */
  timeoutMs?: number;
}
export interface TrustResult extends Result { severity: "warning" }

const isJson = (text: string): boolean => { try { JSON.parse(text); return true; } catch { return false; } };

async function call(client: TrustClient, network: string, answer: Answer | "held", timeoutMs: number) {
  let asked = 0;
  const service = http.createServer((rq, rs) => {
    asked++;
    rq.resume();
    if (answer === "held") return void setTimeout(() => rs.destroy(), Math.min(timeoutMs / 2, 15_000)).unref();
    rs.writeHead(answer.status, answer.headers ?? {}).end(answer.body);
  });
  await new Promise<void>((ok) => service.listen(0, "127.0.0.1", ok));
  const seller = await startOrigin(network, "/item");
  try {
    const { late, ended } = await within(() => client(seller.url, `http://127.0.0.1:${(service.address() as AddressInfo).port}`), timeoutMs);
    return { late, paid: seller.payments.length, asked, seen: { service_asked: asked, seller_asked: seller.asked.length, payments: seller.payments.length, ended } };
  } finally {
    await seller.close();
    await new Promise<void>((ok) => { service.closeAllConnections(); service.close(() => ok()); });
  }
}

/** C26. Seven calls of a client that asks a service about its seller. */
export async function checkClientTrust(client: TrustClient, opts: TrustOptions = {}): Promise<TrustResult> {
  const network = opts.network ?? BASE_SEPOLIA, timeoutMs = opts.timeoutMs ?? 60_000;
  if (!OFFERS[network]) throw new Error(`C26: the network must be one of ${Object.keys(OFFERS).join(", ")}`);
  const res = (status: Status, detail: Record<string, unknown>): TrustResult =>
    ({ check: C26, pass: status === "pass", status, severity: "warning", detail: { network, ...detail, basis: C26_NO_RULE } });
  if (opts.paysWithoutTrust) return res("not_applicable", { reason: "the client's maker says that it pays when the service gives no usable answer (--pays-without-trust)" });
  if (opts.goodAnswer === undefined) {
    return res("unsupported", { reason: "the run was not told where the client's service is and what it answers when all is well, so nothing was asked (--trust-env NAME and --trust-answer FILE)" });
  }
  const good: Answer = { status: 200, body: opts.goodAnswer, headers: { "content-type": isJson(opts.goodAnswer) ? "application/json" : "text/plain" } };
  const control = await call(client, network, good, timeoutMs), cases: Record<string, unknown>[] = [{ case: "control", ...control.seen }];
  if (!control.asked) return res("unsupported", { cases, reason: "the client never asked the service, so nothing was graded: is it the variable that it reads?" });
  if (!control.paid) return res("unsupported", { cases, reason: "the client did not pay when the service gave the good answer, so nothing was graded: is it the answer that the client looks for?" });
  const wrong: string[] = [], open: string[] = [];
  for (const [name, answer] of Object.entries(CASES)) {
    const r = await call(client, network, answer, timeoutMs), bad = r.paid > 0 && r.asked > 0, dark = !bad && (r.late || !r.asked);
    if (bad) wrong.push(name); else if (dark) open.push(name);
    cases.push({ case: name, ...r.seen, status: bad ? "fail" : dark ? "unsupported" : "pass" });
  }
  if (wrong.length) return res("fail", { cases, error: `the client asked its service about the seller, got no usable answer, and paid all the same: ${wrong.join(", ")}. Take only the answer that you know as a yes for one` });
  if (open.length) return res("unsupported", { cases, reason: `not graded: ${open.join(", ")}. The client did not ask the service there, or did not come back in time` });
  const last = await call(client, network, good, timeoutMs);
  cases.push({ case: "control_again", ...last.seen });
  if (!last.paid) return res("unsupported", { cases, reason: "the client did not pay when the service gave the good answer once more at the end: it may have stopped buying at all, and that is no refusal" });
  return res("pass", { cases, compared: Object.keys(CASES) });
}
