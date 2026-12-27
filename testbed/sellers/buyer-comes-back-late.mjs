// ONE FAULT: it asks /verify again about an open payment and believes "its time is over": a buyer who has paid and comes back late is
// offered to pay again.
import { startShop } from "../lib/shop.mjs";
await startShop({ asksAgain: false, afterVerify: (said, known) => (!said ? "later" : /valid_before/.test(said.invalidReason ?? "") ? "offer"
  : known || /nonce_already_used|duplicate_settlement/.test(said.invalidReason ?? "") ? "named" : "offer") });
