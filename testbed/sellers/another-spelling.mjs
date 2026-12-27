// ONE FAULT: it knows a payment by the text of its header, so the same payment with its members in another order is a new one to it.
import { startShop } from "../lib/shop.mjs";
await startShop({ nameOf: (_payment, header) => header });
