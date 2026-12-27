// What produced a report, in one object with the same members from every way of running a check (XC-387), and the log
// that --log writes. The twin of src/x402conf/evidence.py, whose `x402conf evidence verify` checks both. Nothing is signed
// and nothing is sent.
import { createHash } from "node:crypto";
import { writeFileSync } from "node:fs";
import { basename } from "node:path";
import { CATALOGUE_SHA256 } from "./catalogue-hash.js";
import { fetchNoFollow, NOT_WRITTEN } from "./nofollow.js";
import { checksAtWork, type Note } from "./request-lines.js";
import { sourceCommit } from "./source-commit.js";

export const CATALOGUE_SCHEMA = "x402-conformance.check-catalog/2";
export const LOG_SCHEMA = "x402-conformance.request-log/1";
export type RunAs = "cli" | "ci" | "mcp" | "hosted";

export interface Evidence {
  suite_version: string;
  /** The commit the suite was built from; null when this copy does not know it. It is never guessed. */
  source_commit: string | null;
  catalogue_schema: string; catalogue_sha256: string;
  /** The ids that were graded. */
  checks: string[];
  target: string; run_as: RunAs; os: string; runtime: string;
  /** The options that change what is graded, as they were given. */
  options: Record<string, unknown>;
  run_at: string;
  log_file: string | null; log_sha256: string | null;
}
export interface RunFacts {
  /** XC-486: checks that nobody named the input for; the run is not complete. */
  untold?: readonly string[]; options?: Record<string, unknown>; log?: { file: string; sha256: string };
  /** The decoded PaymentRequired of the 402 this run read, for buyer_facts (XC-407); it stands in no other member. */
  required?: unknown;
  /** For each line of the log, the ids of the checks that sent it (XC-474); it stands in no member of its own. */
  asked?: readonly (readonly string[])[] }

let commit: string | null | undefined;

/** cli, ci, mcp or hosted. A hosted process says so itself; a run inside a CI job is ci, whatever started it. */
export function runAs(via: string, env: NodeJS.ProcessEnv = process.env): RunAs {
  if (env.X402CONF_RUN_AS === "hosted") return "hosted";
  if (via === "mcp") return "mcp";
  if (via === "action" || via === "gitlab" || env.GITHUB_ACTIONS === "true" || ["true", "1"].includes((env.CI ?? "").toLowerCase())) return "ci";
  return "cli";
}

export function evidenceOf(results: { check: string; status?: string }[], target: string, via: string, release: string,
    run_at: string, facts: RunFacts = {}): Evidence {
  commit ??= sourceCommit();
  const ids = results.filter((r) => r.status !== "not_run" && r.status !== "unsupported")
    .map((r) => r.check.split(" ")[0].replace(/:$/, ""));
  return { suite_version: release, source_commit: commit, catalogue_schema: CATALOGUE_SCHEMA, catalogue_sha256: CATALOGUE_SHA256,
    checks: [...new Set(ids)], target, run_as: runAs(via), os: `${process.platform} ${process.arch}`,
    runtime: `node ${process.versions.node}`, options: { ...(facts.options ?? {}) }, run_at,
    log_file: facts.log?.file ?? null, log_sha256: facts.log?.sha256 ?? null };
}

// Never written to a log: what lets its reader act as the caller.
const SECRET = new Set(["authorization", "proxy-authorization", "cookie", "set-cookie"]);
// Nor a signed payment, of version 2 or 1: whoever holds one can spend it until it ends. Its length is written (XC-474).
const PAYMENT = new Set(["payment-signature", "x-payment", "sign-in-with-x"]);
const signedIn = (p: any): string[] => [p?.signature, p?.transaction, p?.payload?.signature, p?.payload?.transaction].filter((x) => typeof x === "string");
/** What is signed in a payment that a paid tool's call carries in its body. */
function secretsInBody(body: string): string[] {
  if (!body.includes("x402/payment")) return [];
  try { return signedIn(JSON.parse(body)?.params?._meta?.["x402/payment"]).filter((s) => s.length >= SECRET_MIN); } catch { return []; }
}
const HIDDEN = "(not written)", REPEATS = "(not written: it repeats a header the probe sent)", SECRET_MIN = 16;
const BODY_MAX = 1 << 20;
const sha = (b: Uint8Array | string) => createHash("sha256").update(b).digest("hex");
const list = (h: HeadersInit | undefined, hide: (text: string) => boolean = () => false) =>
  [...new Headers(h)].map(([k, v]) => [k, SECRET.has(k.toLowerCase()) || PAYMENT.has(k.toLowerCase()) || hide(v) ? HIDDEN : v]);
const credential = (k: string) => PAYMENT.has(k.toLowerCase()) || (SECRET.has(k.toLowerCase()) && k.toLowerCase() !== "set-cookie");

/** What an answer must not bring back into the log: the value of a credential, a token behind its scheme, and what is signed in a payment. */
function secretsIn(name: string, value: string): string[] {
  const out = [value, ...value.split(/[ ;,]+/)];
  if (PAYMENT.has(name.toLowerCase())) {
    try { out.push(...signedIn(JSON.parse(Buffer.from(value, "base64").toString("utf8")))); } catch { /* no payment: its value alone */ }
  }
  return out.filter((s) => s.length >= SECRET_MIN);
}

