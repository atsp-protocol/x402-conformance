// Starts ONE server of ours as a program of its own and prints its address: cut-off.test.ts hangs up on it in the middle of a request.
//   node cut-off-start.js <name>
import "./test-pay-to.js";
import { startAfterSaleServer } from "../example/after-sale-server.js";
import { startChainServer } from "../example/chain-server.js";
import { startDeliveryServer } from "../example/delivery-server.js";
import { startA2aAgent } from "../example/discovery-server.js";
import { startGapServer } from "../example/gap-server.js";
import { startHardenedServer } from "../example/hardened-server.js";
import { startMcpServer } from "../example/mcp-server.js";
import { startOrderServer } from "../example/order-server.js";
import { startPostFront } from "../example/post-front.js";
import { startPostServer } from "../example/post-server.js";
import { startProxyFront } from "../example/proxy-front.js";
import { startStreamServer } from "../example/stream-server.js";
import { startWalletServer } from "../example/wallet-server.js";
import { startChainDouble } from "../src/chain-double.js";
import { startDouble } from "../src/double.js";
import { startMockResource } from "../src/mock-server.js";
import { startSchemeDouble } from "../src/schemes.js";
import { world } from "./money-stories.js";

const double = await startDouble(), f = double.url;
const START: Record<string, () => Promise<unknown>> = {
  "double": async () => double, "chain-double": () => startChainDouble(), "schemes": () => startSchemeDouble(), "mock-server": () => startMockResource(f),
  "after-sale-server": () => startAfterSaleServer(f), "chain-server": () => startChainServer(f), "delivery-server": () => startDeliveryServer(f),
  "discovery-server": () => startA2aAgent(f), "gap-server": () => startGapServer(f), "hardened-server": () => startHardenedServer(f),
  "mcp-server": () => startMcpServer(f), "order-server": () => startOrderServer(f), "post-front": () => startPostFront(f, ["/paid"]),
  "post-server": () => startPostServer(f), "proxy-front": () => startProxyFront(f), "stream-server": () => startStreamServer(f), "wallet-server": () => startWalletServer(),
  "the stories' payment service": async () => ({ url: (await world()).service }), "the stories' chain": async () => ({ url: (await world()).node }),
};
const s = await START[process.argv[2]]() as Record<string, unknown>;
const url = [s.url, s.base, s.origin, s.resource, s.mcp].find((v): v is string => typeof v === "string" && v.startsWith("http"));
console.log(url ? new URL(url).origin : `no address in ${Object.keys(s)}`);
setInterval(() => { if (process.ppid === 1) process.exit(0); }, 500);   // the test is gone
