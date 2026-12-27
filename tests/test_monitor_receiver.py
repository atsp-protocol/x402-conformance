"""XC-401: the receiver of the payment monitor's counts, and what the pages say about it. The front Worker runs in node with an
in-memory stand-in for the Durable Objects' storage and alarms, and a clock the test moves."""
from __future__ import annotations

import hashlib
import json
import re
import unittest
from pathlib import Path
from typing import Any

from tests.test_edge_cache import run_node, stub_durable_object

ROOT = Path(__file__).resolve().parent.parent
KEY, OTHER_KEY = "00" * 31 + "01", "00" * 31 + "02"
ID = hashlib.sha256(bytes.fromhex(KEY)).hexdigest()
FIELDS = ["network", "scheme", "phase", "outcome", "reason"]

WORLD = """
const START = Date.UTC(2026, 11, 23, 1, 30); let t = START; const realNow = Date.now; Date.now = () => t;
const HOUR = 3600000, DAY = 24 * HOUR;
class Storage {
  constructor() { this.m = new Map(); this.at = null; this.wrote = 0; }
  async get(k) { return structuredClone(this.m.get(k)); }
  async put(o) { this.wrote++; for (const [k, v] of Object.entries(o)) this.m.set(k, structuredClone(v)); }
  async delete(k) { this.wrote++; for (const x of [k].flat()) this.m.delete(x); }
  async list({ prefix }) { return new Map([...this.m].filter(([k]) => k.startsWith(prefix)).sort().map(([k, v]) => [k,
    structuredClone(v)])); }
  async deleteAll() { this.wrote++; this.m.clear(); this.at = null; }     // the alarm too, since compatibility date 2026-02-24
  async getAlarm() { return this.at; }
  async setAlarm(ms) { this.at = ms; }
}
const { default: front, MonitorCounts, UsageStats } = await import("./mcp-container/src/index.js");
const objects = new Map(), touched = [], containers = [];
const env = { SUITE_VERSION: "2.0.0", MONITOR_RECEIVER: "on", MONITOR_REPORTS_PER_MINUTE: "60", MONITOR_NEW_IDS_PER_DAY: "500",
  MCP: { getByName: (n) => { containers.push(n); return { fetch: async () => new Response("the container") }; } } };
env.MONITOR = { getByName: (name) => {
  touched.push(name);
  if (!objects.has(name)) { const storage = new Storage(); objects.set(name, { storage, o: new MonitorCounts({ storage },
    env) }); }
  return objects.get(name).o;
} };
/** Move the clock, and ring every alarm that falls due on the way, in order. */
const go = async (ms) => {
  const end = t + ms;
  for (;;) {
    const next = [...objects.values()].filter((x) => x.storage.at !== null && x.storage.at <= end).sort((a,
      b) => a.storage.at - b.storage.at)[0];
    if (!next) break;
    t = Math.max(t, next.storage.at); next.storage.at = null; await next.o.alarm();
  }
  t = end;
};
const KEY = "@KEY@", OTHER_KEY = "@OTHER@", ID = "@ID@";
const hidden = { "cf-connecting-ip": "203.0.113.77", "user-agent": "SellerName/9",
  referer: "https://shop.example.net/paid?k=s3cret", cookie: "c=tok3n" };
const row = (over = {}) => ({ network: "eip155:84532", scheme: "exact", phase: "after-handler", outcome: "settled",
  reason: "none", count: 1, ...over });
const report = (over = {}) => ({ format: "x402-conformance.monitor/1", id: ID, not_confirmed: 0, counts: [row()], ...over });
const ask = async (method, { key, body, path = "/monitor", headers = {} } = {}) => {
  const r = await front.fetch(new Request("https://mcp.invalid" + path, { method, body, headers: { ...hidden, ...headers,
    ...(key ? { authorization: `Bearer ${key}` } : {}) } }), env, {});
  const text = await r.text(); let json = null; try { json = JSON.parse(text); } catch {}
  return { status: r.status, text, json, retry: r.headers.get("retry-after"), store: r.headers.get("cache-control") };
};
const post = (over, raw) => ask("POST", { body: raw ?? JSON.stringify(report(over)) });
const held = () => [...objects].map(([name, x]) => [name, [...x.storage.m], x.storage.at]);
const total = async (key = KEY) => (await ask("GET", { key })).json.hours.flatMap((h) => h.counts).reduce((n,
  c) => n + c.count, 0);
"""


