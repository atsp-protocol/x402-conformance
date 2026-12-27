// The stock package server on the flow "upfront": @x402/express with its defaults, and extra.paymentFlow in its offer, at the exact versions of
// ts/package-lock.json. The payment is settled before the handler runs, and the answer of a handler that failed names the transaction.
import { startUpfrontServer } from "../../ts/dist/example/upfront-server.js";
await startUpfrontServer(process.env.X402_FACILITATOR_URL, "", "eip155:84532", Number(process.env.PORT));
