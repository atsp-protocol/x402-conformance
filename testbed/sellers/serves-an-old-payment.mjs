// ONE FAULT: a payment that was sold comes again a second and a half later and buys the goods once more.
import { startShop } from "../lib/shop.mjs";
await startShop({ late: "anew" });