def world(script: str) -> Any:
    head = WORLD.replace("@KEY@", KEY).replace("@OTHER@", OTHER_KEY).replace("@ID@", ID)
    return run_node(head + script, stub_durable_object)


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def flat(text: str) -> str:
    return " ".join(text.split())


class Receiver(unittest.TestCase):
    def test_a_report_is_answered_by_the_worker_and_never_starts_the_container(self) -> None:
        r = world("""
const out = [await post(), await ask("GET", { key: KEY }), await ask("DELETE", { key: KEY }), await post({ id: "x" }),
  await ask("GET"),
  await ask("PUT", { body: "x" }), await ask("OPTIONS"), await ask("HEAD")];
env.MONITOR = { getByName: () => ({ fetch: async () => { throw new Error("down"); } }) };
out.push(await post(), await ask("GET", { key: KEY }), await ask("DELETE", { key: KEY }));
console.log(JSON.stringify({ status: out.map((x) => x.status), containers, got: out[1].json,
  down: out.slice(-3).map((x) => [x.retry, x.json?.ran]),
  store: out.slice(0, 5).map((x) => x.store) }));
""")
        self.assertEqual(r["status"], [204, 200, 204, 400, 401, 405, 405, 405, 503, 503, 503])
        self.assertEqual(r["containers"], [])
        self.assertEqual(r["down"], [["60", None]] * 3, "nobody claims to know what became of it")
        self.assertEqual(r["store"], ["no-store"] * 5)
        self.assertEqual(r["got"], {"format": "x402-conformance.monitor/1", "kept_days": 35, "hours": [
            {"hour": "2026-12-23T01:00Z", "not_confirmed": 0, "counts": [
                {"network": "eip155:84532", "scheme": "exact", "phase": "after-handler", "outcome": "settled", "reason": "none",
                 "count": 1}]}]})

    def test_a_report_with_any_other_field_value_or_size_is_refused_and_nothing_of_it_is_kept(self) -> None:
        r = world("""
const long = "x".repeat(33), bad = {
  field: { payer: "0xabc" }, hour: { hour: "2026-12-23T01:00Z" }, format: { format: "x402-conformance.monitor/2" },
    id: { id: ID.toUpperCase() },
  idShort: { id: "abc" }, lostText: { not_confirmed: "1" }, lostLess: { not_confirmed: -1 }, lostHalf: { not_confirmed: 0.5 },
    lostNone: { not_confirmed: null },
  noList: { counts: {} }, noRow: { counts: [null] }, listRow: { counts: [["a"]] }, rowField: { counts: [{ ...row(),
    payTo: "0xabc" }] },
  rowHour: { counts: [{ ...row(), hour: "2026-12-23T01" }] }, network: { counts: [row({ network: "https://shop.example" })] },
  networkLong: { counts: [row({ network: "eip155:" + long })] }, scheme: { counts: [row({ scheme: "Exact scheme" })] },
    schemeLong: { counts: [row({ scheme: long })] },
  phase: { counts: [row({ phase: "later" })] }, outcome: { counts: [row({ outcome: "paid" })] },
    reason: { counts: [row({ reason: "0x209693Bc6afc0C5328bA36FaF03C514EF312287C" })] },
  zero: { counts: [row({ count: 0 })] }, less: { counts: [row({ count: -3 })] }, half: { counts: [row({ count: 1.5 })] },
    text: { counts: [row({ count: "2" })] },
  huge: { counts: [row({ count: 1e15 })] }, second: { counts: [row(), row({ outcome: "paid" })] } };
const out = {};
for (const [name, over] of Object.entries(bad)) { const a = await post(over); out[name] = [a.status, a.text]; }
const few = report(); delete few.not_confirmed;
const raw = { empty: "", none: "null", list: "[]", broken: "{", number: "7", few: JSON.stringify(few),
  large: JSON.stringify(report({ counts: Array.from({ length: 80 }, (_, i) => row({ network: "eip155:" + i })) })),
    spaces: JSON.stringify(report()) + " ".repeat(8192) };
for (const [name, text] of Object.entries(raw)) { const a = await post(null, text); out[name] = [a.status, a.text]; }
const before = held().length;
const full = report({ counts: [] });
  while (JSON.stringify(full).length < 7900) full.counts.push(row({ network: "eip155:" + full.counts.length }));
const fits = (await post(null, JSON.stringify(full).padEnd(8192))).status;
console.log(JSON.stringify({ out, before, fits, containers }));
""")
        sizes = {"large", "spaces"}
        for name, (status, text) in r["out"].items():
            self.assertEqual(status, 413 if name in sizes else 400, name)
            self.assertNotRegex(text, r"0x|shop\.example|later|paid|payer", name)      # no answer says what it held
        self.assertGreater(len(r["out"]), 30)
        self.assertEqual((r["before"], r["fits"], r["containers"]), (0, 204, []), "no object was even asked")
        # what is known here is what the sender can say
        sender, here = read("ts/src/monitor.ts"), read("deploy/cloudflare/mcp-container/src/monitor.mjs")

        def names(code: str, const: str) -> list[str]:
            found = re.search(const + r"[^=]*= \[(.*?)\]", code, re.S)
            assert found is not None
            return re.findall(r'"([^"]+)"', found.group(1))
        self.assertEqual(names(here, "REASONS"), names(sender, "MONITOR_REASONS"))
        self.assertEqual(names(here, "PHASES"), names(sender, "MONITOR_PHASES") + ["other"])
        self.assertEqual(names(here, "OUTCOMES"), names(sender, "MONITOR_OUTCOMES") + ["other"])
        for const in ("NETWORK", "SCHEME"):
            shape = re.compile(rf"^const {const} = (/.*/);$", re.M)
            self.assertEqual(shape.findall(here), shape.findall(sender))
            self.assertEqual(len(shape.findall(here)), 1)
        hosted = read("ts/src/monitor-hosted.ts")
        self.assertIn('REPORT_FORMAT = "x402-conformance.monitor/1"', hosted)
        self.assertIn("REPORT_MAX_BYTES = 8_192", hosted)
        self.assertIn("MAX_BYTES = 8_192", here)

    def test_the_hour_is_the_receivers_own(self) -> None:
        r = world("""
await post(); await go(HOUR); await post(); await post();
console.log(JSON.stringify((await ask("GET", { key: KEY })).json.hours.map((h) => [h.hour, h.counts[0].count])));
""")
        self.assertEqual(r, [["2026-12-23T01:00Z", 1], ["2026-12-23T02:00Z", 2]])

    def test_reports_of_several_processes_under_one_key_add_up(self) -> None:
        r = world("""
await post({ not_confirmed: 2, counts: [row({ count: 5 }), row({ outcome: "refused", reason: "insufficient_funds",
  count: 1 })] });
await post({ not_confirmed: 3, counts: [row({ count: 7 }), row({ network: "eip155:8453", count: 4 })] });
const got = (await ask("GET", { key: KEY })).json.hours;
for (let n = 0; n < 12; n++) await post({ counts: Array.from({ length: 30 }, (_,
  i) => row({ network: "eip155:" + (1000 + 30 * n + i) })) });
const many = (await ask("GET", { key: KEY })).json.hours[0].counts;
console.log(JSON.stringify({ got, rows: many.length, beyond: many.filter((c) => c.network === "other"), sum: many.reduce((n,
  c) => n + c.count, 0) }));
""")
        self.assertEqual(len(r["got"]), 1)
        self.assertEqual(r["got"][0]["not_confirmed"], 5)
        self.assertEqual([(c["network"], c["outcome"], c["reason"], c["count"]) for c in r["got"][0]["counts"]],
                         [("eip155:84532", "settled", "none", 12), ("eip155:84532", "refused", "insufficient_funds", 1),
                          ("eip155:8453", "settled", "none", 4)])
        # an hour holds 256 rows and one more for the rest; no count is lost by it
        self.assertEqual((r["rows"], r["sum"]), (257, 17 + 360))
        self.assertEqual([set(c[f] for f in FIELDS) for c in r["beyond"]], [{"other"}])

    def test_only_the_key_reads_the_counts_and_the_id_does_not(self) -> None:
        r = world("""
await post();
const tries = { id: ID, other: OTHER_KEY, upper: "0".repeat(63) + "G", short: KEY.slice(1), none: undefined };
const out = {};
for (const [name, key] of Object.entries(tries)) { const a = await ask("GET", { key }); out[name] = [a.status,
  a.text.includes("eip155")]; }
for (const path of ["/monitor?key=" + KEY, "/monitor?id=" + ID]) out[path.slice(9, 12)] = [(await ask("GET",
  { path })).status, false];
const basic = await ask("GET", { headers: { authorization: "Basic " + KEY } });
console.log(JSON.stringify({ out, basic: basic.status, right: (await ask("GET", { key: KEY })).json.hours.length,
  gone: (await ask("DELETE", { key: ID })).status, still: await total() }));
""")
        self.assertEqual(r["out"], {"id": [200, False], "other": [200, False], "upper": [401, False], "short": [401, False],
                                    "none": [401, False], "key": [401, False], "id=": [401, False]})
        self.assertEqual((r["basic"], r["right"]), (401, 1))
        self.assertEqual((r["gone"], r["still"]), (204, 1), "the id deletes nothing of the key's")

    def test_the_key_deletes_everything_under_its_id_at_once(self) -> None:
        r = world("""
const other = { id: "@THEIRS@" };
await post(); await go(HOUR); await post(); await post(other);
const before = await total(), gone = (await ask("DELETE", { key: KEY })).status;
const left = held().filter(([name]) => name === ID)[0];
console.log(JSON.stringify({ before, gone, left: [left[1], left[2]], after: (await ask("GET", { key: KEY })).json.hours,
  theirs: await total(OTHER_KEY),
  twice: (await ask("DELETE", { key: KEY })).status, again: (await post()).status, now: await total() }));
""".replace("@THEIRS@", hashlib.sha256(bytes.fromhex(OTHER_KEY)).hexdigest()))
        self.assertEqual((r["before"], r["gone"], r["left"], r["after"]), (2, 204, [[], None], []))
        self.assertEqual((r["theirs"], r["twice"], r["again"], r["now"]), (1, 204, 204, 1))

    def test_hours_older_than_35_days_are_deleted_and_an_id_without_reports_is_gone_after_35_days(self) -> None:
        r = world("""
const mine = () => objects.get(ID).storage, hours = () => [...mine().m.keys()].filter((k) => k.startsWith("h:"));
await post(); await go(10 * DAY); await post();
await go(25 * DAY - 31 * 60000);                    // 24 Jan 2027 is past, one minute before the first hour is 35 days old
const out = { before: hours(), shown: await total() };
await go(60000); out.first = hours();               // the alarm took it, and nobody asked
await go(10 * DAY - HOUR); out.kept = hours();
await go(HOUR); out.gone = [...mine().m.keys()]; out.alarm = mine().at;
// a storage that cannot be reached when the alarm rings: tried again until it can
await post(); const real = mine().list; let broken = 0;
mine().list = async () => { broken++; throw new Error("down"); };
await go(35 * DAY + 5 * HOUR); out.broken = broken > 3; out.stays = hours().length;
const late = await objects.get(ID).o.monitor; mine().list = real;
out.unseen = (await late.read()).hours.length;      // over 35 days: shown to nobody even then
await go(HOUR); out.last = [...mine().m.keys()];
// a long time without an alarm: many hours at once
for (let i = 0; i < 250; i++) { await post(); t += HOUR; }
mine().at = null; t += 36 * DAY; await post(); await objects.get(ID).o.alarm(); out.many = hours().length;
console.log(JSON.stringify(out));
""")
        self.assertEqual(r["before"], ["h:2026-12-23T01", "h:2027-01-02T01"])
        self.assertEqual(r["shown"], 2)
        self.assertEqual(r["first"], ["h:2027-01-02T01"])
        self.assertEqual(r["kept"], ["h:2027-01-02T01"])
        self.assertEqual((r["gone"], r["alarm"]), ([], None), "an id that sent nothing for 35 days is gone whole")
        self.assertEqual((r["broken"], r["stays"], r["unseen"], r["last"], r["many"]), (True, 1, 0, [], 1))

    def test_one_key_may_read_and_delete_thirty_times_a_minute_and_an_ask_leaves_nothing_behind(self) -> None:
        r = world("""
const out = {}, n = (l, s) => l.filter((x) => x.status === s).length;
await post();
const asks = []; for (let i = 0; i < 31; i++) asks.push(await ask("GET", { key: KEY }));
out.asks = [n(asks, 200), asks[30].status, asks[30].retry, asks[30].json.ran, asks[30].json.not_done];
const gone = await ask("DELETE", { key: KEY }); out.gone = [gone.status, gone.json.not_done, gone.store];
out.posts = (await post()).status;                       // a report is counted by itself
out.other = (await ask("GET", { key: OTHER_KEY })).status;   // and so is every other key
const theirs = held().filter(([name]) => name !== ID && name !== "new-ids"); out.left = theirs.map((x) => [x[1], x[2]]);
await go(60000); out.next = [(await ask("GET", { key: KEY })).status, await total()];
out.deleted = (await ask("DELETE", { key: KEY })).status;
console.log(JSON.stringify(out));
""")
        self.assertEqual(r["asks"], [30, 429, "60", False, "the counts were not read"])
        self.assertEqual(r["gone"], [429, "the counts were not deleted", "no-store"])
        self.assertEqual((r["posts"], r["other"], r["left"]), (204, 200, [[[], None]]),
                         "an id that never reported holds nothing")
        self.assertEqual((r["next"], r["deleted"]), ([200, 2], 204))

    def test_an_id_over_its_limit_and_a_new_id_over_the_days_limit_are_answered_429_and_known_ids_go_on(self) -> None:
        r = world("""
const id = (n) => n.toString(16).padStart(64, "0"), out = {};
const first = []; for (let i = 0; i < 62; i++) first.push(await post());
out.minute = [first.filter((x) => x.status === 204).length, first[61].status, first[61].retry, first[61].json.ran,
  first[61].json.not_done];
out.kept = await total();
await go(20000);
objects.get(ID).o = new MonitorCounts({ storage: objects.get(ID).storage }, env);   // idle, dropped from memory
out.dropped = [(await post()).status, (await post()).retry]; await go(-20000);
await go(60000); out.next = (await post()).status;
env.MONITOR_NEW_IDS_PER_DAY = "3"; objects.delete("new-ids"); await post();
out.fresh = []; for (let i = 1; i <= 4; i++) { const a = await post({ id: id(i) }); out.fresh.push([a.status, a.retry]); }
out.known = [(await post()).status, (await post({ id: id(1) })).status];
out.nothing = held().filter(([name]) => name === id(4)).map((x) => x[1]);
await go(Date.UTC(2026, 11, 24) - t); out.tomorrow = (await post({ id: id(4) })).status;
console.log(JSON.stringify(out));
""")
        self.assertEqual(r["minute"], [60, 429, "60", False, "the report was not kept"])
        self.assertEqual((r["kept"], r["next"]), (60, 204))
        self.assertEqual(r["dropped"], [429, "40"], "the minute goes on when the object starts again")
        self.assertEqual([s for s, _ in r["fresh"]], [204, 204, 204, 429])
        self.assertEqual(r["fresh"][3][1], str(int((24 - 1.5) * 3600 - 60)), "until the next UTC day")
        self.assertEqual((r["known"], r["nothing"], r["tomorrow"]), ([204, 204], [[]], 204))
        # both are settings of the Worker, with the numbers the page gives
        config = json.loads(re.sub(r"^\s*//.*$", "", read("deploy/cloudflare/mcp-container/wrangler.jsonc"), flags=re.M))
        self.assertEqual((config["vars"]["MONITOR_REPORTS_PER_MINUTE"], config["vars"]["MONITOR_NEW_IDS_PER_DAY"]), ("60",
          "500"))
        self.assertIn({"name": "MONITOR", "class_name": "MonitorCounts"}, config["durable_objects"]["bindings"])
        self.assertEqual(config["exports"]["MonitorCounts"], {"type": "durable-object", "storage": "sqlite"})
        self.assertGreaterEqual(config["compatibility_date"], "2026-02-24", "deleteAll() deletes the alarm from this date on")

    def test_no_address_url_or_header_of_the_caller_is_stored(self) -> None:
        r = world("""
const said = []; console.log = (...a) => said.push(a.join(" ")); console.error = console.log; console.warn = console.log;
await post(); await post({ payer: "0xabc" }); await ask("GET", { key: KEY }); await ask("GET", { key: OTHER_KEY });
process.stdout.write(JSON.stringify({ held: held(), said, touched: [...new Set(touched)] }));
""")
        everything = json.dumps([r["held"], r["said"], r["touched"]])
        for private in ("203.0.113", "SellerName", "shop.example", "s3cret", "tok3n", KEY, OTHER_KEY, "0xabc"):
            self.assertNotIn(private, everything)
        self.assertEqual(r["said"], [])
        kept = dict((name, dict(rows)) for name, rows, _ in r["held"])
        self.assertRegex(json.dumps(kept[ID].pop("window")), r'^\{"start": \d+, "n": 1\}$')
        self.assertEqual(kept[ID], {"known": True, "h:2026-12-23T01": {
            "not_confirmed": 0, "rows": {"eip155:84532 exact after-handler settled none": 1}}})
        self.assertEqual(kept["new-ids"], {"day": {"day": "2026-12-23", "n": 1}})
        code = re.sub(r"//[^\n]*|/\*.*?\*/", "", read("deploy/cloudflare/mcp-container/src/monitor.mjs"), flags=re.S)
        self.assertEqual(re.findall(r"headers\.get\(([^)]*)\)", code), ['"authorization"'])
        self.assertNotIn("request.url", code)
        self.assertNotIn("console", code)

    def test_without_the_owners_setting_the_receiver_answers_404_and_stores_nothing(self) -> None:
        r = world("""
const out = [];
for (const v of [undefined, "", "off", "ON", "true", "1", true]) {
  env.MONITOR_RECEIVER = v;
  for (const m of ["POST", "GET", "DELETE", "PUT", "OPTIONS"]) out.push((await ask(m, { key: KEY,
    body: m === "POST" ? JSON.stringify(report()) : undefined })).status);
}
env.MONITOR_RECEIVER = "on"; const binding = env.MONITOR; env.MONITOR = undefined; out.push((await post()).status);
  env.MONITOR = binding;
const off = [touched.length, containers.length]; const on = (await post()).status;
env.MONITOR_RECEIVER = "off"; const again = (await ask("GET", { key: KEY })).status;
console.log(JSON.stringify({ out: [...new Set(out)], n: out.length, off, on, again }));
""")
        self.assertEqual(r, {"out": [404], "n": 36, "off": [0, 0], "on": 204, "again": 404})
        self.assertNotRegex(re.sub(r"^\s*//.*$", "", read("deploy/cloudflare/mcp-container/wrangler.jsonc"), flags=re.M),
                            "MONITOR_RECEIVER")

    def test_the_public_totals_hold_no_count_from_the_monitor(self) -> None:
        r = world("""
class Totals extends Storage { async get(k) { return Array.isArray(k) ? new Map(k.filter((x) => this.m.has(x)).map((x) => [x,
  this.m.get(x)])) : this.m.get(k); }
  async transaction(f) { return f(this); } }
const totals = new Totals(), object = new UsageStats({ storage: totals }, {}); let counted = 0;
env.STATS = { getByName: () => ({ fetch: (q) => { if (q.method === "POST") counted++; return object.fetch(q); } }) };
const before = (await ask("GET", { path: "/stats" })).json.windows;
for (let i = 0; i < 5; i++) await post({ counts: [row({ count: 100 })] });
await ask("GET", { key: KEY }); await ask("DELETE", { key: KEY });
console.log(JSON.stringify({ same: JSON.stringify(before) === JSON.stringify((await ask("GET",
  { path: "/stats" })).json.windows), counted, rows: totals.m.size }));
""")
        self.assertEqual(r, {"same": True, "counted": 0, "rows": 0})
        self.assertNotIn("monitor", read("deploy/cloudflare/stats.js").lower())


