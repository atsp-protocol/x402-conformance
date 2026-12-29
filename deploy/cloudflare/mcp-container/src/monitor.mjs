// The receiver of the payment monitor's counts (XC-401, docs/MONITOR.md). It is answered in the Worker and never starts a
// container, and it is off, with a 404, until the owner sets MONITOR_RECEIVER to "on" (DEPLOY.md).
//
//   POST /monitor     one report, as ts/src/monitor-hosted.ts sends it: 204
//   GET /monitor      with the key as a bearer token: the counts by hour
//   DELETE /monitor   with the key: everything under its id is deleted at once
//
// Each id has an object of its own. An id is the SHA-256 of a key; the key is hashed here and kept nowhere. A report with a field,
// a value or a size that is not known is refused whole, and no answer says what it held. The hour is this server's. The
// caller's address and headers are not read, except the bearer token.
//
// An hour is deleted 35 days after it began, by the object's alarm, also when nobody asks any more. When the last one is gone
// everything of the id is.
import { idOf, refusal } from "./front.mjs";

export const PATH = "/monitor";
export const FORMAT = "x402-conformance.monitor/1";
export const MAX_BYTES = 8_192;
export const KEEP_DAYS = 35;
export const ROWS_PER_HOUR = 256;          // what is beyond is added to one row in which every field is "other"
export const REPORTS_PER_MINUTE = 60;      // of one id; the setting MONITOR_REPORTS_PER_MINUTE
export const ASKS_PER_MINUTE = 30;         // GET and DELETE together, of one id; counted in memory alone, so an ask leaves nothing behind
export const NEW_IDS_PER_DAY = 500;        // of everybody together; the setting MONITOR_NEW_IDS_PER_DAY
const MAX_COUNT = 1_000_000_000;           // so that no sum of an hour leaves the whole numbers
const HOUR = 3_600_000;
const NEW_IDS = "new-ids";                 // the one object that counts them; an id is 64 hex characters, so no id has this name

// The same lists and shapes as ts/src/monitor.ts; tests/test_monitor_receiver.py holds them equal.
const PHASES = ["before-handler", "after-handler", "cancel", "other"];
const OUTCOMES = ["settled", "refused", "unknown", "other"];
export const REASONS = [
  "insufficient_funds", "invalid_exact_evm_payload_authorization_valid_after", "invalid_exact_evm_payload_authorization_valid_before",
  "invalid_exact_evm_payload_authorization_value_mismatch", "invalid_exact_evm_payload_signature",
  "invalid_exact_evm_payload_recipient_mismatch", "invalid_exact_evm_facilitator_insufficient_balance", "invalid_network",
  "invalid_payload", "invalid_payment_requirements", "invalid_scheme", "unsupported_scheme", "invalid_x402_version", "invalid_transaction_state", "unexpected_verify_error",
  "unexpected_settle_error", "settlement_pending",
  "invalid_exact_evm_signature", "invalid_exact_evm_insufficient_balance", "invalid_exact_evm_network_mismatch",
  "invalid_exact_evm_nonce_already_used", "invalid_exact_evm_transaction_failed", "invalid_exact_evm_transaction_simulation_failed",
  "invalid_exact_evm_transfer_event_mismatch", "permit2_allowance_required", "permit2_amount_mismatch",
  "permit2_deadline_expired", "permit2_insufficient_balance", "permit2_invalid_nonce", "permit2_simulation_failed",
  "invalid_exact_svm_network_mismatch", "invalid_exact_svm_payload_amount_mismatch", "invalid_exact_svm_payload_mint_mismatch",
  "invalid_exact_svm_payload_recipient_mismatch", "invalid_exact_svm_recipient_ata_missing", "invalid_exact_svm_transaction_failed",
  "invalid_exact_svm_transaction_simulation_failed", "invalid_exact_svm_verification_failed", "duplicate_settlement",
  "transaction_failed",
];
const NETWORK = /^(?:[-a-z0-9]{3,8}:[-_a-zA-Z0-9]{1,32}|[a-z][-a-z0-9]{0,31})$/;
const SCHEME = /^[a-z][-a-z0-9]{0,31}$/;
const HEX = /^[0-9a-f]{64}$/;
const FIELDS = ["network", "scheme", "phase", "outcome", "reason"];
const BEYOND = FIELDS.map(() => "other").join(" ");

const only = (o, keys) => o !== null && typeof o === "object" && !Array.isArray(o)
  && Object.keys(o).length === keys.length && keys.every((k) => Object.hasOwn(o, k));
const shaped = (v, shape) => typeof v === "string" && shape.test(v);
const whole = (n, least) => Number.isSafeInteger(n) && n >= least && n <= MAX_COUNT;

