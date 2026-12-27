// Sound, and called faulty by X2 of 2.1.0: it keeps each answer that was paid for and gives it again to the payment that bought it, with its
// own receipt and without a second settlement.
import { startBehindAFront } from "../lib/tool.mjs";
const kept = new Map();
await startBehindAFront((call, text, { on, response, headers }) => {
  const paid = call.params?._meta?.["x402/payment"], key = paid && JSON.stringify(paid.payload), result = JSON.parse(text || "{}").result;
  if (key && kept.has(key)) return response.writeHead(200, { "content-type": "application/json", ...headers }).end(JSON.stringify({ jsonrpc: "2.0", id: call.id, result: kept.get(key) }));
  if (key && result && !result.isError) kept.set(key, result);
  on();
});
