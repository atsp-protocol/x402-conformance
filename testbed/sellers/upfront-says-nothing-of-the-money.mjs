// ONE FAULT: it settles before its handler runs, as its offer says, and where the handler fails its answer says nothing of the money that moved.
import { OFFER, startShop } from "../lib/shop.mjs";
// A settlement that failed for good is answered 402; one without a clear word keeps the payment open.
await startShop({ upfront: true, opens: (said, first) => !(said?.errorReason === "invalid_transaction_state" || (first && said?.errorReason === "insufficient_funds")), offers: [{ ...OFFER, extra: { ...OFFER.extra, paymentFlow: "upfront" } }], paths: ["/paid", "/fail", "/throws"], failed: () => undefined,
  makes: (path, sale) => { if (path === "/throws") throw new Error("the handler threw"); return path === "/fail" ? { status: 500, body: { error: "the handler failed" } } : { status: 200, body: { content: "paid content", sale } }; } });
