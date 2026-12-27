// Sound, and called faulty by R15 of 2.1.0: it settles when the paid handler answers with a redirect, as the stock packages do.
import { startDeliveryServer } from "../../ts/dist/example/delivery-server.js";
await startDeliveryServer(process.env.X402_FACILITATOR_URL, "settle_below_400", "eip155:84532", Number(process.env.PORT));
