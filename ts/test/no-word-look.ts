// A look by hand at one or more rows: node dist/test/no-word-look.js "<row>" [...]. Prints, for each check, what came for each request that was turned: P pass, F fail,
// u unsupported, n not applicable, - no result, T the probe threw.
import "./test-pay-to.js";
import { idOf, look, sideBySide, turnsOf } from "./no-word-frame.js";
import { ROWS as FIRST_ROWS } from "./no-word-rows.js";
import { SCHEME_ROWS } from "./no-word-rows-schemes.js";

const ROWS = { ...FIRST_ROWS, ...SCHEME_ROWS };
const letter: Record<string, string> = { pass: "P", fail: "F", unsupported: "u", not_applicable: "n" };
for (const name of process.argv.slice(2)) {
  const row = ROWS[name], from = Date.now(), sound = await look(row, null), out: Record<string, string[]> = {}, fails = new Map<string, string>();
  console.log(`== ${name}: ${sound.seen.length} requests, ${Date.now() - from} ms: ${sound.results.map((r) => `${idOf(r)}=${r.status}`).join(" ")}`);
  console.log(sound.seen.map((s) => `${s.n}${s.paid ? "$" : ""}${s.nthSignIn ? "s" : ""}:${s.method === "GET" ? "" : s.method}${s.rpc ?? s.path.slice(0, 24)}`).join(" "));
  await sideBySide(turnsOf(sound.seen.length), 8, async (t) => {
    const key = `${t.behind ? "behnd" : t.alone ? "alone" : "from "} ${String(t.status).padStart(3)}`;
    const { results: rs, threw } = await look(row, t);
    if (threw) fails.set(`THREW ${key}`, `n=${t.n}: ${threw}`);
    for (const id of new Set([...row.ids, ...rs.map(idOf)])) {
      const mine = rs.filter((r) => idOf(r) === id);
      (out[`${id.padEnd(5)} ${key}`] ??= [])[t.n - 1] = threw ? "T" : mine.map((r) => letter[r.status] ?? "?").join("") || "-";
      for (const r of mine) if (r.status === "fail" && !fails.has(`${id} ${key}`)) fails.set(`${id} ${key}`, `n=${t.n}: ${JSON.stringify(r.detail).slice(0, 360)}`);
    }
  });
  for (const k of Object.keys(out).sort()) console.log(`${k} ${out[k].join(" ")}`);
  for (const [k, v] of fails) console.log(`${k} ${v}`);
  console.log(`${Date.now() - from} ms`);
}
