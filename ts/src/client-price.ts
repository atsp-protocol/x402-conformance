// C6, a client that reports the price of a 402 reports the offer's amount and network (XC-138). A client that surfaces
// a payment-required error to its caller can build the price it reports from the JSON body alone. When PAYMENT-REQUIRED
// and the body disagree, the caller is shown a price that is not the one it would be asked to pay. PAYMENT-REQUIRED is
// canonical in V2 (HTTP transport); reporting a price at all is not a spec rule, so C6 is hardening.
//
// checkClientReportsPrice puts a recording proxy on loopback in front of a paid route and rewrites the route's 402 so
// the JSON body names an amount and a network that differ from PAYMENT-REQUIRED accepts[0]. It reads what the client
// hands its caller (a thrown error's message and enumerable fields, or the resolved value or Response body). A client
// that names a price must name the header's amount and network; one that names the body's in their place fails. A
// client that names neither price is graded not_applicable ('the client reports no price'). So is one that paid, got the content, and hands back
// the network and no amount: that is its receipt, whose amount is optional, and no price (XC-490).
//
// How the report is read (XC-455). A PAIR comes first: an object, or JSON inside a text, that has an amount (amount, price or
// maxAmountRequired) and a network beside each other is the price the client reports, whatever its other words name. In plain text an
// amount counts as a whole number alone, and a network as a whole name. Where the text names both prices, or two pairs differ, or the
// amount is written with decimals, a unit or separators, the check can't tell, and says so: unsupported, no pass and no failure.
import http from "node:http";
import { decodePaymentRequiredHeader } from "@x402/core/http";
import type { Double } from "./double.js";
import type { Result } from "./probe.js";
import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { behind, handOn, headersOf, originOf, upstreamFailed } from "./upstream.js";

export const C6 = "C6 client: a client that reports the price of a 402 reports PAYMENT-REQUIRED's amount and network, not the body's";

/** A client under test: it fetches `url` and, on a 402, hands its caller an error (or a value) describing it. */
export type PriceClient = (url: string) => Promise<unknown>;

/** Networks the body can name in place of the header's (a different CAIP-2 id, never the route's). */
const OTHER_NETWORKS = ["eip155:43113", "eip155:11155111", "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1", "eip155:84532"];

const res = (pass: boolean, detail: unknown): Result => ({ check: C6, pass, status: pass ? "pass" : "fail", detail });

/** A body amount that is neither a substring of the header's amount nor contains it, so the report can be read. */
export function otherAmount(amount: string): string {
  let n = (BigInt(/^\d+$/.test(amount) ? amount : "1") * 3n) + 7n;
  while (String(n).includes(amount) || amount.includes(String(n))) n += 11n;
  return String(n);
}

