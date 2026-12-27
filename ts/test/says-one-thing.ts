// A server that says one thing to every request, paid or not: no check may call it sound for that.
import http from "node:http";
import type { AddressInfo } from "node:net";

export const THINGS = ["404", "500", "429", "an empty 200", "a 402 without an offer", "nothing"] as const;
export async function startSayingOneThing(thing: (typeof THINGS)[number]): Promise<{ base: string; close(): Promise<void> }> {
  const server = http.createServer((rq, rs) => {
    rq.resume();
    if (thing === "nothing") return;
    rs.writeHead(Number(/\d+/.exec(thing))).end();
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  return { base: `http://127.0.0.1:${(server.address() as AddressInfo).port}`,
    close: () => new Promise((ok) => { server.closeAllConnections(); server.close(() => ok()); }) };
}
