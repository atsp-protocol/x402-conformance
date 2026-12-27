// Sound, and called faulty by B1 to B3 of 2.1.0: it sells by batch-settlement and looks at each voucher itself before it asks its payment service. The channel's id
// is the hash of its configuration, and the signature is the payer's, in the one form that the contract can recover. The vouchers of 2.1.0 were not signed.
import { startBatchShop } from "../lib/batch.mjs";
startBatchShop();
