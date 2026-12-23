// `x402conf-svm ci-file --from REPORT` (XC-375): the CI file that repeats the kind of run a report is of, byte for byte what
// src/x402conf/ci_file.py writes. A report may come from anybody, and what is written here runs in the reader's own CI: the file is
// one of a few fixed texts, and only an address of a plain form gets from the report into it.
import { DATA } from "./ci-file-data.js";

const PUBLIC = /^https:\/\/[A-Za-z0-9](?:[A-Za-z0-9.-]{0,250}[A-Za-z0-9])?(?::[0-9]{1,5})?(?:\/[A-Za-z0-9._~/%-]{0,500})?$/;
const LOCAL = /^http:\/\/(?:127\.0\.0\.1|localhost)(?::[0-9]{1,5})?\/[A-Za-z0-9._~/%-]{0,500}$/;
const SELF = /^https:\/\/(?:localhost|127\.[0-9.]+|0\.0\.0\.0)(?:[:/]|$)/i;
const MODES: Record<string, string> = { "resource-GET-only": "resource-402", "resource-unpaid": "resource-402", "live-GET-only": "facilitator-supported" };
const NAMES: Record<string, string> = { "resource-server": "LOCAL_PAID_URL", "resource-402": "PAID_URL", "facilitator-supported": "FACILITATOR_URL" };
const MAX_TARGETS = 20;
// What the CI step of each kind grades. A report with any other check is of another run: a client's, a discovery API's, an agent's
// or an MCP tool's. A file for it would show a green tick that says nothing about what the report is of.
const GRADES: Record<string, RegExp> = { "resource-server": /^R\d/, "resource-402": /^(?:P\d|R16a\b|R24\b)/, "facilitator-supported": /^S\d/, "self-test": /^[FS]\d/ };
// A piece of a path that looks like a key: 20 or more letters and digits, mixed, or a UUID. An EVM address or hash is none.
const KEY = /(?=[A-Za-z]*[0-9])(?=[0-9]*[A-Za-z])[A-Za-z0-9]{20,}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}/i;
const HEX = /0x(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})(?![0-9A-Za-z])/g;
const OTHER_RUN = "the CI step can't repeat this kind of run (a client, a discovery API, an agent, an MCP tool, the demo): run "
  + "the same command in a step of your own";

/** No file can be written from this report, and why. */
export class NoFile extends Error {}
const obj = (v: unknown): v is Record<string, any> => typeof v === "object" && v !== null && !Array.isArray(v);

/** Whether the CI step of this kind repeats a run that graded these checks. */
export function repeatable(kind: string, checks: unknown[], subject?: unknown, method = "GET"): boolean {
  return Object.hasOwn(GRADES, kind) && (subject === undefined || subject === null) && (kind !== "resource-402" || method.toUpperCase() === "GET")
    && checks.every((c) => typeof c === "string" && GRADES[kind].test(c));
}

/** The names of the checks in a report's results, or in those of each target. */
function checksOf(rows: unknown): unknown[] {
  const list = Array.isArray(rows) ? rows : obj(rows) && Object.values(rows).every(Array.isArray) ? Object.values(rows).flat() : [];
  return list.flatMap((r) => obj(r) && Array.isArray(r.checks) ? r.checks.filter(obj).map((c) => c.check ?? null) : obj(r) && "check" in r ? [r.check] : []);
}

function runOf(doc: unknown): { kind: string; targets: string[]; method: string } {
  if (!obj(doc)) throw new NoFile("the file holds no report of this suite");
  let kind: unknown, at: unknown[];
  if (doc.schema === "x402-conformance.report/1") { kind = doc.kind; at = [doc.target]; }
  else if (doc.mode === "resource-advertised") {
    throw new NoFile("a run over a list of advertised addresses needs that list beside it: docs/ADVERTISED.md shows its CI step");
  } else if (Array.isArray(doc.results) && typeof doc.mode === "string" && Object.hasOwn(MODES, doc.mode)) {
    kind = MODES[doc.mode]; at = doc.results.filter(obj).map((r) => r.target);
  } else if (obj(doc.results) && Object.hasOwn(doc.results, "reference")) { kind = "self-test"; at = []; }
  else throw new NoFile("the file holds no report of this suite");
  if (typeof kind !== "string" || !Object.hasOwn(DATA.templates.github, kind)) throw new NoFile("the report is of a kind this command doesn't know");
  if (!repeatable(kind, checksOf(doc.results), doc.subject)) throw new NoFile(OTHER_RUN);
  const made = obj(doc.provenance) ? doc.provenance.run : doc.evidence;
  const options = obj(made) && obj(made.options) ? made.options : {};
  const method = doc.method || options.method || "GET";
  return { kind, targets: at.filter((a): a is string => typeof a === "string"), method: typeof method === "string" ? method : "GET" };
}

/** The file's text and the placeholders left in it. Throws NoFile when the report has no such run. */
export function ciFile(doc: unknown, opts: { gitlab?: boolean } = {}): { text: string; left: string[] } {
  const { kind, targets, method } = runOf(doc);
  const from = DATA.templates[opts.gitlab ? "gitlab" : "github"];
  if (!Object.hasOwn(from, kind)) throw new NoFile("the GitLab template has no such run; leave out --gitlab, or run the command itself in a job of your own");
  let text = from[kind];
  if (kind === "resource-402" && method.toUpperCase() !== "GET") {
    throw new NoFile("the run asked with another method than GET, and the CI step sends GET alone: run `x402conf resource` with "
      + "--method, --body and --operator-permission in a step of your own");
  }
  const form = kind === "resource-server" ? LOCAL : PUBLIC, all = new Set(targets);
  const good = [...all].filter((a) => form.test(a) && !SELF.test(a) && !KEY.test(a.replace(HEX, "")));
  if (Object.hasOwn(NAMES, kind) && good.length && good.length === all.size && good.length <= MAX_TARGETS) {
    text = text.replaceAll(`<${NAMES[kind]}>`, () => kind === "resource-server" ? good[0] : good.join(" "));
  }
  const left = Object.keys(DATA.rules).filter((n) => text.includes(`<${n}>`));
  if (left.length) {
    const cut = text.indexOf("\n");
    text = `${text.slice(0, cut)}\n# Before you commit it, put your own value in place of each of these:\n`
      + left.map((n) => `#   ${n}: ${DATA.rules[n]}\n`).join("") + text.slice(cut + 1);
  }
  return { text, left };
}
