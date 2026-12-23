// The hosted usage counters (XC-315): checks run, MCP sessions, tool calls by tool name, Range hits and cache hits.
// A counter is a metric name, a tool name from the list below, an hour and a number. The checked URL, the caller's
// address and every other part of a request never reach this file's store: `event` refuses anything not on the lists.
//
// The counts live in one Durable Object class of the MCP Worker (UsageStats, SQLite storage), which the Range Worker
// reaches through a binding to that Worker. A row is "h:<hour>:<metric>:<tool>"; after 8 days it is added to
// "d:<day>:<metric>:<tool>". Nothing is sampled, and no account token is needed to write or read them.
// Counting happens after the answer: `record` never throws, and its caller never waits for it.

export const METRICS = ["checks_run", "mcp_sessions", "tool_calls", "range_hits", "cache_hits"];
// The tools the hosted surface serves; tests/test_stats.py holds this list equal to the code that registers them.
export const TOOLS = ["x402_check_payment_required", "x402_explain_check", "x402_share_case", "x402_adoption_plan", "x402_full_run"];
const CHECK_TOOLS = ["x402_check_payment_required", "x402_full_run"];
const HOUR = 3_600_000;
const KEEP_HOURS = 8 * 24;
export const WINDOWS = { "24h": 24, "7d": 7 * 24, all: null };
const BADGES = { checks_run: ["checks", "24h"], mcp_sessions: ["MCP sessions", "7d"], tool_calls: ["tool calls", "7d"],
  range_hits: ["Range hits", "7d"], cache_hits: ["cache hits", "7d"] };
const IN_WORDS = { "24h": "in 24 hours", "7d": "in 7 days", all: "in all" };

/** One countable event, or an error: only a known metric, and a known tool name for tool_calls alone. */
export function event(metric, tool = "") {
  if (!METRICS.includes(metric)) throw new Error("not a counter");
  if (metric === "tool_calls" ? !TOOLS.includes(tool) : tool !== "") throw new Error("not a tool of the hosted surface");
  return [metric, tool];
}

const hourOf = (ms) => new Date(ms).toISOString().slice(0, 13);   // 2026-12-21T22, UTC: text order is time order

/** The store, over a Durable Object's storage (get, put, delete, list). One object instance handles one call at a
 * time between awaits of its own storage, so a read followed by a write here is never interleaved with another. */
export class Counters {
  constructor(storage, now = Date.now) { this.storage = storage; this.now = now; }

  async add(events) {
    const hour = hourOf(this.now());
    const by = new Map();
    for (const [metric, tool] of events) {
      const [m, t] = event(metric, tool);
      const k = `h:${hour}:${m}:${t}`;
      by.set(k, (by.get(k) ?? 0) + 1);
    }
    if (!by.size) return;
    const [had, since, folded] = [await this.storage.get([...by.keys()]), await this.storage.get("since"),
      await this.storage.get("folded")];
    const rows = Object.fromEntries([...by].map(([k, n]) => [k, (had.get(k) ?? 0) + n]));
    if (!since) rows.since = hour.slice(0, 10);
    await this.storage.put(rows);
    if (folded !== hour) await this.fold(hour);
  }

  /** Move the hours older than 8 days into their day. The new days, the deletions and the mark are one atomic write. */
  async fold(hour) {
    const oldest = hourOf(this.now() - KEEP_HOURS * HOUR);
    const old = await this.storage.list({ prefix: "h:", end: `h:${oldest}` });
    const days = new Map();
    for (const [k, n] of old) {
      const d = `d:${k.slice(2, 12)}:${k.slice(16)}`;
      days.set(d, (days.get(d) ?? 0) + n);
    }
    await this.storage.transaction(async (tx) => {
      const had = days.size ? await tx.get([...days.keys()]) : new Map();
      await tx.put({ ...Object.fromEntries([...days].map(([k, n]) => [k, (had.get(k) ?? 0) + n])), folded: hour });
      for (const k of old.keys()) await tx.delete(k);
    });
  }

