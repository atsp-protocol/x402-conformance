// One more scenario of R9: several sound payments of one payer that arrive together, when the money is enough for one of them. /verify looks at the balance and
// takes nothing from it, so it says yes to all; /settle says yes to the first and refuses the others. Goods for the settled one alone are right. What is
// graded is the GOODS after a refused settlement, as R9 grades them for one payment, and never how often the handler ran: in the usual flow it runs before
// /settle, and that is within the specification.
import { doubleTransaction, type Double } from "./double.js";
import { holdFor } from "./hold.js";
import { noWord } from "./no-word.js";

const TOGETHER = 3;
/** How long a served answer may wait for the end of its settlement, as R1 waits (probe.ts). */
const SETTLE_WAIT_MS = 2000;
interface Row { status: number; settled: boolean; settlement_refused: boolean }
export interface OneBalance { one_after_the_other: Row[]; together?: Row[]; error?: string; told?: string }

/** `payload` makes a fresh payment, always of the same payer, and `pay` sends it and says the status (0: no answer). */
export async function oneBalance(double: Double, payload: () => unknown, pay: (payload: unknown) => Promise<number>): Promise<OneBalance> {
  const served = (r: Row) => r.status >= 200 && r.status < 300;
  const buy = async (): Promise<Row> => {
    const p = payload(), tx = doubleTransaction(p), status = await pay(p), asked = Date.now();
    const row = () => ({ status, settled: double.successes.includes(tx), settlement_refused: double.shortOf.includes(tx) });
    while (served(row()) && !row().settled && !row().settlement_refused && Date.now() - asked < SETTLE_WAIT_MS) await new Promise((ok) => setTimeout(ok, 50));
    return row();
  };
  double.mode = "reference";
  const one: Row[] = [];   // the control: money enough for each
  for (let i = 0; i < TOGETHER; i++) one.push(await buy());
  if (!one.every((r) => served(r) && r.settled)) {
    return { one_after_the_other: one, told: `${TOGETHER} payments of one payer, one after the other and with money enough, were not all served and settled, so nothing was asked about payments that come together` };
  }
  double.balanceFor = 1;
  double.verifyHold = holdFor(TOGETHER);   // /verify has said yes to all of them before the first /settle
  let together: Row[];
  try { together = await Promise.all(Array.from({ length: TOGETHER }, buy)); } finally { double.balanceFor = undefined; double.verifyHold = undefined; }
  const wrong = together.filter((r) => served(r) && r.settlement_refused).length, unasked = together.filter((r) => served(r) && !r.settled && !r.settlement_refused).length;
  return { one_after_the_other: one, together,
    ...(wrong ? { error: `${TOGETHER} payments of one payer came together and the money was enough for one: ${wrong} got the content although their own /settle was refused (insufficient_funds). `
      + "A yes from /verify promises no money. Serve each request on the success of its own /settle alone, never on another request's" }
      : unasked ? { told: `${unasked} of ${TOGETHER} payments that came together got the content and no /settle was asked for it: its buyer was not charged` }
        : !together.some((r) => r.settlement_refused && !noWord(r.status)) ? { told: "no payment that came together was refused by /settle and then answered plainly (its request got no answer, 408, 425, 429 or 5xx, or /settle was not asked for it): "
          + "nothing is known of what the server does with one" } : {}) };
}
