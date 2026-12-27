// Nothing for P5 to look at: the one offer is of a scheme that P5 has no rule for.
import { OFFER, startShop } from "../lib/shop.mjs";
await startShop({ offers: [{ ...OFFER, scheme: "a-scheme-of-its-own" }] });
