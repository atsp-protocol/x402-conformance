// TWO FAULTS, both of this build of the example: the payment is held against the amount that it names itself, and a settlement without a clear
// yes is answered with a new offer.
import { startTool } from "../lib/tool.mjs";
await startTool("buyers_price");
