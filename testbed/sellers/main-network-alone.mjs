// Nothing to grade: it offers a main network alone, and the suite pays on none.
import { OFFER, startShop } from "../lib/shop.mjs";
await startShop({ offers: [{ ...OFFER, network: "eip155:8453" }] });
