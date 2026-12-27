// A front before a server of a test: each answer that `hit` picks gets another status. For the tests that plant a fault and put an error beside it.
import http from "node:http";
import type { AddressInfo } from "node:net";

/** `status` 0 cuts the connection. `before`: the server isn't asked. `behind`: it is asked and does its work, and its answer is lost. `keep`: its answer goes on whole, with this status. */
export interface Moment { status: number; way?: "before" | "behind" | "keep"; hit(q: { method: string; path: string; paid: boolean; body: string }): boolean }

export async function badMoment(origin: string, moment: Moment): Promise<{ base: string; hits: () => number; close(): Promise<void> }> {
  const to = new URL(origin), way = moment.way ?? "before";
  let hits = 0;
  const srv = http.createServer((q, r) => {
    const parts: Buffer[] = [];
    q.on("data", (c) => parts.push(c)); q.on("end", () => {
      const body = Buffer.concat(parts), text = body.toString("utf8");
      const turned = moment.hit({ method: q.method ?? "", path: q.url ?? "", paid: q.headers["payment-signature"] !== undefined || text.includes('"x402/payment"'), body: text });
      const lost = () => moment.status === 0 ? void q.socket.destroy() : void r.writeHead(moment.status, { "content-type": "application/json" }).end('{"error":"busy"}');
      if (turned) hits++;
      if (turned && way === "before") return lost();
      const up = http.request({ host: to.hostname, port: to.port, path: q.url, method: q.method, headers: q.headers, agent: false }, (a) => {
        if (turned && way === "behind") { a.resume(); a.on("end", lost); return; }
        r.writeHead(turned ? moment.status : a.statusCode!, a.rawHeaders as unknown as http.OutgoingHttpHeaders); a.pipe(r);
      });
      up.on("error", () => r.destroy()); up.end(body);
    });
  });
  await new Promise<void>((ok) => srv.listen(0, "127.0.0.1", ok));
  return { base: `http://127.0.0.1:${(srv.address() as AddressInfo).port}`, hits: () => hits, close: async () => { srv.closeAllConnections(); await new Promise<void>((ok) => srv.close(() => ok())); } };
}
