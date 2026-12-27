// What an answer without goods says. A check that sends a payment nobody may use, and looks whether it is refused, compares nothing when the server only fell
// over, was busy or said nothing: that is no refusal, and no pass. The one list for it, for every check that asks a server a second time.
import { doubleTransaction, type Double } from "./double.js";

export interface AboutTheAnswer {
  /** The request went into an MCP session. There a 404 means that the session is not known (MCP, Streamable HTTP, Session Management), so the call was never looked
   *  at; on a route it is a plain no. */
  inASession?: boolean;
  /** The request went to the very address where something was sold a moment ago. A shop that has just sold there doesn't refuse with "no such thing", so a 404 is no
   *  word there; 410, "gone", is said on purpose and stays a no. At another address or by another method a 404 is a plain no. */
  paidAddress?: boolean;
  /** The payment service was asked about THIS payment after it was sent, and said no (`saidNo` below). Then a 5xx behind it is the server's refusal, badly told. */
  refusedByService?: boolean;
}

/** Whether an HTTP status says nothing on the payment that was sent: no answer at all (0), a redirect or another status below 400 that is no 2xx, a 5xx, and
 *  408, 425 and 429, which say "too slow", "too early" and "too often". Every other 4xx is a plain refusal. Where the payment service said no to this payment, only
 *  silence is no word. What the service GRANTED is not asked here: the caller looks at that first, for a payment settled twice is a fault behind any status. */
export function noWord(status: number, { inASession = false, paidAddress = false, refusedByService = false }: AboutTheAnswer = {}): boolean {
  if (refusedByService) return status === 0;
  return status < 200 || (status >= 300 && status < 400) || status >= 500 || status === 408 || status === 425 || status === 429 || ((inASession || paidAddress) && status === 404);
}

/** 408, 425 and 429: "too slow", "too early", "too often". The one list for the checks that ask how a refusal is TOLD: there an error or silence is the
 *  fault itself, and a limit alone is no word. */
export const isLimit = (status: number): boolean => status === 408 || status === 425 || status === 429;

/** How a report names an answer that is no word. */
export const answered = (status: number): string => (status === 0 ? "no answer came" : `HTTP ${status}`);
/** Whether an answer hands something over: a 2xx with a body, or with the name of the settlement (an action that sells by 204 names it). An empty 2xx without a name is
 *  neither the earlier result nor a refusal. */
export const handsOver = (status: number, body: string, named: boolean): boolean => status >= 200 && status < 300 && (body.length > 0 || named);
/** Why an empty one is not graded. */
export const EMPTY = "The answer was a 2xx with nothing in it and without the settlement's name, so it is neither the earlier result nor a refusal: look at what your server hands out there";

/** Why a check gives no pass for such answers. */
export const NO_WORD = "An error, a limit, silence, or a 404 where the same address has just sold, is no word on the payment, so nothing was compared and this is no pass";

/** Whether the stand-in has said a clear no to this payment since `since`, which is `double.noes.length` from before it was sent. Its number of calls would not do: with
 *  requests side by side another payment may be the one it was asked about. */
export const saidNo = (double: Pick<Double, "noes">, payload: unknown, since: number): boolean => double.noes.slice(since).includes(doubleTransaction(payload));
