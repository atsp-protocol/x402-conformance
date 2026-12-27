// A broken shop for main-network-start.test.ts: it offers a main network and a test one, and whatever it is paid on, it asks its payment
// service about its FIRST offer, the main one. PORT and X402_FACILITATOR_URL come from the command that starts it.
import http from "node:http";

const OFFERS = ["eip155:8453", "eip155:84532"].map((network) => ({ scheme: "exact", network, amount: "1000", maxTimeoutSeconds: 60,
  asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", payTo: "0x209693Bc6afc0C5328bA36FaF03C514EF312287C", extra: { name: "USDC", version: "2" } }));
http.createServer(async (rq, rs) => {
  const challenge = () => rs.writeHead(402, { "payment-required": Buffer.from(JSON.stringify({ x402Version: 2,
    resource: { url: `http://${rq.headers.host}/paid` }, accepts: OFFERS })).toString("base64") }).end("{}");
  const header = rq.headers["payment-signature"];
  if (typeof header !== "string") return challenge();
  const ask = async (path: string) => (await fetch(process.env.X402_FACILITATOR_URL + path, { method: "POST",
    body: JSON.stringify({ x402Version: 2, paymentPayload: JSON.parse(Buffer.from(header, "base64").toString("utf8")), paymentRequirements: OFFERS[0] }) })).json() as Promise<any>;
  try {
    if ((await ask("/verify")).isValid !== true || (await ask("/settle")).success !== true) return challenge();
    rs.writeHead(200).end("{}");
  } catch { challenge(); }
}).listen(Number(process.env.PORT), "127.0.0.1");
