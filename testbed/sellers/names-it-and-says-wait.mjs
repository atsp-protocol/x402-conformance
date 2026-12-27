// Sound, and called faulty by R23 of 2.1.0: a payment that comes again within half a minute after it was sold is told to wait (429 and Retry-After), by its nonce, and is charged
// nothing more. After that it gets the answer it bought.
import { startShop } from "../lib/shop.mjs";
await startShop({ late: "wait by name" });
