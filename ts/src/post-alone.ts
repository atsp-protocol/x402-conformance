// XC-462: what a GET's answer says of a route that may be paid on POST alone. Two agents stopped there in one day: the GET is answered 404, 405 or
// with the start page, and nothing said how to ask otherwise. Read from the answer in hand: nothing is sent, since a POST can change something on a
// server that isn't ours. The words are the suite's own; src/x402conf/post_alone.py says the same.
import { isLoopback } from "./pace.js";

interface Said { status: number; headers: Record<string, string | undefined>; body: string; url?: string; /** Whether the WHOLE body was JSON, where `body` is a part of it. */ json?: boolean }

export const isJson = (text: string): boolean => { try { JSON.parse(text); return true; } catch { return false; } };

/** The same word means two things: `live` in Python asks a payment service, `live` here asks a paid route. Whoever gives one the other's
 * address is told which command is meant, from the answer in hand. src/x402conf/post_alone.py says the same. */
export const A_PAYMENT_SERVICE = "This is a payment service's list of what it supports (kinds), not a paid route: `x402conf live FACILITATOR_URL` "
  + "(the Python package) asks that service, S0 to S4; give it the address without /supported.";
export const LIVE_ASKS_A_ROUTE = "`x402conf-svm live` asks a paid route. If this address is a payment service's, the command is "
  + "`x402conf live FACILITATOR_URL` (the Python package), S0 to S4.";
export function paymentServiceHint(a: Said): string | undefined {
  try {
    const kinds = a.status === 200 ? JSON.parse(a.body)?.kinds : undefined;
    return Array.isArray(kinds) && kinds.some((k) => typeof k?.scheme === "string" && typeof k?.network === "string") ? A_PAYMENT_SERVICE : undefined;
  } catch { return undefined; }
}
/** For live alone: an answer that is neither a 402 nor an error or a limit may come from an address of the other kind. */
export const liveHint = (status: number): string | undefined =>
  status >= 200 && status < 500 && ![401, 402, 403, 408, 425, 429].includes(status) ? LIVE_ASKS_A_ROUTE : undefined;

export function postAloneHint(a: Said, method = "GET"): string | undefined {
  if (method.toUpperCase() !== "GET") return undefined;
  const names = (a.headers.allow ?? "").split(",").some((m) => m.trim().toUpperCase() === "POST");
  const seen = a.status === 404 ? "This route answered 404 to a GET: the path may be wrong, or the route takes POST alone."
    : a.status === 405 && names ? "This route answered 405 to a GET and names POST among the methods it takes: it may take POST alone."
    : a.status === 200 && a.headers["payment-required"] === undefined && !(a.json ?? isJson(a.body)) ? "This route answered 200 to a GET with something that is neither JSON nor an offer: it may take POST alone."
    : undefined;
  if (!seen) return undefined;
  let away = false;
  try { away = !!a.url && !isLoopback(a.url); } catch { away = false; }
  return `${seen} If it does, ask it that way: resource --method POST --body FILE, with the JSON it reads in the file; probe takes the same two options.`
    + (away ? " Off loopback both need --operator-permission REF, the operator's written permission." : "") + " This run sent no POST.";
}