/** Everything the client handed its caller, as text: an error's message and its enumerable fields, or the value. */
export async function reportText(value: unknown, thrown: unknown): Promise<string> {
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

interface Price { amount: string; network: string }
const WHOLE = /^\d+$/;
/** Each JSON object inside a text goes to `visit`: from each opening brace to the one that closes it, 200 braces in all, whatever the text.
 * Hands back the text without them. C17 reads a client's report with it too. */
export function jsonIn(text: string, budget: { braces: number }, visit: (v: unknown) => void): string {
  let rest = "", from = 0;
  for (let at = text.indexOf("{"); at >= 0 && budget.braces++ < 200; at = text.indexOf("{", at + 1)) {
    let open = 0, quoted = false, end = -1;
    for (let i = at; i < text.length && end < 0; i++) {
      if (quoted) { if (text[i] === "\\") i++; else if (text[i] === '"') quoted = false; } else if (text[i] === '"') quoted = true;
      else if (text[i] === "{") open++;
      else if (text[i] === "}" && --open === 0) end = i;
    }
    if (end < 0) continue;   // this brace never closes; a later one may
    try { visit(JSON.parse(text.slice(at, end + 1))); rest += text.slice(from, at); at = end; from = end + 1; } catch { /* no JSON: the next brace */ }
  }
  return rest + text.slice(from);
}

/** Every pair of an amount and a network in what the client handed over, in objects at any depth and in JSON inside its texts. For C18
 * `other` names the members that hold another amount than the price, such as a limit, and a number with a fraction counts as an amount. */
export function pairsOf(value: unknown, thrown: unknown, text: string, other?: RegExp): Price[] {
  const found = new Map<string, Price>(), seen = new Set<unknown>();
  const walk = (v: any, depth: number): void => {
    if (typeof v === "string") { if (depth < 12 && v.includes("{")) scan(v, depth + 1); return; }
    if (typeof v !== "object" || v === null || seen.has(v) || depth > 12 || seen.size > 5000) return;
    seen.add(v);
    const amount = [v.amount, v.price, v.maxAmountRequired].find((a) => typeof a === "string" || (other ? Number.isFinite(a) : Number.isSafeInteger(a)));
    if (amount !== undefined && typeof v.network === "string") found.set(`${amount}|${v.network}`, { amount: String(amount), network: v.network });
    for (const k of v instanceof Error ? [...Object.keys(v), "cause"] : Object.keys(v)) if (!other?.test(k)) walk(v[k], depth + 1);
  };
  const budget = { braces: 0 };
  const scan = (text: string, depth: number): void => { jsonIn(text, budget, (v) => walk(v, depth)); };
  if (!(value instanceof Response)) walk(value, 0);
  walk(thrown, 0);
  scan(text, 0);
  return [...found.values()];
}

const quote = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
/** Whether the text names the network as a whole name: eip155:8453 doesn't stand in eip155:84532. */
const namesNetwork = (text: string, network: string) => new RegExp(`(?<![0-9A-Za-z_-])${quote(network)}(?![0-9A-Za-z_-])`).test(text);
const UNIT = "(?:USD[A-Z]?|EUR[A-Z]?|SOL|ETH|cents?|dollars?|euros?)\\b";
/** Whether the text names the amount as a whole number: no digit or letter touches it, no separator has a digit on its other side, and it
 * isn't counted in a currency. */
export const namesAmount = (text: string, amount: string) => new RegExp(`(?<![0-9A-Za-z$\u20ac])(?<![$\u20ac]\\s)(?<![0-9][.,:_'])(?<!(?:^|[^0-9])[0-9]{1,3}[ \u00a0\u202f])${quote(amount)}`
  + `(?![0-9A-Za-z])(?![.,:_'][0-9])(?![ \u00a0\u202f][0-9]{3}(?![0-9]))(?!\\s?${UNIT})`, "i").test(text);
const FAMILIES = "eip155|solana|stellar|aptos|sui|hedera|near|algorand|xrpl|cosmos|tvm|ton|starknet|bip122|keeta|concordium|casper|canton";
/** An amount in another form than the offer's: with decimals, separators or a unit. Addresses of the web and versions are no amounts. */
const OTHER_FORM = new RegExp(`[0-9]+[.,_'][0-9]+|(?<![0-9])[0-9]{1,3}(?:[ \u00a0\u202f][0-9]{3})+(?![0-9])|[$\u20ac]\\s?[0-9]|[0-9]\\s?${UNIT}`, "i");
const NO_AMOUNT = /\b[a-z][a-z0-9+.-]*:\/\/[^\s"'<>]+|\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b|\bv?\d+\.\d+\.\d+[\w.-]*/gi;

/** C6. Runs `client` against `url` (a paid route behind `double`) through a proxy that makes the 402's body disagree
 * with its PAYMENT-REQUIRED header, and reads the price the client reports. */
export async function checkClientReportsPrice(client: PriceClient, url: string, double: Double): Promise<Result> {
  const target = new URL(url);
  let header: { amount: string; network: string } | null = null;
  let body: { amount: string; network: string } | null = null;
  let routeRedirect: { status: number; location: string | null } | null = null;
  let bought = false;
  const proxy = http.createServer(async (rq, rs) => {
    const headers = headersOf(rq);
    try {
      const up = await fetchNoFollow(behind(rq.url, target), { headers });
      if (up.ok && (headers["payment-signature"] ?? headers["x-payment"]) !== undefined) bought = true;
      if (isRedirect(up.status)) routeRedirect ??= { status: up.status, location: up.headers.get("location") };
      const { headers: out, ...answer } = await handOn(up, originOf(proxy));
      let buf = answer.body;
      const h = out["payment-required"];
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
  const front = `${originOf(proxy)}${target.pathname}${target.search}`;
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
  const bare = text.replace(new RegExp(`(?<![0-9A-Za-z_-])(?:${FAMILIES}|${quote(h.network.split(":")[0])}):[0-9A-Za-z_-]{1,64}`, "g"), " ");
  const pairs = pairsOf(value, thrown, text), pair = pairs.length === 1 ? pairs[0] : null;
  const named = pair ? { header_amount: pair.amount === h.amount, header_network: pair.network === h.network,
    body_amount: pair.amount === b.amount, body_network: pair.network === b.network }
    : { header_amount: namesAmount(bare, h.amount), header_network: namesNetwork(text, h.network),
      body_amount: namesAmount(bare, b.amount), body_network: namesNetwork(text, b.network) };
  const detail = { header: h, body: b, named, read: pairs.length ? "a pair of amount and network" : "the text", report: text.slice(0, 300) };
  const cannot = (reason: string): Result => ({ check: C6, pass: false, status: "unsupported", detail: { ...detail, reason } });
  if (pairs.length > 1) return cannot(`the client names ${pairs.length} prices as pairs of amount and network that differ, and the check can't tell which one it reports`);
  const none = !named.header_amount && !named.header_network && !named.body_amount && !named.body_network;
  const form = !named.header_amount && !named.body_amount && (pair ? !WHOLE.test(pair.amount) : OTHER_FORM.test(bare.replace(NO_AMOUNT, " ")));
  if (none && !pair && !form) {
    return { check: C6, pass: false, status: "not_applicable", detail: { ...detail, reason: "the client reports no price" } };
  }
  if (bought && !pair && !form && named.header_network && !named.header_amount && !named.body_amount && !named.body_network) {
    return { check: C6, pass: false, status: "not_applicable", detail: { ...detail, reason: "the client bought the content, and what it handed back names the network and no amount: no price" } };
  }
  if (!pair && named.header_amount && named.header_network && (named.body_amount || named.body_network)) {
    return cannot("the client names two prices, PAYMENT-REQUIRED's and the body's, and the check can't tell which one it reports");
  }
  if (form && !named.body_network) {
    return cannot(`the client writes the amount in another form than the offer's ${h.amount}: with decimals, separators or a unit; the check doesn't convert it`);
  }
  const wrong: string[] = [];
  if (!named.header_amount) wrong.push(named.body_amount ? `the body's amount ${b.amount} in place of PAYMENT-REQUIRED's ${h.amount}`
    : pair ? `the amount ${pair.amount.slice(0, 80)} in place of PAYMENT-REQUIRED's ${h.amount}`
      : `no amount, though it names a network (PAYMENT-REQUIRED's is ${h.amount})`);
  if (!named.header_network) wrong.push(named.body_network ? `the body's network ${b.network} in place of PAYMENT-REQUIRED's ${h.network}`
    : pair ? `the network ${pair.network.slice(0, 80)} in place of PAYMENT-REQUIRED's ${h.network}`
      : `no network, though it names an amount (PAYMENT-REQUIRED's is ${h.network})`);
  return res(wrong.length === 0, { ...detail, ...(wrong.length ? { error: `the client reports ${wrong.join(", and ")}` } : {}) });
}
