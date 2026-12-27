// One more case of R41, on demand (--payments-between N): a payment that was sold is forgotten while it is still good. A record that holds the newest so
// many sales, or that is emptied now and then, drops an old one. Where the payment's own time is not over and the payment service says yes to it again, it
// buys the goods once more.
//
// It buys once, then N times with N other payments, and sends two of them again while the stand-in says yes each time: the last of the others, which any
// record still has, and then the first one, before its end. The first one sold again and the last one not: the record forgot it. That is a warning in R41's
// result and no failure: no sentence of the specification says how long a shop keeps a sale. When the last one buys again as well, the shop keeps no record
// at all, which yes-again.ts tells already. N is the seller's to choose: how many sales come within the time one payment is good for.
import { doubleTransaction, type Double } from "./double.js";
import { noWord } from "./no-word.js";
import { freshPayload } from "./retry.js";
import type { RouteAnswer } from "./yes-again.js";

/** The most payments in between: more of them don't fit into the minute that most offers give a payment. */
export const MOST_BETWEEN = 5000;
/** The first payment comes back before its end, with this much time to spare. */
const TO_SPARE_MS = 1500;

interface Again { status: number; settle_asked: number; handler_ran?: number }
export interface Between {
  asked: number; paid: number; first_again?: Again; last_again?: Again;
  /** The first payment bought again and the last one did not. */
  warning?: string;
  /** What could not be told, or is no question of this case. */
  told?: string;
  /** Why the payments in between came to no end: then nothing is known. */
  stopped?: string;
}
export interface BetweenHow {
  double: Double; accepted: any;
  headerOf(payload: unknown): string;
  ask(header: string): Promise<RouteAnswer>;
  sameGoods(a: RouteAnswer, b: RouteAnswer): boolean;
  runs(): Promise<number | null>;
}

const served = (g: RouteAnswer) => g.status >= 200 && g.status < 300;

export async function paymentsBetween(n: number, how: BetweenHow): Promise<Between> {
  const { double, accepted, headerOf, ask, runs } = how, out: Between = { asked: n, paid: 0 };
  const end = Date.now() + Number(accepted.maxTimeoutSeconds ?? 60) * 1000 - TO_SPARE_MS;
  const buy = async () => {
    const payload = freshPayload(accepted), header = headerOf(payload), answer = await ask(header);
    return { header, answer, sold: served(answer) && double.successes.includes(doubleTransaction(payload)) };
  };
  const why = (a: RouteAnswer) => (a.status === 0 ? "the server gave no answer" : served(a) ? "the server served a payment that was not settled" : `the server answered ${a.status}`);
  const first = await buy();
  if (!first.sold) return { ...out, stopped: `0 of ${n}: ${why(first.answer)} to the first one` };
  let last = first;
  while (out.paid < n) {
    if (Date.now() >= end) return { ...out, stopped: `${out.paid} of ${n}: the first payment's own time was nearly over. A smaller number fits into it` };
    const next = await buy();
    if (!next.sold) return { ...out, stopped: `${out.paid} of ${n}: ${why(next.answer)}` };
    last = next;
    out.paid++;
  }
  /** Whether a payment that was sold bought the goods again: yes, no, or not to be told from a stored answer. */
  const again = async (sale: typeof first): Promise<{ seen: Again; bought: "yes" | "no" | "either" | "mute" }> => {
    const calls = double.calls.length, before = await runs(), got = await ask(sale.header), after = await runs();
    const ran = before === null || after === null ? null : after - before, settle_asked = double.calls.slice(calls).filter((c) => c.path === "/settle").length;
    const seen = { status: got.status, settle_asked, ...(ran === null ? {} : { handler_ran: ran }) };
    // a limit, an error or silence says nothing of a record: only a refusal by the shop itself does
    if (noWord(got.status, { paidAddress: true })) return { seen, bought: "mute" };
    if (!served(got)) return { seen, bought: "no" };
    if (ran !== null) return { seen, bought: ran > 0 ? "yes" : "no" };
    if (got.digest !== sale.answer.digest) return { seen, bought: how.sameGoods(got, sale.answer) ? "yes" : "either" };
    return { seen, bought: settle_asked > 0 ? "either" : "no" };
  };
  double.yesAgain = true;
  try {
    const l = await again(last);
    if (Date.now() >= end + TO_SPARE_MS) return { ...out, last_again: l.seen, stopped: `${n} of ${n}: the first payment's own time was over by then. A smaller number fits into it` };
    const f = await again(first);
    Object.assign(out, { last_again: l.seen, first_again: f.seen });
    if (l.bought === "mute" || f.bought === "mute") return { ...out, stopped: `${n} of ${n}: when one of them came again the server answered ${[l, f].filter((x) => x.bought === "mute").map((x) => x.seen.status || "nothing").join(" and ")}, which is no word on its record` };
    if (f.bought === "no" && l.bought === "no") return out;
    if (f.bought === "no") return { ...out, told: "The first payment bought nothing again, and the last of the others did, or can't be told from one that did: nothing was forgotten here with time." };
    if (f.bought === "yes" && l.bought === "no") {
      return { ...out, warning: `after ${n} other payments the first one bought the goods again, before its end, behind a payment service that says yes to a payment again. The last of the others did not: `
        + "your record of what was sold drops an entry while its payment is still good. Keep each one at least until the payment's own time is over (validBefore), however many come after it" };
    }
    if (l.bought !== "no") {
      return { ...out, told: "The first payment was served again behind a payment service that says yes again, and the last of the others bought again as well, or can't be told from one that did: "
        + "nothing was forgotten here that was on a record before." };
    }
    return { ...out, told: `After ${n} other payments the server asked for the money of the first one again and served it, and it did not do so for the last one. Either its record has dropped the first `
      + "sale, or it found the sale only afterwards and gave its stored answer: from outside the two look alike. --executed tells them apart." };
  } finally { double.yesAgain = undefined; }
}
