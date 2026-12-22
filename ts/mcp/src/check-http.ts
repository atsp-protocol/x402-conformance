// XC-312: GET /check?url=<a paid URL>, the free check for callers that do not speak MCP.
//
// It answers the report x402_check_payment_required gives (P1-P7 from one unpaid GET), as plain JSON. It uses the
// process's fetch, so in the hosted process the outbound guard decides what may be reached, and it waits in the same
// queue as the assessments (XC-291). The front Worker keeps an answer at the edge for a minute (XC-290).
import type { IncomingMessage, ServerResponse } from "node:http";
import { checkPaymentRequired } from "x402-conformance-svm";
import { inRunQueue } from "./paid.js";
import { BusyError } from "./queue.js";
import { BUSY, refusal, sendRefusal } from "./refusal.js";

const RETRY_AFTER_S = 5;

export async function handleCheck(req: IncomingMessage, res: ServerResponse): Promise<void> {
  const send = (status: number, body: unknown) => {
    res.writeHead(status, { "content-type": "application/json" });
    res.end(JSON.stringify(body));
  };
  const urls = new URL(req.url ?? "/", "http://route.invalid").searchParams.getAll("url");
  let ok = false;
  try { ok = urls.length === 1 && ["http:", "https:"].includes(new URL(urls[0]).protocol); } catch { /* not a URL */ }
  if (!ok) { send(400, { error: "give one url parameter, an http or https URL: /check?url=<a paid URL>" }); return; }
  try {
    send(200, await inRunQueue(urls[0], () => checkPaymentRequired(urls[0], { via: "http" })));
  } catch (e) {
    if (e instanceof BusyError) { sendRefusal(res, refusal(BUSY, { error: e.message, notDone: "the check was not run", retryAfterS: RETRY_AFTER_S })); return; }
    send(500, { error: "the check could not be run" });
  }
}
