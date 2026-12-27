// ONE FAULT: PAYMENT-RESPONSE names a transaction that the shop made up, and not the one of the settlement.
import { startShop } from "../lib/shop.mjs";
await startShop({ late: "refused", receipt: (r) => ({ ...r, transaction: `0x${"ab".repeat(32)}` }) });
