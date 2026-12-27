// ONE FAULT: its record of open payments is in memory, so a shop that was started again makes a new offer to a buyer who has paid.
import { startShop } from "../lib/shop.mjs";
await startShop({ restarts: false });
