// Sound, and called faulty by U1 and U2 of 2.1.0: it sells by upto and looks at the payer's signature itself before it asks its payment service. The payments of 2.1.0
// were not signed. The goods go out after /settle has said yes, for the payment that settled.
import { startUptoShop } from "../lib/upto.mjs";
startUptoShop({ looks: true });
