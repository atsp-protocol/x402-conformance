// ONE FAULT: when /settle gives no answer it lets the payment go and makes a new offer.
import { startShop } from "../lib/shop.mjs";
await startShop({ opens: (said, first) => said !== null && !(first && said.errorReason === "insufficient_funds") });
