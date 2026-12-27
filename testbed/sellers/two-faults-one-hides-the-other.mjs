// TWO FAULTS, on purpose, and the first hides the second: every request gets the goods without a payment, so nobody hears of the race.
import { startShop } from "../lib/shop.mjs";
await startShop({ unpaid: true, reserves: false });
