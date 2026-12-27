// ONE FAULT: its offer is so long that the header passes the 8 KB that common clients take (a warning).
import { OFFER, startShop } from "../lib/shop.mjs";
await startShop({ offers: [{ ...OFFER, extra: { ...OFFER.extra, note: "n".repeat(7000) } }] });
