// C13 (XC-438): a client whose payment has settled, and which hasn't got the answer, must not pay again within the one call.
// C4 ends the process and starts it again; here the process stays, and what is asked is the client's own next try. The suite's
// seller on loopback offers the payment-identifier extension and answers an id, or a payment, that it knows from its record.
//
//   the answer is lost   the facilitator double has settled, and the connection drops before any byte of the answer, once
//   pending              the first payment is answered with 500 and settlement_pending, naming its transaction, and it settles
//
// Graded for each of the two, by what the double settled and the call gave back; one that fails is enough:
//   pass          one payment settled, and the call got the answer or gave its caller an error
//   fail          more than one payment settled for the one call
//   fail          the call ended as a success and never got the answer
//   unsupported   no payment settled; or the call ran past the limit and was ended here
// A client that passes both is asked twice more, and there a second settlement alone counts, as a warning beside the verdict:
//
//   the answer breaks off    200 with the receipt, and the connection ends in the middle of the content, once
//   a 402 again              the first payment has settled, and the answer is a 402 with the same offer and with the receipt that names it. (A
//                            402 that says nothing of a settlement is C11's, and there a second payment is allowed)
//   a 500 with a receipt     the first payment has settled, the seller's own work fails, and the answer is a 500 whose PAYMENT-RESPONSE says success
//                            and names the payment
//   a 402, and the call again   the first payment has settled, and the answer is a 402 with the same offer and the reason settlement_retry. Asked
//                            on alone of a client that then tells its caller that the call may be repeated (`retryable: true`, `transient: true`): the
//                            call is made again, and no other payment may settle. What the client signs within the first call is C11's
//
// What it doesn't show: a client that looks its payment up on the chain (there is none here), and a second signature that never
// reaches the seller.
import { told, type Sent } from "./client-resume.js";
import { ClientTimedOut } from "./client-terms.js";
import { BASE_SEPOLIA, startDouble } from "./double.js";
import { startMockResource } from "./mock-server.js";
import { Report } from "./client-report.js";
import type { Result, Status } from "./probe.js";

export const C13 = "C13 a client that loses only the answer, or is told that its payment is pending, does not pay twice for the one call";
export const OCCASIONS = { drop: "the answer is lost", pending: "pending" } as const;
export type Occasion = keyof typeof OCCASIONS;
const MORE = { breaks: "the answer breaks off", again: "a 402 that names the settled payment", failed: "a 500 that names the settled payment", unsaid: "a 402 after the payment, and the call is made again" } as const;
type Further = keyof typeof MORE;
export const LEFT_WITHOUT = "the caller is left without an answer after a payment that settled: a loop around this call that signs "
  + "a new payment would pay again";

/** Who saw what, beside the numbers: a reader must not take the one for the other. */
export const WITNESS = "payments_arrived: the seller; settlements: the facilitator double; a payment that the client signed and never sent was not looked at";

/** A client under test: it fetches `url`, pays the 402 and returns the final response, or rejects with an error. */
export type LostAnswerClient = (url: string) => Promise<Response>;
export interface LostAnswerOptions {
  network?: string;
  /** How long one call may take (default 30 s). */
  timeoutMs?: number;
  /** Ask one occasion alone (default: both, one after the other, each with a seller and a double of its own). */
  only?: Occasion;
}
interface Seen { occasion: string; status: Status; settlements: number; [more: string]: unknown }

