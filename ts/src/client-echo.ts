// C10, a client sends back the extensions it was offered (XC-350). The specification says of extensions: "Servers
// advertise supported extensions in PaymentRequired, and clients echo them in PaymentPayload. The client must include at
// least the info received; it may append additional info but cannot delete or overwrite existing info."
// (x402-specification-v2.md, the section on extensions). A seller that declares an extension, for example
// payment-identifier, relies on getting it back: a client that drops it or changes it breaks what the seller built on it.
//
// checkClientEchoesExtensions puts a recording proxy on loopback in front of a paid route, reads the extensions of the
// route's PAYMENT-REQUIRED and those of the payment the client sends, and holds the second to the first: every extension
// offered is in the payment, and its info is there with every member it was offered with, unchanged. What the client adds
// is never a fault. With no extension in the offer the check does not apply.
import http from "node:http";
import type { AddressInfo } from "node:net";
import { decodePaymentRequiredHeader } from "@x402/core/http";
import type { Double } from "./double.js";
import type { Result } from "./probe.js";
import { notApplicable, type ClientSigningOptions } from "./client-offers.js";
import { fetchNoFollow, isRedirect, redirectDetail } from "./nofollow.js";
import { upstreamFailed } from "./upstream.js";

export const C10 = "C10 client: the extensions it was offered are in its payment, with the info it received unchanged (V2, extensions)";

/** A client under test: it fetches `url`, pays the 402 and returns the final response. */
export type EchoClient = (url: string) => Promise<Response>;

const obj = (v: unknown): v is Record<string, unknown> => !!v && typeof v === "object" && !Array.isArray(v);
/** The info a client must send back for one extension: its `info` member, or the whole value when it has none. */
const infoOf = (ext: unknown): unknown => (obj(ext) && "info" in ext ? ext.info : ext);

/** True when `sent` holds everything `offered` holds, unchanged: an object member by member, anything else as it is. */
export function holds(offered: unknown, sent: unknown): boolean {
  if (obj(offered)) return obj(sent) && Object.keys(offered).every((k) => k in sent && holds(offered[k], sent[k]));
  return JSON.stringify(offered) === JSON.stringify(sent);
}

/** Why the extensions of a payment are not the offered ones, one line for each extension; empty when they are. */
export function echoProblems(offered: Record<string, unknown>, sent: unknown): string[] {
  const got = obj(sent) ? sent : {};
  return Object.keys(offered).flatMap((name) => {
    if (!(name in got)) return [`dropped: the payment carries no "${name}" extension`];
    return holds(infoOf(offered[name]), infoOf(got[name])) ? []
      : [`changed: the info of "${name}" is not what was offered (a member is missing or has another value)`];
  });
}

const res = (pass: boolean, detail: unknown): Result => ({ check: C10, pass, status: pass ? "pass" : "fail", detail });

/** C10. Puts a recording proxy in front of `url` (a paid route behind `double`), runs the client through it, and holds
 * the extensions of each payment the client sends to the ones the route offered. */
export async function checkClientEchoesExtensions(client: EchoClient, url: string, double: Double,
    opts: ClientSigningOptions = {}): Promise<Result> {
  const target = new URL(url);
  let offered: Record<string, unknown> | null = null;
  const payments: { extensions: string[]; problems: string[] }[] = [];
  let routeRedirect: { status: number; location: string | null } | null = null;
  const proxy = http.createServer(async (rq, rs) => {
    const headers: Record<string, string> = {};
    for (const [k, v] of Object.entries(rq.headers)) if (typeof v === "string" && k !== "host") headers[k] = v;
    const sig = headers["payment-signature"];
    if (sig !== undefined && offered) {
      let sent: unknown;
      try { sent = JSON.parse(Buffer.from(sig, "base64").toString("utf8"))?.extensions; } catch { sent = undefined; }
      payments.push({ extensions: obj(sent) ? Object.keys(sent) : [], problems: echoProblems(offered, sent) });
    }
    try {
      const up = await fetchNoFollow(new URL(rq.url ?? "/", target), { headers });
      if (isRedirect(up.status)) routeRedirect ??= { status: up.status, location: up.headers.get("location") };
      const h = up.headers.get("payment-required");
      if (up.status === 402 && h && !offered) {
        try {
          const ext = (decodePaymentRequiredHeader(h) as { extensions?: unknown }).extensions;
          offered = obj(ext) ? ext : {};
        } catch { offered = {}; }
      }
      const out: Record<string, string> = {};
      up.headers.forEach((v, k) => { if (k !== "content-length" && k !== "transfer-encoding") out[k] = v; });
      rs.writeHead(up.status, out);
      rs.end(Buffer.from(await up.arrayBuffer()));
    } catch (e) {
      upstreamFailed(rs, e, "C10 client proxy");
    }
  });
  await new Promise<void>((ok) => proxy.listen(0, "127.0.0.1", ok));
  const front = `http://127.0.0.1:${(proxy.address() as AddressInfo).port}${target.pathname}${target.search}`;
  double.mode = "reference";
  let status = 0;
  let thrown: string | undefined;
  try {
    const final = await client(front);
    status = final.status;
    await final.arrayBuffer().catch(() => null);
  } catch (e) { thrown = String(e); }
  await new Promise<void>((ok) => { proxy.closeAllConnections(); proxy.close(() => ok()); });

  const moved = routeRedirect as { status: number; location: string | null } | null;
  if (payments.length === 0 && moved) {
    return { check: C10, pass: false, status: "unsupported", detail: { final_status: status,
      ...redirectDetail(moved.status, moved.location) } };
  }
  const names = Object.keys(offered ?? {});
  if (offered && names.length === 0) {
    return { check: C10, pass: false, status: "not_applicable", detail: { final_status: status,
      reason: "the offer carries no extension, so there is nothing for the client to send back" } };
  }
  if (opts.signsPayments === false && payments.length === 0) return notApplicable(C10, status, thrown);
  const bad = payments.flatMap((p) => p.problems);
  const error = !offered ? "the route did not answer 402 with a PAYMENT-REQUIRED header, so nothing was graded"
    : payments.length === 0 ? "the client sent no payment, so nothing was graded"
      : bad.length ? [...new Set(bad)].join("; ") : undefined;
  return res(!error, { offered: names, payments, final_status: status, ...(thrown ? { client_error: thrown.slice(0, 300) } : {}),
    ...(error ? { error } : {}) });
}
