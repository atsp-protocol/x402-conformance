// Sound, and called faulty by R19 of 2.1.0: a settlement that failed takes the handler's connection to its store with it, so the next handler that runs stumbles over it, once. The offer names the flow
// "upfront", so that buyer has paid: the answer is a 500 that names the transaction, and the same payment gets the goods when it comes again, without a second settlement.
import { OFFER, startShop } from "../lib/shop.mjs";
let gone = false;
await startShop({ upfront: true, offers: [{ ...OFFER, extra: { ...OFFER.extra, paymentFlow: "upfront" } }],
  // the transaction failed on the chain: nobody was charged, so that buyer hears the reason and gets the offer again
  opens: (said, first) => { const failed = said?.errorReason === "invalid_transaction_state"; gone ||= failed; return !failed && !(first && said?.errorReason === "insufficient_funds"); },
  makes: (_path, sale) => { if (gone) { gone = false; throw new Error("the connection to the store is gone"); } return { status: 200, body: { content: "paid content", sale } }; } });
