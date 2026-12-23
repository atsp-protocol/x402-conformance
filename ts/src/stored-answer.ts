// XC-398. When a server serves more than one copy of one signed payment, that is right in one case: it answers the copies from
// its record of the answer the payment bought. R2 (one copy after the other) and R35 (eight at once) ask the same three things,
// and they hold together or the check fails:
// 1. No further call to /settle was made for a copy after the first, and the copies caused exactly one settlement between them.
//    An answer from the record of an EARLIER payment is not one: this payment then settled nothing.
// 2. Every served copy, the first one too, carries a PAYMENT-RESPONSE that names that settlement.
// 3. Every served body is byte for byte the first one.
import { createHash } from "node:crypto";
import { decodePaymentResponseHeader } from "@x402/core/http";

/** One served copy: the hash of its body's bytes, and the transaction its PAYMENT-RESPONSE names. */
export interface Copy { digest: string; tx: string | null }

export const digestOf = (body: Uint8Array): string => createHash("sha256").update(body).digest("hex");
/** The transaction a PAYMENT-RESPONSE header names, or null when there is none to read. */
export function namedTransaction(header: string | null | undefined): string | null {
  if (!header) return null;
  try { return String((decodePaymentResponseHeader(header) as any)?.transaction ?? "") || null; } catch { return null; }
}

/** What is wrong with serving these copies, one line for each condition that does not hold; empty when the answer came from the
 * record. `settled` are the transactions of the settlements the copies caused, `calls` their calls to /settle, all copies counted. */
export function notFromTheRecord(copies: Copy[], settled: string[], calls: number): string[] {
  const out: string[] = [];
  if (settled.length === 0) out.push("this payment settled nothing, so what was served was not bought by it");
  else if (settled.length > 1) out.push(`one payment was settled ${settled.length} times`);
  if (calls > 1) out.push(`the server called /settle ${calls} times for one payment`);
  if (settled.length === 1 && copies.some((c) => c.tx !== settled[0])) out.push("a served answer does not name the one settlement");
  if (copies.some((c) => c.digest !== copies[0].digest)) out.push("a second served answer is not the first one, byte for byte");
  return out;
}

/** Beside a pass with more than one served copy: what it means for the owner, and what this check cannot see. */
export const FROM_THE_RECORD = {
  answered_from_record: true,
  advice: "Whoever holds the signed payment can get this answer again. Limit it: let the stored answer end after a time, and bind the record to the request.",
  not_seen: "A handler that ran again and gave the same bytes cannot be told from a record. An answer that carries a time or a counter would show it.",
};
