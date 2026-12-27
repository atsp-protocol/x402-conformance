// Sound, and called faulty by U1 and U2 of 2.1.0: its meter gives no number for what the request used, so it gives nothing, asks for no settlement and says so.
import { startUptoShop } from "../lib/upto.mjs";
startUptoShop({ meter: () => String(Number("a broken meter")) });
