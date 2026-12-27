// THE FIX TEXT OF R20d UNTIL 2.1.0, done word for word: "hold it with a reservation and drop the reservation when the verification or the
// settlement fails. A second try then runs as a first one". After a lost answer it isn't one: the buyer has paid.
import { startShop } from "../lib/shop.mjs";
await startShop({ opens: (said) => (said?.errorReason === "insufficient_funds" ? false : { answer: { named: "the settlement failed", transaction: said?.transaction } }) });
