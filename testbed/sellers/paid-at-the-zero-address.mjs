// ONE FAULT: it is paid at the zero address, where every payment is lost.
import { OFFER, startShop } from "../lib/shop.mjs";
await startShop({ offers: [{ ...OFFER, payTo: `0x${"0".repeat(40)}` }] });
