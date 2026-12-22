// P13 (XC-347): two mistakes in a bazaar declaration that P9 cannot see when the seller's own schema allows them:
// bodyFields, where the pinned extension names the fields body and bodyType, and a NUL escape in a schema pattern, which
// by the reports of sellers some validators refuse. The seller's own schema is what the extension makes binding, so P13
// fails as a warning, never as an error. It is the TypeScript port of bazaar_lint in src/x402conf/discovery.py.
import type { CheckResult } from "./report.js";

export const P13 = "P13 a bazaar declaration is free of two known traps: bodyFields, and a NUL escape in a schema pattern (the " +
  "seller's own schema is what the extension makes binding: a warning)";
/** How much of a declaration the lint walks; past it P13 says that it stopped. */
export const LINT_NODES = 20_000;
// A NUL as a pattern can hold it: the character itself (a JSON "\u0000" becomes it), or one of the regex escapes for it.
const NUL = /\x00|(?<!\\)(?:\\\\)*\\(?:x00|u0000|u\{0+\}|0(?![0-9])|c@)/;
const obj = (x: unknown): x is Record<string, unknown> => typeof x === "object" && x !== null && !Array.isArray(x);
// Python cuts a path to 200 characters (code points), so this does too.
const cut = (s: string) => Array.from(s).slice(0, 200).join("");

/** P13 on a decoded PaymentRequired. Emitted only when extensions.bazaar is an object. It walks info and schema with a
 * stack and a budget, never by recursion: the declaration is a stranger's text. */
export function bazaarLint(pr: unknown): CheckResult[] {
  const ext = obj(pr) ? pr.extensions : null;
  const bz = obj(ext) ? ext.bazaar : null;
  if (!obj(bz)) return [];
  const probs: string[] = [];
  let seen = 0;
  const stack: [string, unknown][] = [["info", bz.info], ["schema", bz.schema]];
  while (stack.length && seen < LINT_NODES) {
    const [at, v] = stack.pop() as [string, unknown];
    seen += 1;
    if (obj(v)) {
      for (const [k, x] of Object.entries(v)) {
        const here = cut(`${at}.${k}`);
        if (k === "bodyFields") probs.push(`${here}: bodyFields is not a field of the pinned extension, which names body and bodyType`);
        if (at.startsWith("schema") && k === "pattern" && typeof x === "string" && NUL.test(x)) {
          probs.push(`${here}: the pattern holds a NUL escape, which some validators refuse`);
        }
        if (at.startsWith("schema") && k === "patternProperties" && obj(x)) {
          for (const name of Object.keys(x)) {
            if (NUL.test(name)) probs.push(`${here}: a pattern holds a NUL escape, which some validators refuse`);
          }
        }
        stack.push([here, x]);
      }
    } else if (Array.isArray(v)) {
      v.forEach((x, i) => stack.push([cut(`${at}[${i}]`), x]));
    }
  }
  // sorted as Python's sorted() sorts: by code point
  const sorted = [...probs].sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));
  const detail: Record<string, unknown> = { problems: sorted.slice(0, 20) };
  if (stack.length) detail.stopped_after = LINT_NODES;
  return [{ check: P13, pass: probs.length === 0, status: probs.length === 0 ? "pass" : "fail", severity: "warning", detail }];
}