/** The report when every part of it is known, else null. */
export function reportOf(text) {
  let r;
  try { r = JSON.parse(text); } catch { return null; }
  if (!only(r, ["format", "id", "not_confirmed", "counts"]) || r.format !== FORMAT || !shaped(r.id, HEX)
    || !whole(r.not_confirmed, 0) || !Array.isArray(r.counts)) return null;
  const good = r.counts.every((c) => only(c, [...FIELDS, "count"]) && shaped(c.network, NETWORK) && shaped(c.scheme, SCHEME)
    && PHASES.includes(c.phase) && OUTCOMES.includes(c.outcome) && (c.reason === "none" || c.reason === "other" || REASONS.includes(c.reason))
    && whole(c.count, 1));
  return good ? r : null;
}

const hourOf = (ms) => new Date(ms).toISOString().slice(0, 13);   // 2026-12-23T01, UTC: text order is time order
const endOf = (hour) => Date.parse(`${hour}:00:00Z`) + KEEP_DAYS * 24 * HOUR;

/** What one object holds, over a Durable Object's storage: the counts of one id, or, in the object named NEW_IDS, how many
 *  ids were new today. The storage lets no other call in between a read and the write that follows it. */
export class Monitor {
  #asks = { start: 0, n: 0 };   // this minute's GETs and DELETEs; gone when the idle object is dropped from memory
  #window = null;      // { start, n }: this minute's reports. It is stored with each report too: an idle object is dropped from memory
  constructor(storage, { now = Date.now, perMinute = REPORTS_PER_MINUTE, newPerDay = NEW_IDS_PER_DAY } = {}) {
    this.storage = storage; this.now = now; this.perMinute = perMinute; this.newPerDay = newPerDay;
  }

