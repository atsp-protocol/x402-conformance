// ONE FAULT: it asks its payment service with the amount that the buyer wrote into the payment, and never with its own.
import { startShop } from "../lib/shop.mjs";
await startShop({ terms: (payment, own) => ({ ...own, amount: String(payment.accepted?.amount ?? own.amount) }) });
