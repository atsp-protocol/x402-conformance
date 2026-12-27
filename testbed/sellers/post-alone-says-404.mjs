// A sound shop whose route takes POST alone and answers a GET with 404. Asked by GET, nothing can be graded, and the run has to say so.
import { startShop } from "../lib/shop.mjs";
await startShop({ method: "POST", otherwise: 404 });