/** --log FILE: a fetch that keeps each request with its answer, and the writer. The value of a credential or a payment is never
 * written, its length is, and of a request's body only its size and hash: --body's file stays the caller's. */
export function requestLog(base: typeof fetch = fetchNoFollow) {
  const entries: Record<string, unknown>[] = [];
  const bodies: Promise<void>[] = [];
  const asked: (readonly string[])[] = [], secrets = new Set<string>();
  const keep = (entry: Record<string, unknown>, sent: [string, string][], known?: ReadonlySet<string>): void => {
    const hidden = sent.filter(([k]) => credential(k) || (known && !known.has(k.toLowerCase())));
    for (const [k, v] of hidden) for (const s of secretsIn(k, v)) secrets.add(s);
    if (hidden.length) entry.not_written = hidden.map(([header, v]) => ({ header: header.toLowerCase(), length: v.length }));
    entries.push(entry); asked.push(checksAtWork());
  };
  // an answer that repeats one, as it was sent or as JSON or an address writes it; a body cut at its limit may end inside one
  const repeats = (text: string, cut = false): boolean => {
    const forms = [text, text.replaceAll("\\/", "/"), text.replace(/%2b/gi, "+").replace(/%2f/gi, "/").replace(/%3d/gi, "=")];
    return [...secrets].some((s) => forms.some((f) => f.includes(s) || (cut && f.includes(s.slice(0, SECRET_MIN)))));
  };
  const through = (by: typeof fetch, note?: string): typeof fetch => async (input, init) => {
    const hide = (init as { [NOT_WRITTEN]?: (text: string) => boolean } | undefined)?.[NOT_WRITTEN];
    const body = typeof init?.body === "string" ? Buffer.from(init.body) : null;
    const entry: Record<string, unknown> = { n: entries.length + 1, at: new Date().toISOString(),
      method: (init?.method ?? "GET").toUpperCase(), url: input instanceof Request ? input.url : String(input),
      request_headers: list(init?.headers, hide), request_body: body ? { bytes: body.length, sha256: sha(body) } : null,
      status: null, headers: [], body: "", body_bytes_read: 0, ...(note ? { note } : {}) };
    keep(entry, [...new Headers(init?.headers)]);
    if (body) for (const s of secretsInBody(body.toString("utf8"))) secrets.add(s);
    let r: Response;
    try { r = await by(input, init); } catch (e) { entry.error = e instanceof Error ? e.name : "Error"; throw e; }
    entry.status = r.status;
    entry.headers = list(r.headers, hide);
    if (!r.body) return r;
    // the check reads one branch, the log the other; the log stops at 1 MiB and waits for no answer that does not end
    const [a, b] = r.body.tee();
    bodies.push((async () => {
      const reader = b.getReader();
      const parts: Uint8Array[] = [];
      let n = 0;
      try {
        for (let c = await reader.read(); !c.done && n < BODY_MAX; c = await reader.read()) { parts.push(c.value); n += c.value.length; }
      } catch { /* the answer broke off: what came is kept */ }
      reader.cancel().catch(() => undefined);
      const text = Buffer.concat(parts).subarray(0, BODY_MAX).toString("utf8");
      entry.body = hide?.(text) ? REPEATS : text;
      entry.body_bytes_read = n;
    })());
    const out = new Response(a, { status: r.status, statusText: r.statusText, headers: r.headers });
    Object.defineProperty(out, "url", { value: r.url });
    return out;
  };
  /** A request that doesn't go by fetch, or that somebody else sent: its answer is said afterwards, without its body where nobody read it. */
  const note: Note = (method, url, headers, bodyBytes = 0, known) => {
    const entry: Record<string, unknown> = { n: entries.length + 1, at: new Date().toISOString(), method: method.toUpperCase(), url,
      request_headers: headers.map(([k, v]) => [k.toLowerCase(), SECRET.has(k.toLowerCase()) || PAYMENT.has(k.toLowerCase()) || (known && !known.has(k.toLowerCase())) ? HIDDEN : v]),
      request_body: bodyBytes ? { bytes: bodyBytes } : null, status: null, headers: [], body: "", body_bytes_read: 0 };
    keep(entry, headers, known);
    return { answered: (status, got = [], body = "") => { entry.status = status; entry.headers = list(got); entry.body = body.slice(0, BODY_MAX); entry.body_bytes_read = Buffer.byteLength(body); },
      failed: (why) => { if (entry.status === null) entry.error = why; } };
  };
  return { fetch: through(base), through, note, asked: asked as readonly (readonly string[])[],
    async write(path: string, release: string): Promise<{ file: string; sha256: string }> {
      await Promise.race([Promise.all(bodies), new Promise((ok) => setTimeout(ok, 2000).unref())]);
      for (const e of entries) {
        e.headers = (e.headers as [string, string][]).map(([k, v]) => [k, repeats(v) ? HIDDEN : v]);
        if (repeats(e.body as string, (e.body_bytes_read as number) >= BODY_MAX)) e.body = REPEATS;
      }
      const text = [{ schema: LOG_SCHEMA, written_by: `x402-conformance-svm ${release}` }, ...entries]
        .map((e) => JSON.stringify(e)).join("\n") + "\n";
      writeFileSync(path, text);
      return { file: basename(path), sha256: sha(text) };
    } };
}
