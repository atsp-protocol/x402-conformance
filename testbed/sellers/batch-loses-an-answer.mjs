// Sound, and called faulty by B1, B2 and B3 of 2.1.0: it takes the second voucher of each channel and charges for it, and the connection breaks before the answer is out.
// The buyer's next voucher then has the wrong amount, and the shop's 402 tells him what was charged, so that he can go on.
import { startBatchShop } from "../lib/batch.mjs";
startBatchShop({ loses: (n) => n === 2 });
