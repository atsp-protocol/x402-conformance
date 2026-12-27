// Sound, and called faulty by C6 of 2.1.0: its caller gets the goods and a receipt with a network and no amount. It reports no price at all.
import { run } from "../lib/client.mjs";
const bare = (receipt) => receipt && { success: receipt.success, transaction: receipt.transaction, network: receipt.network };
await run({ tells: ({ answer, receipt }) => ({ answer, receipt: bare(receipt) }) });
