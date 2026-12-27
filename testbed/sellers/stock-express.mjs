// The stock package server: @x402/express with its defaults, at the exact versions of ts/package-lock.json. It is red where a shop
// without a record of its payments has to be.
import { startStockExpress } from "../../ts/dist/example/express-server.js";
await startStockExpress(process.env.X402_FACILITATOR_URL, "eip155:84532", Number(process.env.PORT));
