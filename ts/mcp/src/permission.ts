// XC-318: a hosted assessment is GET-only unless the target's own origin serves a permission record.
//
// The hosted service cannot tell a real permission from typed text, so free text unlocks nothing. Serving a record at
// <origin>/.well-known/x402-conformance-permission.json is the proof of control: only the origin's operator can put it
// there. The record names that origin, the checks it allows and their methods, a purpose, an expiry and who
// authorised it. It is fetched with the process's fetch (in the hosted process, the outbound guard), at most 64 KiB.
import { createHash } from "node:crypto";

export const PERMISSION_PATH = "/.well-known/x402-conformance-permission.json";
const MAX_RECORD = 64 * 1024;

/** The checks a hosted assessment runs only with a record, and the method each one sends. */
export const GATED: Record<string, string> = { R16a: "HEAD", R24: "GET", D1: "GET" };

/** R24's label as the suite's probe writes it (ts/src/header.ts); a test holds the two equal. */
export const R24_LABEL = "R24 a malformed, non-base64 or non-object payment header gets 402 or 400 with a structured "
  + "error, never a 5xx or an unhandled exception";

export interface PermissionRecord {
  origin: string;
  checks: Record<string, string[]>;   // check id -> the methods it may send, e.g. {"R16a": ["HEAD"]}
  purpose: string;
  expires: string;                     // ISO 8601
  authorised_by: string;
}

export type Permission =
  | { ok: true; record: PermissionRecord; url: string; sha256: string }
  | { ok: false; url: string; reason: string };

function valid(r: any): r is PermissionRecord {
  return r && typeof r === "object" && typeof r.origin === "string" && r.checks && typeof r.checks === "object"
    && !Array.isArray(r.checks) && Object.values(r.checks).every((m) => Array.isArray(m) && m.every((x) => typeof x === "string"))
    && typeof r.purpose === "string" && r.purpose.trim() !== "" && typeof r.expires === "string"
    && typeof r.authorised_by === "string" && r.authorised_by.trim() !== "";
}

/** Fetch and check the record the origin of `target` serves. Never throws: a missing or bad record is a reason. */
export async function fetchPermission(target: string, now = Date.now()): Promise<Permission> {
  let origin: string;
  try { origin = new URL(target).origin; } catch { return { ok: false, url: "", reason: "the target is not a URL" }; }
  const url = origin + PERMISSION_PATH;
  let text: string;
  try {
    const res = await fetch(url, { redirect: "manual", signal: AbortSignal.timeout(10_000) });
    if (res.status !== 200) return { ok: false, url, reason: `no permission record: ${url} answered ${res.status}` };
    const buf = Buffer.from(await res.arrayBuffer());
    if (buf.length > MAX_RECORD) return { ok: false, url, reason: `the permission record is larger than ${MAX_RECORD} bytes` };
    text = buf.toString("utf8");
  } catch (e) {
    return { ok: false, url, reason: `no permission record: ${String(e instanceof Error ? e.message : e).slice(0, 160)}` };
  }
  let rec: unknown;
  try { rec = JSON.parse(text); } catch { return { ok: false, url, reason: "the permission record is not JSON" }; }
  if (!valid(rec)) return { ok: false, url, reason: "the permission record lacks origin, checks, purpose, expires or authorised_by" };
  if (rec.origin !== origin) return { ok: false, url, reason: `the permission record names ${rec.origin}, not ${origin}` };
  const exp = Date.parse(rec.expires);
  if (!Number.isFinite(exp) || exp <= now) return { ok: false, url, reason: "the permission record has expired" };
  return { ok: true, record: rec, url, sha256: createHash("sha256").update(text).digest("hex") };
}

/** Why `check` may not run under `p`, or null when the record allows it with its method. */
export function notAllowed(p: Permission, check: string): string | null {
  if (!p.ok) return p.reason;
  const methods = p.record.checks[check];
  if (!methods || !methods.includes(GATED[check])) {
    return `the permission record at ${p.url} does not allow ${check} with ${GATED[check]}`;
  }
  return null;
}
