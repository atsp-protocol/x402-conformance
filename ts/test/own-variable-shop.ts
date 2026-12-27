// What `probe --start` runs in facilitator-env.test.ts: a stock shop that reads its payment service's address from a variable of its own,
// FACILITATOR_URL, and never looks at X402_FACILITATOR_URL. Without its variable it asks a port of this machine where nobody answers.
import { startTwoNetworkShop } from "./two-network-shop.js";

const { FACILITATOR_URL, SECOND_NAME, SAME_ADDRESS, PORT } = process.env;
if (SAME_ADDRESS && FACILITATOR_URL !== SECOND_NAME) throw new Error("the two variables hold two addresses");
await startTwoNetworkShop(FACILITATOR_URL ?? "http://127.0.0.1:9", ["eip155:84532"], { port: Number(PORT) });
