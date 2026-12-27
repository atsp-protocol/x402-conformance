// Sound, and called faulty by R15 from 1.5.0 to 2.1.0: its offer names the flow "upfront", so the payment is settled before the handler runs. Where the
// handler fails, the answer names the transaction in PAYMENT-RESPONSE, and the same payment may ask again without a second settlement.
import { OFFER, startShop } from "../lib/shop.mjs";
// A settlement that failed, or gave no clear word, keeps the payment open: 409 with the reason, which R19 failed up to 2.1.0.
await startShop({ upfront: true, offers: [{ ...OFFER, extra: { ...OFFER.extra, paymentFlow: "upfront" } }], paths: ["/paid", "/fail", "/throws"],
  makes: (path, sale) => { if (path === "/throws") throw new Error("the handler threw"); return path === "/fail" ? { status: 500, body: { error: "the handler failed" } } : { status: 200, body: { content: "paid content", sale } }; } });
