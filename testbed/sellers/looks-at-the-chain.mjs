// Sound. The shop beside one-transfer-for-two.mjs: it looks at the chain and takes only the transfer that this payment's nonce was used for.
import { lookUp, startShop } from "../lib/shop.mjs";
await startShop({ lookUp: (payment, terms) => lookUp(payment, terms),
  opens: (said, first, looked) => !((looked && /valid_before/.test(said?.errorReason ?? "")) || (first && said?.errorReason === "insufficient_funds")) });
