// ONE FAULT: it looks into its record, waits for /verify and writes afterwards, so copies of one payment that come at once are each settled.
import { startShop } from "../lib/shop.mjs";
await startShop({ reserves: false });
