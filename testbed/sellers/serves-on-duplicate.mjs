// ONE FAULT: it takes "duplicate" and "already used" for "paid" and serves. The words say that a payment was seen, not that it reached us.
import { startShop } from "../lib/shop.mjs";
const seen = (said) => /nonce_already_used|duplicate_settlement/.test(said?.errorReason ?? said?.invalidReason ?? "");
await startShop({ opens: (said, first) => (seen(said) ? "goods" : !(first && said?.errorReason === "insufficient_funds")),
  afterVerify: (said) => (seen(said) ? "goods" : said ? "offer" : "later") });
