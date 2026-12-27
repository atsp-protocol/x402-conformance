// THE FIX TEXT OF X2 UNTIL 2.1.0, done word for word: "On any other outcome, a timeout included, return the payment error alone". The
// payment error is a new offer, and the caller whose answer was lost has paid.
import { startTool } from "../lib/tool.mjs";
await startTool("", { offersAgain: true });
