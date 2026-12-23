// Starts one of the example servers as a program, for the command line's tests and for tools/catalog_walk.py (XC-393):
//   node start-example.js <kind> [fault]      with PORT and, where it settles, X402_FACILITATOR_URL (a double of its own without it)
// Beside the server, on CONTROL_PORT, what a user's own server would offer the command: GET /executed answers how often the paid
// handler has run, GET /redeem runs one redemption and answers its items.
import http from "node:http";
import { startBatchServer } from "../example/batch-server.js";
import { startDeliveryServer } from "../example/delivery-server.js";
import { startA2aAgent, startDiscoveryServer } from "../example/discovery-server.js";
import { startFlowServer } from "../example/flow-server.js";
import { startGapServer } from "../example/gap-server.js";
import { startMcpServer } from "../example/mcp-server.js";
import { startPreemptServer } from "../example/preempt-server.js";
import { newReplicaStore, startReplicaServer } from "../example/replica-server.js";
import { startSettleFaultServer } from "../example/settle-fault-server.js";
import { startSiwxRulesServer } from "../example/siwx-server.js";
import { startStatusServer } from "../example/status-server.js";
import { startUptoServer } from "../example/upto-server.js";
import { startDouble } from "../src/double.js";

const NET = "eip155:84532";
const [kind, fault = ""] = process.argv.slice(2);
const port = Number(process.env.PORT ?? "0"), control = Number(process.env.CONTROL_PORT ?? "0");
const f = process.env.X402_FACILITATOR_URL ?? (kind === "discovery" ? "" : (await startDouble(0)).url), bad = fault as any;
let executed = () => 0;
let redeem: () => Promise<unknown> = async () => [];

if (kind === "gap") { const s = await startGapServer(f, bad, NET, port); executed = s.executed; }
else if (kind === "flow") { const s = await startFlowServer(f, bad, NET, port); executed = () => Object.values(s.handled).reduce((a, b) => a + b, 0); }
else if (kind === "batch") { const s = await startBatchServer(f, bad, NET, port); redeem = () => s.redeem(); }
else if (kind === "replicas") {   // two replicas: one record for both, or a record in each process's own memory
  const store = newReplicaStore();
  await startReplicaServer(f, { network: NET, port, store });
  await startReplicaServer(f, { network: NET, port: Number(process.env.SECOND_PORT ?? "0"), store: fault === "own_memory" ? newReplicaStore() : store });
} else if (kind === "upto") await startUptoServer(f, bad, NET, port);
else if (kind === "delivery") await startDeliveryServer(f, bad, NET, port);
else if (kind === "preempt") await startPreemptServer(f, bad, "permit2", port);
else if (kind === "status") await startStatusServer(f, bad, NET, port);
else if (kind === "settle-fault") await startSettleFaultServer(f, bad, NET, port);
else if (kind === "siwx") await startSiwxRulesServer(f, bad, port);
else if (kind === "mcp") await startMcpServer(f, bad, NET, port);
else if (kind === "discovery") await startDiscoveryServer(bad, port);
else if (kind === "a2a") await startA2aAgent(f, bad, port);
else throw new Error(`no example ${kind}`);

if (port) console.log(`http://127.0.0.1:${port}`);
if (control) {
  http.createServer(async (rq, rs) => {
    rs.end(rq.url === "/executed" ? String(executed()) : rq.url === "/redeem" ? JSON.stringify(await redeem()) : "");
  }).listen(control, "127.0.0.1");
}
