// TWO FAULTS, on purpose: a shared cache may keep the paid answer, and copies of one payment that come at once are each settled.
import { startShop } from "../lib/shop.mjs";
await startShop({ reserves: false, headers: { "cache-control": "public, max-age=60" } });
