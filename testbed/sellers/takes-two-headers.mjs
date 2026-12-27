// ONE FAULT: a request with two payment headers is served for the first one.
import { startShop } from "../lib/shop.mjs";
await startShop({ many: "first" });