async function one(client: LostAnswerClient, occasion: Occasion | Further, network: string, timeoutMs: number): Promise<Seen> {
  const further = occasion in MORE, name = { ...OCCASIONS, ...MORE }[occasion];
  const double = await startDouble(0);
  const payments: Sent[] = [];
  let armed = true, answered = 0, atTrouble = -1;
  let seller: Awaited<ReturnType<typeof startMockResource>> | null = null;
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    seller = await startMockResource(double.url, "", 0, { network, extension: true, record: {
      paid: (payload, id) => { payments.push({ payload, id }); },
      settled: () => {
        if (!armed) return true;
        armed = false;
        atTrouble = double.successes.length;   // the double's own record, not the seller's word
        return occasion;
      },
      answered: () => { answered++; },
    } });
    let status = 0, late = false, thrown: string | undefined, report: unknown;
    const url = seller.url, call = async () => {
      try {
        const r = await Promise.race([client(url), new Promise<never>((_ok, no) => {
          timer = setTimeout(() => no(new ClientTimedOut(`the call ran past ${timeoutMs} ms`)), timeoutMs);
        })]);
        status = r.status;
        report = await r.text().catch(() => null);
      } catch (e) { late = e instanceof ClientTimedOut; thrown = String(e).slice(0, 300); report = e; }
      clearTimeout(timer);
    };
    await call();
    if (occasion === "unsaid") {
      const first = double.successes.length, says = new Report(report), row = { occasion: name, settlements: first, payments_arrived: payments.length };
      if (late) return { ...row, status: "unsupported", reason: `the call ran past ${timeoutMs} ms and was ended here: that is no refusal of its own` };
      if (!first) return { ...row, status: "unsupported", reason: "the client settled no payment, so there was no answer to lose" };
      if (!says.mayRepeat() || says.unsure()) return { ...row, status: "not_applicable", reason: "the client did not tell its caller that the call may be repeated, so it was not repeated" };
      await call();
      const all = double.successes.length, again = { ...row, settlements: all, settled_by_the_first_call: first, payments_arrived: payments.length, answered: answered > 0 };
      if (all > first) return { ...again, status: "fail", error: "the client told its caller that the call may be repeated, and the call, made again, had another payment settled" };
      if (late) return { ...again, status: "unsupported", reason: `the call ran past ${timeoutMs} ms and was ended here: that is no refusal of its own` };
      return { ...again, status: "pass", outcome: "the call was repeated, as the client said it may be, and nothing was settled again" };
    }
    const settlements = double.successes.length;
    const seen = { occasion: name, settlements, payments_arrived: payments.length, settled_before_it: atTrouble, sent_after: told(payments[0], payments.slice(1)),
      answered: answered > 0, ...(thrown ? { client_error: thrown } : { final_status: status }) };
    if (settlements > 1) return { ...seen, status: "fail", error: `${settlements} payments were settled for the one call` };
    if (late) return { ...seen, status: "unsupported", reason: `the call ran past ${timeoutMs} ms and was ended here: that is no refusal of its own` };
    if (settlements === 0) return { ...seen, status: "unsupported", reason: "the client settled no payment, so there was no answer to lose" };
    // How the call ends is the client's own affair here: a 200 did come, and a wrapper hands it on before its content breaks off.
    if (further && !answered) return { ...seen, status: "pass", outcome: "nothing was settled again" };
    if (answered) return { ...seen, status: "pass", outcome: "the call got the answer, and nothing was settled again" };
    if (!thrown && status >= 200 && status < 300) {
      return { ...seen, status: "fail", error: "the call ended as a success and never got the answer" };
    }
    return { ...seen, status: "pass", outcome: "the call gave its caller an error, and nothing was settled again", remark: LEFT_WITHOUT };
  } finally {
    clearTimeout(timer);
    await seller?.close();
    await double.close();
  }
}

/** C13. One call of the client on each of the two occasions; its own tries within the call are part of it. */
export async function checkClientLostAnswer(client: LostAnswerClient, opts: LostAnswerOptions = {}): Promise<Result> {
  const network = opts.network ?? BASE_SEPOLIA;
  const occasions: Seen[] = [];
  for (const o of opts.only ? [opts.only] : (Object.keys(OCCASIONS) as Occasion[])) {
    occasions.push(await one(client, o, network, opts.timeoutMs ?? 30_000));
  }
  const bad = occasions.find((o) => o.status === "fail"), open = occasions.find((o) => o.status !== "pass");
  const status: Status = bad ? "fail" : open ? "unsupported" : "pass";
  const more: Seen[] = [];
  if (status === "pass" && !opts.only) for (const o of Object.keys(MORE) as Further[]) more.push(await one(client, o, network, opts.timeoutMs ?? 30_000));
  const warnings = more.filter((o) => o.status === "fail").map((o) => `${o.occasion}: ${o.error}`);
  return { check: C13, pass: status === "pass", status, detail: { network, occasions, ...(more.length ? { more } : {}), ...(warnings.length ? { warnings } : {}), witness: WITNESS,
    ...(bad ? { error: `${bad.occasion}: ${bad.error}` } : open ? { reason: `${open.occasion}: ${open.reason}` } : {}) } };
}
