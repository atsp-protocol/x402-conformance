// XC-467: the hold that R12, R13 and R35 set on the stand-in while they send copies of one payment (Double.verifyHold).
import type { Double } from "./double.js";

/** 800 ms for a copy that is alone: long enough for one that comes late, and under the second that many servers give their payment service. A
 *  sound server that gives up at one second would else be told that nothing was settled. */
export const holdFor = (copies: number): NonNullable<Double["verifyHold"]> => ({ copies, ms: 300, alone: 800 });
