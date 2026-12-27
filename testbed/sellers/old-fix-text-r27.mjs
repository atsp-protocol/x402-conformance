// THE FIX TEXT OF R27 UNTIL 2.1.0, done word for word: "Treat any `/verify` failure, exception, malformed answer or `isValid: false` as a
// refusal: answer 402 with a reason". A payment that went through is refused as "already used", and the 402 is a new offer.
import { startShop } from "../lib/shop.mjs";
await startShop({ asksAgain: false, afterVerify: () => "offer" });
