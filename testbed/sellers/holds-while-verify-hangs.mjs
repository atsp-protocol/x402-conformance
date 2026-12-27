// Sound, and called faulty by R27 of earlier releases: while the first look at a payment hangs, the same payment is refused at once.
import { startShop } from "../lib/shop.mjs";
await startShop({ holds: true });
