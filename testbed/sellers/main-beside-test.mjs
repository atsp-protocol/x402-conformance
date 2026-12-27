// Sound. A shop that is open for business: it offers a main network beside the test network that it is paid on here.
import { OFFER, startShop } from "../lib/shop.mjs";
await startShop({ offers: [{ ...OFFER, network: "eip155:8453" }, OFFER] });
