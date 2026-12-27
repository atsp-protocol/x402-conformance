// ONE FAULT: the amount is written with a leading zero.
import { OFFER, startShop } from "../lib/shop.mjs";
await startShop({ offers: [{ ...OFFER, amount: "010000" }] });