class Pages(unittest.TestCase):
    def signed(self, before: str, after: str) -> str:
        """The words the owner signed, between two texts of the task."""
        task = next(t for t in json.loads(read("proofline.json"))["tasks"] if t["id"] == "XC-401")
        found = re.search(re.escape(before) + "'(.+?)'" + re.escape(after), task["description"])
        assert found is not None, before
        return found.group(1)

    def paragraph(self, start: str) -> str:
        return flat(next(p for p in read("docs/legal/privacy.md").split("\n\n") if p.startswith(start))).replace("**", "")

    def test_the_privacy_page_says_what_the_monitor_sends_how_long_it_is_kept_and_how_to_delete_it(self) -> None:
        page = flat(read("docs/legal/privacy.md"))
        self.assertIn(self.signed("its third sentence becomes ", " A new paragraph follows the usage counts"), page)
        self.assertNotIn("in your own CI sends us nothing.", page)
        words = self.signed("A new paragraph follows the usage counts: ", " And one more")
        self.assertEqual(self.paragraph("**The payment monitor."), words)
        self.assertLess(page.index("**Usage counts.**"), page.index("**The payment monitor.**"))
        self.assertIn("by the hour for 35 days", words)
        here = read("deploy/cloudflare/mcp-container/src/monitor.mjs")
        self.assertIn("KEEP_DAYS = 35;", here)

    def test_the_privacy_page_says_what_is_kept_when_a_stamp_is_issued(self) -> None:
        self.assertEqual(self.paragraph("**Stamps."), self.signed("And one more: ", " GOVERNANCE.md says today"))

    def test_governance_says_what_is_free_and_what_takes_test_money(self) -> None:
        self.assertIn(self.signed("That sentence becomes: ", " No price and no charge for the monitor"),
          flat(read("GOVERNANCE.md")))
        self.assertNotIn("there is no paid tier", read("GOVERNANCE.md").lower())

    def test_the_monitor_page_shows_the_way_without_us_before_the_hosted_one(self) -> None:
        page = read("docs/MONITOR.md")
        own, hosted = page.index("paymentMonitor({ output: (counts)"), page.index("hostedOutput({ url")
        self.assertLess(own, page.index("## Several processes: the hosted receiver"))
        self.assertLess(page.index("## Several processes: the hosted receiver"), hosted)
        base = json.loads(read("deploy/cloudflare/hosts.json"))["mcp_base"]
        text = flat(page)
        for said in ("Everything above works without me", f"`{base}/monitor`",
          "nothing is sent until you set two things: the address and a key",
                     "The package holds no address", "The key itself is never in a report", "is given up after three seconds",
                     "never sent again, so no count arrives twice", "they may have arrived or not",
                       "The hour is the receiver's own",
                     "at most 8 KB", "256 rows an hour", "An hour is kept for 35 days",
                       "in no public total, listing, badge or report",
                     "can add false counts to it. They can read nothing", "60 reports a minute. 500 new ids are taken a day",
                     "one caller can use them up for that day", "It gives no warning when payments start to fail",
                       "It costs nothing"):
            self.assertIn(said, text)
        for const in ("ROWS_PER_HOUR = 256;", "REPORTS_PER_MINUTE = 60;", "NEW_IDS_PER_DAY = 500;"):
            self.assertIn(const, read("deploy/cloudflare/mcp-container/src/monitor.mjs"))
        deploy = flat(read("deploy/cloudflare/DEPLOY.md"))
        self.assertIn("only when the privacy page that says what it keeps is on `main`", deploy)
        self.assertIn("printf on | npx wrangler secret put MONITOR_RECEIVER", deploy)

    def test_the_openapi_document_describes_the_three_monitor_requests(self) -> None:
        doc = json.loads(read("docs/site/openapi.json"))
        ops = doc["paths"]["/monitor"]
        self.assertEqual({m: sorted(op["responses"]) for m, op in ops.items()}, {
            "post": ["204", "400", "404", "413", "429", "503"], "get": ["200", "401", "404", "429", "503"],
            "delete": ["204", "401", "404", "429", "503"]})
        schema = ops["post"]["requestBody"]["content"]["application/json"]["schema"]
        self.assertEqual(sorted(schema["properties"]), ["counts", "format", "id", "not_confirmed"])
        self.assertEqual(sorted(schema["properties"]["counts"]["items"]["properties"]), sorted([*FIELDS, "count"]))
        self.assertFalse(schema["additionalProperties"] or schema["properties"]["counts"]["items"]["additionalProperties"])
        self.assertEqual([m for m, op in ops.items() if op.get("security")], ["get", "delete"], "a report needs no key")
        self.assertEqual(doc["components"]["securitySchemes"]["monitorKey"]["scheme"], "bearer")


if __name__ == "__main__":
    unittest.main()
