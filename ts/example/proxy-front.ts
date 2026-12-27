// What the suite's tests hold themselves against, not a shop to copy: that is examples/payment-record.
// It shows ONE point: a proxy in front of a paid shop, for R52. The shop behind it is another example; this one hands requests on.
//   (control)          every header goes on as it came, two lines of one name as two lines
//   first_line_alone   of two payment headers it hands on the first alone: the shop never hears that there were two
//   refuses_two        it answers two payment headers with 400 itself: right in itself, and a shop behind it that takes them is open to who asks it directly
import http from "node:http";
import type { AddressInfo } from "node:net";

export type ProxyFault = "" | "first_line_alone" | "refuses_two";

export async function startProxyFront(shop: string, fault: ProxyFault = "", port = 0): Promise<{ base: string; close(): Promise<void> }> {
  const to = new URL(shop);
  const server = http.createServer(async (rq, rs) => {
    const parts: Buffer[] = [], headers: Record<string, string | string[]> = {};
    try { for await (const c of rq) parts.push(c); } catch { return; }   // its sender is gone, and there is nobody to answer
    for (const [name, values] of Object.entries(rq.headersDistinct)) headers[name] = name === "host" ? to.host : values!;
    const paid = rq.headersDistinct["payment-signature"] ?? [];
    if (paid.length > 1 && fault === "refuses_two") return void rs.writeHead(400, { "content-type": "application/json" }).end(JSON.stringify({ error: "one payment header, please" }));
    if (paid.length > 1 && fault === "first_line_alone") headers["payment-signature"] = paid[0];
    const on = http.request({ hostname: to.hostname, port: to.port, path: rq.url, method: rq.method, headers }, (got) => {
      rs.writeHead(got.statusCode ?? 502, got.headers);
      got.pipe(rs);
    });
    on.on("error", () => { if (!rs.headersSent) rs.writeHead(502); rs.end(); });
    on.end(Buffer.concat(parts));
  });
  await new Promise<void>((ok) => server.listen(port, "127.0.0.1", ok));
  return { base: `http://127.0.0.1:${(server.address() as AddressInfo).port}`, close: () => new Promise((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
}
