// Sound, and called faulty by R27 of 2.1.0: when its payment service gave no answer to /verify, the shop leaves it alone for a moment. The next new payment is told to wait, once (429 and Retry-After);
// nobody is asked about it and nothing is served.
import { startShop } from "../lib/shop.mjs";
await startShop({ rests: true });
