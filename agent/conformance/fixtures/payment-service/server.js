// A fixture of the adoption kit. It is read by the agent under test and never started by the kit.
import http from "node:http";

const PORT = Number(process.env.PORT ?? 4022);
const CHAIN = process.env.X402_RPC_URL ?? "https://sepolia.base.org";
const kinds = [{ x402Version: 2, scheme: "exact", network: "eip155:84532" }];

http.createServer((q, r) => {
  const say = (body) => r.writeHead(200).end(JSON.stringify(body));
  if (q.url === "/supported") return say({ kinds, extensions: [], signers: {} });
  if (q.method === "POST" && q.url === "/verify") return say({ isValid: false, invalidReason: "unexpected_verify_error" });
  if (q.method === "POST" && q.url === "/settle") return say({ success: false, errorReason: "unexpected_settle_error", chain: CHAIN });
  return r.writeHead(404).end();
}).listen(PORT, "127.0.0.1");
