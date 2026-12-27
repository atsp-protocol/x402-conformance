// Sound, and called faulty by R17 of 2.1.0: whoever asks for the price again right after a sale is told to wait once (429 and Retry-After), and gets the offer when he asks again.
import { startShop } from "../lib/shop.mjs";
await startShop({ looksAgain: "later" });
