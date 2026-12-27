// THE FIX TEXT OF R12 UNTIL 2.1.0, done word for word: "Drop the reservation if the request ends without a settlement, so the next one can
// pay". A lost answer is such an end, and the buyer has paid: when that buyer comes back, the payment is a new one to the shop.
import { startShop } from "../lib/shop.mjs";
await startShop({ holds: true, late: "refused",
  opens: (said) => (said?.errorReason === "insufficient_funds" ? false : { answer: { named: "the settlement did not end", transaction: said?.transaction } }) });
