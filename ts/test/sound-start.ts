// What `probe --start` runs in sound-projects.test.ts for the model server: as it stands, or with SOUND=post behind a front that takes
// POST with a JSON body alone. The front lives in the server's own process, so it ends and starts again with it.
import "./test-pay-to.js";
import { startHardenedServer } from "../example/hardened-server.js";
import { startPostFront } from "../example/post-front.js";

const { X402_FACILITATOR_URL, PORT, SOUND, EXAMPLE_NETWORK } = process.env as Record<string, string>;
const shop = await startHardenedServer(X402_FACILITATOR_URL, EXAMPLE_NETWORK, SOUND === "post" ? 0 : Number(PORT));
if (SOUND === "post") await startPostFront(new URL(shop.url).origin, [new URL(shop.url).pathname], { port: Number(PORT) });
