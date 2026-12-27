// Sound, and called faulty by X2 of 2.1.0: the first answer that is bought isn't ready in time, so that buyer is told to come again with the same payment (429 and Retry-After). It gets the kept answer then,
// with its own receipt and without a second settlement.
import { startBehindAFront } from "../lib/tool.mjs";
const kept = new Map();
await startBehindAFront((call, text, { on, response, headers }) => {
  const paid = call.params?._meta?.["x402/payment"], key = paid && JSON.stringify(paid.payload), result = JSON.parse(text || "{}").result;
  const say = (status, body, more = {}) => response.writeHead(status, { "content-type": "application/json", ...headers, ...more }).end(JSON.stringify(body));
  if (key && kept.has(key)) return say(200, { jsonrpc: "2.0", id: call.id, result: kept.get(key) });
  if (!key || !result || result.isError) return on();
  kept.set(key, result);
  if (kept.size === 1) return say(429, { error: "the forecast is still being made; ask again with the same payment" }, { "retry-after": "1" });
  on();
});
