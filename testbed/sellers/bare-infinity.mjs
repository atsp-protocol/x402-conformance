// ONE FAULT: its offer holds the bare word Infinity, which is no JSON: a buyer in JavaScript can't read it. Python's reader takes it.
import http from "node:http";
import { OFFER } from "../lib/shop.mjs";
const text = JSON.stringify({ x402Version: 2, resource: { url: `http://127.0.0.1:${process.env.PORT}/paid`, description: "a paid route", mimeType: "application/json" }, accepts: [OFFER], left: 0 });
const header = Buffer.from(text.replace('"left":0', '"left":Infinity')).toString("base64");
http.createServer((_q, r) => r.writeHead(402, { "content-type": "application/json", "PAYMENT-REQUIRED": header }).end('{"error":"payment required"}'))
  .listen(Number(process.env.PORT), "127.0.0.1");
