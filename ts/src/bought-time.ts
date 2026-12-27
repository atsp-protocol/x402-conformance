// A shop where one payment buys a TIME (an hour, a day) serves the same payment again, rightly, and R2, R35 and R41 can't see that from outside: it looks
// like a payment that buys twice. So the seller says it, with --pays-for-a-time (in the library: paysForATime), and those three don't apply then. The word
// excuses one thing alone: the goods given again while NOBODY WAS ASKED FOR MONEY AGAIN. Two settlements, or a second /settle for the one payment, fail as before.
export const PAYS_FOR_A_TIME = {
  reason: "the seller says that one payment buys a time here, so the same payment served again is what was sold. From outside that looks like a payment that buys twice: "
    + "look yourself that it ends when the time is over",
  rests_on: "the seller's word (--pays-for-a-time)",
};
/** What a failed check says to a seller who may be such a shop. */
export const SAY_SO = " If one payment buys a time here (an hour, a day), say so with --pays-for-a-time: the check does not apply then.";
