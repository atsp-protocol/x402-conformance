// For the cases that ask a second question: shops that say nothing of themselves, and a front that takes the word from a sound one at one step alone.
import http from "node:http";
import type { AddressInfo } from "node:net";

export interface Front { url: string; close(): Promise<void> }
/** What such a shop answers to everything: a status with an empty body, or 0 for never. The 402 has no PAYMENT-REQUIRED header. */
export const SHUT = [404, 500, 429, 200, 402, 0] as const;
/** What is no word on a shop's behaviour when it is the answer to one step. 0: the connection is cut. */
export const NO_WORD = [408, 425, 429, 500, 503, 0] as const;

async function listen(server: http.Server, path: string, more: () => unknown = () => undefined): Promise<Front> {
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  return { url: `http://127.0.0.1:${(server.address() as AddressInfo).port}${path}`, close: async () => { server.closeAllConnections(); server.close(); await more(); } };
}
export const shutShop = (status: number): Promise<Front> => listen(http.createServer((_q, r) => { if (status) r.writeHead(status).end(); }), "/paid");

/** The sound shop at `behind`, but for the requests for which `step` names a status. `payment` is what the header holds, null without one or when it can't be read. */
export async function speechless(behind: { url: string; close(): unknown }, step: (asked: { path: string; payment: any; header?: string }) => number | null): Promise<Front> {
  const at = new URL(behind.url);
  return listen(http.createServer(async (q, r) => {
    const header = q.headers["payment-signature"] as string | undefined;
    let payment: any = null;
    try { payment = JSON.parse(Buffer.from(header ?? "", "base64").toString()); } catch { payment = null; }
    const said = step({ path: q.url!, payment, header });
    if (said === 0) return void q.socket.destroy();
    if (said !== null) return void r.writeHead(said, { "content-type": "application/json" }).end("{}");
    const up = await fetch(at.origin + q.url, { headers: header === undefined ? {} : { "payment-signature": header } }).catch(() => null);   // it was closed meanwhile
    if (!up) return void q.socket.destroy();
    const headers = Object.fromEntries(up.headers);
    for (const k of ["content-length", "transfer-encoding", "connection"]) delete headers[k];
    r.writeHead(up.status, headers).end(await up.text());
  }), at.pathname, () => behind.close());
}
