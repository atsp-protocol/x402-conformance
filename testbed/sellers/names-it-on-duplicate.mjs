// Sound, and called faulty by R18 of 2.1.0: it can't look at the chain, so on "duplicate" it answers 409, names the payment and serves nothing.
import { startShop } from "../lib/shop.mjs";
await startShop({ late: "refused" });
