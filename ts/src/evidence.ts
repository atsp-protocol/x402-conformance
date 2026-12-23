// What produced a report, in one object with the same members from every way of running a check (XC-387), and the log
// that --log writes. The twin of src/x402conf/evidence.py, whose `x402conf evidence verify` checks both. Nothing is signed
// and nothing is sent.
import { createHash } from "node:crypto";
import { writeFileSync } from "node:fs";
import { basename } from "node:path";
import { CATALOGUE_SHA256 } from "./catalogue-hash.js";
import { fetchNoFollow } from "./nofollow.js";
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
export interface RunFacts { options?: Record<string, unknown>; log?: { file: string; sha256: string };
  /** The decoded PaymentRequired of the 402 this run read, for buyer_facts (XC-407); it stands in no other member. */
  required?: unknown }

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
const BODY_MAX = 1 << 20;
const sha = (b: Uint8Array | string) => createHash("sha256").update(b).digest("hex");
const list = (h: HeadersInit | undefined) =>
  [...new Headers(h)].map(([k, v]) => [k, SECRET.has(k.toLowerCase()) ? "(not written)" : v]);

/** --log FILE: a fetch that keeps each request with its answer, and the writer. A credential's value is never written, and
 * of a request's body only its size and hash: --body's file stays the caller's. */
export function requestLog(base: typeof fetch = fetchNoFollow) {
  const entries: Record<string, unknown>[] = [];
  const bodies: Promise<void>[] = [];
  const logged: typeof fetch = async (input, init) => {
    const body = typeof init?.body === "string" ? Buffer.from(init.body) : null;
    const entry: Record<string, unknown> = { n: entries.length + 1, at: new Date().toISOString(),
      method: (init?.method ?? "GET").toUpperCase(), url: input instanceof Request ? input.url : String(input),
      request_headers: list(init?.headers), request_body: body ? { bytes: body.length, sha256: sha(body) } : null,
      status: null, headers: [], body: "", body_bytes_read: 0 };
    entries.push(entry);
    let r: Response;
    try { r = await base(input, init); } catch (e) { entry.error = e instanceof Error ? e.name : "Error"; throw e; }
    entry.status = r.status;
    entry.headers = list(r.headers);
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
      entry.body = Buffer.concat(parts).subarray(0, BODY_MAX).toString("utf8");
      entry.body_bytes_read = n;
    })());
    const out = new Response(a, { status: r.status, statusText: r.statusText, headers: r.headers });
    Object.defineProperty(out, "url", { value: r.url });
    return out;
  };
  return { fetch: logged,
    async write(path: string, release: string): Promise<{ file: string; sha256: string }> {
      await Promise.race([Promise.all(bodies), new Promise((ok) => setTimeout(ok, 2000).unref())]);
      const text = [{ schema: LOG_SCHEMA, written_by: `x402-conformance-svm ${release}` }, ...entries]
        .map((e) => JSON.stringify(e)).join("\n") + "\n";
      writeFileSync(path, text);
      return { file: basename(path), sha256: sha(text) };
    } };
}
