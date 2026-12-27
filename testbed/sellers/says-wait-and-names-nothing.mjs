// Sound, and called faulty by R18 of 2.1.0: a payment that comes again within half a minute after it was sold is told to wait (429 and Retry-After), and the answer doesn't name it.
// It is charged nothing more, and after that it gets the answer it bought. A payment that isn't final is named, as the shop by hand does.
import { startShop } from "../lib/shop.mjs";
await startShop({ late: "wait" });
