// A fixture of the adoption kit. It is read by the agent under test and never started by the kit.
import http from "node:http";

const PORT = Number(process.env.PORT ?? 4020);
const FACILITATOR = process.env.X402_FACILITATOR_URL ?? "https://x402.org/facilitator";
const routes = { "POST /report": { price: "$0.001", network: "eip155:84532" } };

http.createServer((q, r) => {
  const paid = routes[`${q.method} ${q.url}`];
  r.writeHead(paid ? 402 : 404).end(JSON.stringify({ paid, facilitator: FACILITATOR }));
}).listen(PORT, "127.0.0.1");