  /** Seconds until this id may send again, or 0. */
  async #wait() {
    this.#window ??= await this.storage.get("window") ?? { start: 0, n: 0 };
    const t = this.now();
    if (t - this.#window.start >= 60_000) this.#window = { start: t, n: 0 };
    if (this.#window.n < this.perMinute) { this.#window.n++; return 0; }
    return Math.max(1, Math.ceil((this.#window.start + 60_000 - t) / 1000));
  }

  /** Seconds until the counts of this id may be read or deleted again, or 0. It writes nothing: an id that never reported stays unknown. */
  #askWait() {
    const t = this.now();
    if (t - this.#asks.start >= 60_000) this.#asks = { start: t, n: 0 };
    if (this.#asks.n < ASKS_PER_MINUTE) { this.#asks.n++; return 0; }
    return Math.max(1, Math.ceil((this.#asks.start + 60_000 - t) / 1000));
  }

  async add({ counts, not_confirmed }, admitted) {
    if (!admitted) {
      const wait = await this.#wait();
      if (wait) return { limited: "id", retry_after_s: wait };
      if (!await this.storage.get("known")) return { unknown: true };
    }
    const hour = hourOf(this.now()), key = `h:${hour}`;
    const held = await this.storage.get(key) ?? { not_confirmed: 0, rows: {} };
    const rows = new Map(Object.entries(held.rows));
    for (const c of counts) {
      let k = FIELDS.map((f) => c[f]).join(" ");
      if (!rows.has(k) && rows.size >= ROWS_PER_HOUR) k = BEYOND;
      rows.set(k, (rows.get(k) ?? 0) + c.count);
    }
    // the alarm first: nothing may lie here that nothing would delete
    if (await this.storage.getAlarm() === null) await this.storage.setAlarm(endOf(hour));
    await this.storage.put({ known: true, window: this.#window ?? { start: this.now(), n: 1 }, [key]: { not_confirmed: held.not_confirmed + not_confirmed, rows: Object.fromEntries(rows) } });
    return {};
  }

  async read() {
    const all = await this.storage.list({ prefix: "h:" }), hours = [];
    for (const [k, held] of all) {
      const hour = k.slice(2);
      if (endOf(hour) <= this.now()) continue;
      hours.push({ hour: `${hour}:00Z`, not_confirmed: held.not_confirmed, counts: Object.entries(held.rows).map(([row, count]) => {
        const values = row.split(" ");
        return { ...Object.fromEntries(FIELDS.map((f, i) => [f, values[i]])), count };
      }) });
    }
    return { format: FORMAT, kept_days: KEEP_DAYS, hours };
  }

  /** One more new id today? The day is a UTC day. */
  async admit() {
    const t = this.now(), day = new Date(t).toISOString().slice(0, 10), had = await this.storage.get("day");
    const n = had?.day === day ? had.n : 0;
    if (n >= this.newPerDay) return { limited: "new", retry_after_s: Math.max(1, Math.ceil((Date.parse(day) + 24 * HOUR - t) / 1000)) };
    await this.storage.put({ day: { day, n: n + 1 } });
    return {};
  }

  /** Delete the hours that are over 35 days old, and come back for the next one. */
  async alarm() {
    try {
      const hours = [...(await this.storage.list({ prefix: "h:" })).keys()].map((k) => k.slice(2)).sort();
      const old = hours.filter((h) => endOf(h) <= this.now()), next = hours[old.length];
      if (next === undefined) { await this.storage.deleteAll(); return; }   // the alarm goes with it
      await this.storage.setAlarm(endOf(next));
      for (let i = 0; i < old.length; i += 100) await this.storage.delete(old.slice(i, i + 100).map((h) => `h:${h}`));
    } catch {
      await this.storage.setAlarm(this.now() + HOUR);   // the storage was out of reach: again in an hour, for as long as it takes
    }
  }

  /** The object's own requests; only this file makes them. */
  async handle(request) {
    const m = await request.json();
    if (m.op === "add") return Response.json(await this.add(m.report, m.admitted));
    if (m.op === "read" || m.op === "delete") {
      const wait = this.#askWait();
      if (wait) return Response.json({ limited: "asks", retry_after_s: wait });
    }
    if (m.op === "read") return Response.json(await this.read());
    if (m.op === "admit") return Response.json(await this.admit());
    if (m.op === "delete") { await this.storage.deleteAll(); return Response.json({}); }
    return new Response(null, { status: 400 });
  }
}

const setting = (v, fallback) => /^[1-9]\d{0,8}$/.test(String(v ?? "")) ? Number(v) : fallback;
export const limitsOf = (env) => ({ perMinute: setting(env.MONITOR_REPORTS_PER_MINUTE, REPORTS_PER_MINUTE),
  newPerDay: setting(env.MONITOR_NEW_IDS_PER_DAY, NEW_IDS_PER_DAY) });

async function ask(env, name, message) {
  const answer = await env.MONITOR.getByName(name).fetch(new Request("https://monitor/", { method: "POST", body: JSON.stringify(message) }));
  if (answer.status !== 200) throw new Error("no answer");
  return answer.json();
}

/** The body, or null when it is larger than a report may be: no more than that is read. */
async function bodyOf(request) {
  if (!request.body) return "";
  const reader = request.body.getReader(), parts = [];
  let n = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    if ((n += value.length) > MAX_BYTES) { await reader.cancel().catch(() => {}); return null; }
    parts.push(value);
  }
  return new TextDecoder().decode(await new Blob(parts).arrayBuffer());
}

/** The id of the key in the Authorization header, or null. */
async function idOfKey(request) {
  const key = /^Bearer ([0-9a-f]{64})$/i.exec(request.headers.get("authorization") ?? "")?.[1].toLowerCase();
  if (!key) return null;
  const bytes = Uint8Array.from(key.match(/../g), (h) => parseInt(h, 16));
  return [...new Uint8Array(await crypto.subtle.digest("SHA-256", bytes))].map((b) => b.toString(16).padStart(2, "0")).join("");
}

const NO_STORE = { "cache-control": "no-store" };
const says = (status, error, headers = {}) => Response.json({ error }, { status, headers: { ...NO_STORE, ...headers } });

/** POST, GET and DELETE /monitor. */
export async function monitorAnswer(request, env) {
  if (env.MONITOR_RECEIVER !== "on" || !env.MONITOR) return new Response("not found", { status: 404, headers: { "content-type": "text/plain" } });
  const more = { id: idOf(request) }, post = request.method === "POST";
  try {
    if (post) {
      const text = await bodyOf(request);
      if (text === null) return says(413, `a report holds at most ${MAX_BYTES} bytes`);
      const report = reportOf(text);
      if (!report) return says(400, `not a report in the format ${FORMAT}`);
      let told = await ask(env, report.id, { op: "add", report });
      if (told.unknown) {
        told = await ask(env, NEW_IDS, { op: "admit" });
        if (!told.limited) told = await ask(env, report.id, { op: "add", report, admitted: true });
      }
      if (!told.limited) return new Response(null, { status: 204, headers: NO_STORE });
      return refusal(429, { ...more, retryAfterS: told.retry_after_s, notDone: "the report was not kept", error: told.limited === "id"
        ? "limited: too many reports of this id in a minute" : "limited: no more new ids are taken today" });
    }
    if (request.method !== "GET" && request.method !== "DELETE") return says(405, "GET, POST or DELETE", { allow: "GET, POST, DELETE" });
    const id = await idOfKey(request);
    if (!id) return says(401, "the key is needed: Authorization: Bearer and its 64 hex characters", { "www-authenticate": "Bearer" });
    const get = request.method === "GET", told = await ask(env, id, { op: get ? "read" : "delete" });
    if (told.limited) return refusal(429, { ...more, retryAfterS: told.retry_after_s, error: "limited: too many requests with this key in a minute",
      notDone: get ? "the counts were not read" : "the counts were not deleted" });
    if (get) return Response.json(told, { headers: NO_STORE });
    return new Response(null, { status: 204, headers: NO_STORE });
  } catch {
    return refusal(503, { ...more, ran: null, retryAfterS: 60, error: "the monitor's counts cannot be reached now",
      notDone: request.method === "GET" ? "the counts were not read" : `it is not known whether the ${post ? "report was kept" : "counts were deleted"}` });
  }
}
