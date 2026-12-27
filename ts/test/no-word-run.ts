// Runs the rows of the standing test, a quarter in each of the files no-word-everywhere-1 to -4; the gate over all of them is in no-word-everywhere.test.ts.
import "./test-pay-to.js";
import assert from "node:assert/strict";
import { test } from "node:test";
import { grouped, idOf, look, type Row, sideBySide, turnsOf, wrongWords } from "./no-word-frame.js";
import { ROWS as FIRST_ROWS } from "./no-word-rows.js";
import { SCHEME_ROWS } from "./no-word-rows-schemes.js";

export const ROWS: Record<string, Row> = { ...FIRST_ROWS, ...SCHEME_ROWS };
const PARTS = 4;
/** The rows of one file, counted from 1: every fourth. */
export const partOf = (n: number): [string, Row][] => Object.entries(ROWS).filter((_, i) => i % PARTS === n - 1);

export function runRows(n: number): void {
  for (const [name, row] of partOf(n)) {
    test(`${name} (${row.ids.join(", ")}): a sound shop with a bad moment is not failed, and not passed where that moment decides`, async () => {
      const sound = await look(row, null);
      for (const id of row.ids) {
        const mine = sound.results.filter((r) => idOf(r) === id);
        assert.ok(mine.length && mine.every((r) => r.status === "pass" || (r.status === "not_applicable" && (r.detail as any)?.deprecated)), `control: ${id}: ${JSON.stringify(mine)}`);
      }
      const wrong: string[] = [];
      await sideBySide(turnsOf(sound.seen.length), 8, async (turn) => { const r = await look(row, turn); wrong.push(...wrongWords(row, turn, r.results, r.turned, r.threw)); });
      assert.equal(wrong.length, 0, `\n${grouped(wrong).join("\n")}`);
    });
  }
}
