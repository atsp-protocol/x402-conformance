// A sound shop whose route takes POST alone and answers a GET with 200 and a word about itself. Asked by GET it fails: no price is named.
import { startShop } from "../lib/shop.mjs";
await startShop({ method: "POST", otherwise: 200 });