  async totals() {
    const now = this.now();
    const [hours, days, since] = [await this.storage.list({ prefix: "h:" }), await this.storage.list({ prefix: "d:" }),
      await this.storage.get("since")];
    const zero = () => ({ ...Object.fromEntries(METRICS.map((m) => [m, 0])),
      tools: Object.fromEntries(TOOLS.map((t) => [t, 0])) });
    const windows = Object.fromEntries(Object.keys(WINDOWS).map((w) => [w, zero()]));
    const count = (w, rest, n) => {
      const i = rest.indexOf(":"), m = rest.slice(0, i), t = rest.slice(i + 1);
      windows[w][m] += n;
      if (t) windows[w].tools[t] = (windows[w].tools[t] ?? 0) + n;
    };
    for (const [k, n] of hours) {
      for (const [w, size] of Object.entries(WINDOWS)) {
        if (size === null || k.slice(2, 15) > hourOf(now - size * HOUR)) count(w, k.slice(16), n);
      }
    }
    for (const [k, n] of days) count("all", k.slice(13), n);
    return { schema: "x402-conformance.usage/1", since: since ?? null, read_at: new Date(now).toISOString(),
      note: "whole hours, UTC, the current one included; numbers only", windows };
  }

  /** The Durable Object's own requests: POST adds events, anything else answers the totals. */
  async handle(request) {
    if (request.method === "POST") { await this.add(await request.json()); return new Response(null, { status: 204 }); }
    return Response.json(await this.totals());
  }
}

const store = (env) => env.STATS.getByName("all");

/** Count events after the answer. A missing binding, a refused event or a failed write changes nothing for the caller. */
export function record(env, ctx, events) {
  const work = (async () => {
    const list = await events;
    if (list.length) await store(env).fetch(new Request("https://stats/", { method: "POST", body: JSON.stringify(list) }));
  })().catch(() => {});
  if (ctx?.waitUntil) ctx.waitUntil(work);
}

/** The events of one answered MCP request. `out` is its JSON-RPC answer; `cached` says the edge answered it, so a check
 * was answered but none was run. */
export function mcpEvents(msg, out, cached = false) {
  if (!msg || typeof msg !== "object" || Array.isArray(msg)) return [];
  if (msg.method === "initialize") return out?.result ? [event("mcp_sessions")] : [];
  const tool = msg.params?.name;
  if (msg.method !== "tools/call" || !TOOLS.includes(tool)) return [];
  const list = [event("tool_calls", tool)];
  if (cached) list.push(event("cache_hits"));
  else if (CHECK_TOOLS.includes(tool) && out?.result && out.result.isError !== true) list.push(event("checks_run"));
  return list;
}

const headers = { "access-control-allow-origin": "*", "cache-control": "public, max-age=60" };

/** GET /stats and /stats/badge/<metric>.json, or null for any other path. */
export async function statsAnswer(path, env) {
  const m = /^\/stats\/badge\/([a-z_]+)\.json$/.exec(path);
  if (!(path === "/stats" || m)) return null;
  if (m && !METRICS.includes(m[1])) return Response.json({ error: "no such counter" }, { status: 404, headers });
  try {
    const r = await store(env).fetch(new Request("https://stats/"));
    if (r.status !== 200) throw new Error("no totals");
    const totals = await r.json();
    if (!m) return Response.json(totals, { headers });
    const [label, w] = BADGES[m[1]];
    return Response.json({ schemaVersion: 1, label: `${label} ${IN_WORDS[w]}`,
      message: totals.windows[w][m[1]].toLocaleString("en-US"), color: "blue" }, { headers });
  } catch {
    return Response.json({ error: "the counters cannot be read now" }, { status: 503,
      headers: { "access-control-allow-origin": "*", "retry-after": "60" } });
  }
}
