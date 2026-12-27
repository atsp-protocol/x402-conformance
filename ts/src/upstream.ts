import type { IncomingMessage, Server } from "node:http";
import type { AddressInfo } from "node:net";
// Small helpers for the suite's own loopback proxies and argument handling (CodeQL first run on main, 17 Dec 2026).

/** `s` without any run of `ch` at its end, in one linear pass (a regex like /=+$/ backtracks on a long run that is not
 * at the end: js/polynomial-redos). `ch` is a single character. */
export function trimTrailing(s: string, ch: string): string {
  let end = s.length;
  while (end > 0 && s[end - 1] === ch) end--;
  return end === s.length ? s : s.slice(0, end);
}
/** The ID that a check's name begins with, without the colons behind it. */
export const bareId = (check: string): string => trimTrailing(check.split(" ")[0], ":");

/** Where a relay asks: the shop it stands before, by the path and the query of the request line `asked` alone. new URL(asked, shop)
 * would go where the line says: "//elsewhere/x" and "http://elsewhere/x" name another host, and the payment would go with them. */
export function behind(asked: string | undefined, shop: string | URL): URL {
  const at = new URL(new URL(shop).origin), line = asked || "/", query = line.indexOf("?");
  at.pathname = query < 0 ? line : line.slice(0, query);
  at.search = query < 0 ? "" : line.slice(query);
  return at;
}

/** The headers a relay takes on to the shop: those of the request but host, and of a browser's request (it alone has Sec-Fetch-Site, and no page
 * can take that away) no cookie. A web page can send the user's browser to a relay, and the browser adds every cookie it holds for 127.0.0.1,
 * whichever program there set it. A program that is no browser sends the cookies its maker gave it, and they go on. */
export function headersOf(rq: IncomingMessage): Record<string, string> {
  const headers: Record<string, string> = {}, browser = rq.headers["sec-fetch-site"] !== undefined;
  for (const [k, v] of Object.entries(rq.headers)) if (typeof v === "string" && k !== "host" && !(browser && k === "cookie")) headers[k] = v;
  return headers;
}

/** The text a loopback proxy sends to the client under test when its upstream fetch fails. Fixed: the cause (which can
 * name the internal upstream URL) goes to the suite's own stderr, for whoever runs the suite, and not to the client. */
export const UPSTREAM_ERROR = "502 upstream error";

interface ProxyResponse { headersSent: boolean; writeHead(status: number, headers?: Record<string, string>): unknown; end(chunk?: string): unknown }

/** Answers the client under test with a fixed 502 and logs `e` to stderr (js/stack-trace-exposure). */
export function upstreamFailed(rs: ProxyResponse, e: unknown, where: string): void {
  process.stderr.write(`x402conf: ${where}: upstream fetch failed: ${String(e)}\n`);
  if (!rs.headersSent) rs.writeHead(502, { "content-type": "text/plain" });
  rs.end(UPSTREAM_ERROR);
}

/** The origin a relay on loopback is asked at. */
export const originOf = (relay: Server): string => `http://127.0.0.1:${(relay.address() as AddressInfo).port}`;

/** `json` with the URL that `find` names in it moved to the origin `own`, and not one other byte changed; as it came when there is
 * no such URL. Only the string that is the member itself is replaced: one with the same words elsewhere stays. */
function moveOrigin(json: string, own: string, find: (doc: any) => { get(): unknown; set(v: string): void } | undefined): string {
  let doc: any, at: ReturnType<typeof find>;
  try { doc = JSON.parse(json); at = find(doc); } catch { return json; }
  const url = at?.get();
  const rest = typeof url === "string" ? /^https?:\/\/[^/?#\\]*(.*)$/is.exec(url)?.[1] : undefined;
  if (!at || rest === undefined) return json;
  const moved = own + rest;
  at.set(moved);
  const wanted = JSON.stringify(doc);
  for (const m of json.matchAll(/"(?:[^"\\]|\\.)*"/g)) {
    if (JSON.parse(m[0]) !== url) continue;
    const text = json.slice(0, m.index) + JSON.stringify(moved) + json.slice(m.index + m[0].length);
    try { if (JSON.stringify(JSON.parse(text)) === wanted) return text; } catch { /* not this one */ }
  }
  return json;
}
const member = (o: any, k: string) => o && typeof o === "object" ? { get: () => o[k], set: (v: string) => { o[k] = v; } } : undefined;

/** What a relay of a client check answers the client with: the seller's answer as it came, but that a 402 names the relay, which is
 * the address the client asked, and not the seller behind it (XC-429). A client that holds the two against each other is right to
 * refuse. The origin of resource.url changes in the PAYMENT-REQUIRED header, and in a V1 body that of each offer's resource. */
export async function handOn(up: Response, own: string): Promise<{ status: number; headers: Record<string, string>; body: Buffer }> {
  const headers: Record<string, string> = {};
  up.headers.forEach((v, k) => { if (k !== "content-length" && k !== "transfer-encoding") headers[k] = v; });
  let body: Buffer = Buffer.from(await up.arrayBuffer());
  if (up.status !== 402) return { status: up.status, headers, body };
  const h = headers["payment-required"];
  if (h !== undefined) {
    const before = Buffer.from(h, "base64").toString("utf8");
    const after = moveOrigin(before, own, (d) => member(d?.resource, "url"));
    if (after !== before) headers["payment-required"] = Buffer.from(after, "utf8").toString("base64");
  }
  let text = body.toString("utf8"), v1: any = null;
  try { v1 = JSON.parse(text); } catch { /* no V1 body */ }
  if (v1?.x402Version === 1 && Array.isArray(v1.accepts)) {
    const before = text;
    for (let i = 0; i < v1.accepts.length; i++) text = moveOrigin(text, own, (d) => member(d.accepts[i], "resource"));
    if (text !== before) body = Buffer.from(text, "utf8");
  }
  return { status: up.status, headers, body };
}
