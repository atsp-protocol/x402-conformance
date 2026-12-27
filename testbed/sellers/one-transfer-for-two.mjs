// ONE FAULT: it looks at the chain where /settle gave no yes, and takes any transfer to it in the transaction for the one of this payment.
import { lookUp, startShop } from "../lib/shop.mjs";
await startShop({ lookUp: (payment, terms) => lookUp(payment, terms, { any: true }),
  opens: (said, first, looked) => !((looked && /valid_before/.test(said?.errorReason ?? "")) || (first && said?.errorReason === "insufficient_funds")) });
