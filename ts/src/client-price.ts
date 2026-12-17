// C6, a client that reports the price of a 402 reports the offer's amount and network (XC-138). A client that surfaces
// a payment-required error to its caller can build the price it reports from the JSON body alone. When PAYMENT-REQUIRED
// and the body disagree, the caller is shown a price that is not the one it would be asked to pay. PAYMENT-REQUIRED is
// canonical in V2 (HTTP transport); reporting a price at all is not a spec rule, so C6 is hardening.
//
// checkClientReportsPrice puts a recording proxy on loopback in front of a paid route and rewrites the route's 402 so
// the JSON body names an amount and a network that differ from PAYMENT-REQUIRED accepts[0]. It reads what the client
// hands its caller (a thrown error's message and enumerable fields, or the resolved value or Response body). A client
// that names a price must name the header's amount and network; one that names the body's in their place fails. A
// client that names neither price is graded not_applicable ('the client reports no price').
import http from "node:http";
import type { AddressInfo } from "node:net";
import { decodePaymentRequiredHeader } from "@x402/core/http";
import type { Double } from "./double.js";
import type { Result } from "./probe.js";
import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { upstreamFailed } from "./upstream.js";

export const C6 = "C6 client: a client that reports the price of a 402 reports PAYMENT-REQUIRED's amount and network, not the body's";

/** A client under test: it fetches `url` and, on a 402, hands its caller an error (or a value) describing it. */
export type PriceClient = (url: string) => Promise<unknown>;

/** Networks the body can name in place of the header's (a different CAIP-2 id, never the route's). */
const OTHER_NETWORKS = ["eip155:43113", "eip155:11155111", "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1", "eip155:84532"];

const res = (pass: boolean, detail: unknown): Result => ({ check: C6, pass, status: pass ? "pass" : "fail", detail });

/** A body amount that is neither a substring of the header's amount nor contains it, so the report can be read. */
function otherAmount(amount: string): string {
  let n = (BigInt(/^\d+$/.test(amount) ? amount : "1") * 3n) + 7n;
  while (String(n).includes(amount) || amount.includes(String(n))) n += 11n;
  return String(n);
}

/** Everything the client handed its caller, as text: an error's message and its enumerable fields, or the value. */
async function reportText(value: unknown, thrown: unknown): Promise<string> {
  const parts: string[] = [];
  const add = (v: unknown) => {
    if (v === undefined || v === null) return;
    if (typeof v === "string") { parts.push(v); return; }
    try { parts.push(JSON.stringify(v)); } catch { parts.push(String(v)); }
  };
  if (thrown !== undefined) {
    if (thrown instanceof Error) {
      parts.push(thrown.message);
      for (const k of Object.keys(thrown)) add((thrown as any)[k]);
      add((thrown as any).cause);
    } else add(thrown);
  } else if (value instanceof Response) {
    parts.push(await value.text().catch(() => ""));
  } else add(value);
  return parts.join("\n");
}

/** C6. Runs `client` against `url` (a paid route behind `double`) through a proxy that makes the 402's body disagree
 * with its PAYMENT-REQUIRED header, and reads the price the client reports. */
export async function checkClientReportsPrice(client: PriceClient, url: string, double: Double): Promise<Result> {
  const target = new URL(url);
  let header: { amount: string; network: string } | null = null;
  let body: { amount: string; network: string } | null = null;
  let routeRedirect: { status: number; location: string | null } | null = null;
  const proxy = http.createServer(async (rq, rs) => {
    const headers: Record<string, string> = {};
    for (const [k, v] of Object.entries(rq.headers)) if (typeof v === "string" && k !== "host") headers[k] = v;
    try {
      const up = await fetchNoFollow(new URL(rq.url ?? "/", target), { headers });
      if (isRedirect(up.status)) routeRedirect ??= { status: up.status, location: up.headers.get("location") };
      const out: Record<string, string> = {};
      up.headers.forEach((v, k) => { if (k !== "content-length" && k !== "transfer-encoding") out[k] = v; });
      let buf = Buffer.from(await up.arrayBuffer());
      const h = up.headers.get("payment-required");
      let pr: any = null;
      try { pr = up.status === 402 && h ? decodePaymentRequiredHeader(h) : null; } catch { pr = null; }
      const offer = Array.isArray(pr?.accepts) ? pr.accepts[0] : undefined;
      if (offer && typeof offer.amount === "string" && typeof offer.network === "string") {
        header = { amount: offer.amount, network: offer.network };
        body = { amount: otherAmount(offer.amount), network: OTHER_NETWORKS.find((n) => n !== offer.network)! };
        buf = Buffer.from(JSON.stringify({ x402Version: pr.x402Version ?? 2, error: pr.error ?? "payment required",
          resource: pr.resource, accepts: [{ ...offer, amount: body.amount, network: body.network }] }));
        out["content-type"] = "application/json";
      }
      rs.writeHead(up.status, out);
      rs.end(buf);
    } catch (e) {
      upstreamFailed(rs, e, "C6 client proxy");
    }
  });
  await new Promise<void>((ok) => proxy.listen(0, "127.0.0.1", ok));
  const front = `http://127.0.0.1:${(proxy.address() as AddressInfo).port}${target.pathname}${target.search}`;
  double.mode = "reference";
  let value: unknown;
  let thrown: unknown;
  try { value = await client(front); } catch (e) { thrown = e; }
  const text = await reportText(value, thrown);
  await new Promise<void>((ok) => { proxy.closeAllConnections(); proxy.close(() => ok()); });

  const h = header as { amount: string; network: string } | null;
  const b = body as { amount: string; network: string } | null;
  const moved = routeRedirect as { status: number; location: string | null } | null;
  if ((!h || !b) && moved) {
    // The route itself answered with a redirect (XC-156): the check does not follow it, so nothing was graded.
    return { check: C6, pass: false, status: "unsupported", detail: redirectDetail(moved.status, moved.location) };
  }
  if (!h || !b) {
    return res(false, { error: "the route did not answer 402 with an offer in PAYMENT-REQUIRED, so nothing was graded" });
  }
  const named = { header_amount: text.includes(h.amount), header_network: text.includes(h.network),
    body_amount: text.includes(b.amount), body_network: text.includes(b.network) };
  const detail = { header: h, body: b, named, report: text.slice(0, 300) };
  if (!named.header_amount && !named.header_network && !named.body_amount && !named.body_network) {
    return { check: C6, pass: false, status: "not_applicable", detail: { ...detail, reason: "the client reports no price" } };
  }
  const wrong: string[] = [];
  if (!named.header_amount) wrong.push(named.body_amount ? `the body's amount ${b.amount} in place of PAYMENT-REQUIRED's ${h.amount}`
    : `no amount, though it names a network (PAYMENT-REQUIRED's is ${h.amount})`);
  if (!named.header_network) wrong.push(named.body_network ? `the body's network ${b.network} in place of PAYMENT-REQUIRED's ${h.network}`
    : `no network, though it names an amount (PAYMENT-REQUIRED's is ${h.network})`);
  return res(wrong.length === 0, { ...detail, ...(wrong.length ? { error: `the client reports ${wrong.join(", and ")}` } : {}) });
}
