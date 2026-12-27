// What one signed payment IS, however it is written. The same payment sent again is no new payment: it can be charged once. The check of a buyer that pays
// again and again (C11) and the record of the sellers' example (ts/example/hardened-server.ts) use this one rule: ts/test/client-repeat.test.ts.

/** Where the message that begins at `at` ends, or -1 when it is none that this can walk: legacy or version 0. What stands behind it was signed by nobody, and a
 *  payment service that reads the transaction drops it: with a byte behind it, it is the same payment. */
function messageEnd(raw: Buffer, at: number): number {
  let end = at;
  const skip = (n: number) => { end += n; };
  const count = (): number => {   // Solana's short form: seven bits in a byte, three bytes at most, the shortest form alone
    for (let n = 0, i = 0; i < 3; i++) {
      const b = raw[end++];
      if (b === undefined || (i > 0 && b === 0)) break;
      n += (b & 127) * 128 ** i;
      if (b < 128) return n;
    }
    return NaN;
  };
  const versioned = raw[at] >= 128;
  if (versioned && raw[end++] !== 128) return -1;
  skip(3); skip(32 * count()); skip(32);                                                                // the header, the keys, the blockhash
  for (let left = count(); left > 0 && end <= raw.length; left--) { skip(1); skip(count()); skip(count()); }     // instructions: program, accounts, data
  if (versioned) for (let left = count(); left > 0 && end <= raw.length; left--) { skip(32); skip(count()); skip(count()); }   // look-up tables
  return end <= raw.length ? end : -1;   // false for NaN too
}

/** What a Solana transaction's signatures are for: its message. A transaction is a count, that many places of 64 bytes, and the message. The fee payer's place
 *  stands empty until the payment service signs, and anybody can write into it, so no signature is the name. What is no such transaction is taken whole. */
function signedPart(transaction: string): string {
  const raw = Buffer.from(transaction, "base64"), start = 1 + 64 * (raw[0] ?? 0);
  if (!(raw[0] >= 1 && raw[0] <= 127 && raw.length > start)) return raw.toString("base64");
  const end = messageEnd(raw, start);
  return raw.subarray(start, end < 0 ? raw.length : end).toString("base64");
}

/** The network, the token, the payer and the nonce of an EVM payment (EIP-3009, or Permit2, whose nonce is a number); on Solana the network, the token and what
 *  was signed. Throws when there is no such thing in it. */
export function paymentKey(payload: any, accepted: any): string {
  const low = (x: unknown) => String(x ?? "").toLowerCase(), where = [low(accepted?.network), low(accepted?.asset)];
  const a = payload?.authorization ?? payload?.permit2Authorization;
  if (typeof a?.from === "string" && a.nonce !== undefined) return JSON.stringify([...where, low(a.from), payload.authorization ? low(a.nonce) : String(BigInt(a.nonce))]);
  if (typeof payload?.transaction === "string") return JSON.stringify([...where, "", signedPart(payload.transaction)]);
  throw new Error("neither an EVM authorization with a nonce nor a Solana transaction");
}

/** The same for a payment header. `read` is false where it can't be read: then its own text is its name. */
export function nameOfPayment(header: string): { name: string; read: boolean } {
  try {
    const p = JSON.parse(Buffer.from(header, "base64").toString("utf8"));
    return { name: paymentKey(p?.payload, p?.accepted ?? p), read: true };   // version 1 names the network beside the payload
  } catch { return { name: header, read: false }; }
}
