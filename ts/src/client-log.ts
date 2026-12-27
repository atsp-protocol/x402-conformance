// XC-474: `client --log FILE`. The command that --start names sends the requests, and the suite's own sellers on 127.0.0.1 receive them, so
// they are written down where they arrive, whichever seller a check starts. What this process asks its own servers (a recorder that hands a
// request on, a seller that asks the stand-in) is no request of the client, and has no line: it comes from a socket this process opened.
//
// How the two are told apart. A connection is a pair of ports, the caller's and the server's, and the system gives no pair away again while the server's end of
// it is still waiting. So each connection that this process opens is matched ONCE, with the connection that a server here accepts for it, and it is that accepted
// socket which is known as ours, for as long as it lives. A request on it is ours also when our end was closed before it was read. A later client on the
// same port is a connection of its own, accepted by itself, and nothing of ours is left to match it.
import { subscribe, unsubscribe } from "node:diagnostics_channel";
import type { IncomingMessage, ServerResponse } from "node:http";
import type { Socket } from "node:net";
import { noteRequest } from "./request-lines.js";

/** The headers whose value is written. The request is the user's own program's, and it may send a key or a session under a name nobody here knows. */
const KNOWN: ReadonlySet<string> = new Set(["accept", "accept-encoding", "accept-language", "connection", "content-length", "content-type", "host", "sec-fetch-mode",
  "transfer-encoding", "user-agent"]);

/** Notes each request that another process sends to a server of this one; the function that comes back ends it. */
export function noteArrivals(): () => void {
  const ours = new WeakSet<Socket>();
  const opened = new Map<string, Socket>();     // connections of ours that no server here has accepted yet, by their pair of ports
  const accepted = new Map<string, Socket>();   // connections accepted here that are not known to be ours, while they are open
  const forget = (from: Map<string, Socket>, pair: string, socket: Socket): void => { if (from.get(pair) === socket) from.delete(pair); };
  const open = (m: unknown): void => {
    const { socket } = m as { socket: Socket };
    socket.once("connect", () => {
      if (socket.localPort === undefined || socket.remotePort === undefined) return;
      const pair = `${socket.localPort}>${socket.remotePort}`, there = accepted.get(pair);
      if (there) { ours.add(there); accepted.delete(pair); return; }
      opened.set(pair, socket);
      // Whatever has connected is in the server's queue, and the next turn of the loop accepts it. What two turns have not accepted went to no server of this process.
      socket.once("close", () => setImmediate(() => setImmediate(forget, opened, pair, socket)));
    });
  };
  const accept = (m: unknown): void => {
    const { socket } = m as { socket: Socket };
    if (socket.localPort === undefined || socket.remotePort === undefined) return;
    const pair = `${socket.remotePort}>${socket.localPort}`;
    if (opened.delete(pair)) { ours.add(socket); return; }
    accepted.set(pair, socket);
    socket.once("close", () => forget(accepted, pair, socket));
  };
  const arrived = (m: unknown): void => {
    const { request: rq, response: rs } = m as { request: IncomingMessage; response: ServerResponse };
    if (ours.has(rq.socket)) return;
    const headers: [string, string][] = [];
    for (let i = 0; i + 1 < rq.rawHeaders.length; i += 2) headers.push([rq.rawHeaders[i].toLowerCase(), rq.rawHeaders[i + 1]]);
    const size = Number(rq.headers["content-length"] ?? 0), path = rq.url?.startsWith("/") ? rq.url : "/";
    const line = noteRequest(rq.method ?? "GET", `http://127.0.0.1:${rq.socket.localPort}${path}`, headers, Number.isSafeInteger(size) ? size : 0, KNOWN);
    rs.once("close", () => (rs.headersSent ? line.answered(rs.statusCode) : line.failed("gone before the answer")));
  };
  subscribe("net.client.socket", open);
  subscribe("net.server.socket", accept);
  subscribe("http.server.request.start", arrived);
  return () => { unsubscribe("net.client.socket", open); unsubscribe("net.server.socket", accept); unsubscribe("http.server.request.start", arrived); };
}
