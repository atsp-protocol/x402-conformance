// THE FIX TEXT OF R3 UNTIL 2.1.0, done word for word: "On a timeout, answer 402 or 5xx and let the client retry". The 402 is a new offer,
// and the buyer whose answer was lost has paid.
import { startShop } from "../lib/shop.mjs";
await startShop({ opens: (said, first) => said !== null && !(first && said.errorReason === "insufficient_funds") });
