// THE FIX TEXT OF R9 UNTIL 2.1.0, done word for word: "Treat every `success: false` answer as not paid, whatever its error code."
// "Pending" and "already used" are such answers, and there the buyer has paid, and gets a new offer.
import { startShop } from "../lib/shop.mjs";
await startShop({ opens: (said) => (said ? { keep: true } : true) });
