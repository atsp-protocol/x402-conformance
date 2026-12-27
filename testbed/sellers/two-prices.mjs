// ONE FAULT: one offer names two prices, the amount and version 1's maxAmountRequired, and they differ.
import { OFFER, startShop } from "../lib/shop.mjs";
await startShop({ offers: [{ ...OFFER, maxAmountRequired: "20000" }] });
