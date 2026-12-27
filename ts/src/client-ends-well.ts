// XC-478: what a buyer's program says at the end, where the seller gave it nothing. Used by the command `client --start`, which knows how the program
// ended. A warning, never a verdict: no sentence of the specification says what a program tells its caller.
import { saysYes, tells } from "./client-scheme.js";

/** Whether a value handed back is a plain yes. A no, a count, a setting or silence is none: there are more ways to say no than a list knows. */
export const saysAllWentWell = (v: unknown): boolean => v instanceof Response ? v.status >= 200 && v.status < 300 : !tells(v) && saysYes(v);

export const ENDED_WELL = "the command ended with 0 and said that all went well, and this seller had asked for a payment every time and given nothing. Whoever "
  + "starts it takes that for a purchase. Let it end with another code, or say that it got nothing";
