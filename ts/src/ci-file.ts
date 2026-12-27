// `x402conf-svm ci-file --from REPORT` (XC-375): the CI file that repeats the kind of run a report is of, byte for byte what
// src/x402conf/ci_file.py writes. A report may come from anybody, and what is written here runs in the reader's own CI: the file is
// one of a few fixed texts, and only an address of a plain form gets from the report into it, and for a shop the options its run was given, in forms of their own.
import { DATA } from "./ci-file-data.js";

const PUBLIC = /^https:\/\/[A-Za-z0-9](?:[A-Za-z0-9.-]{0,250}[A-Za-z0-9])?(?::[0-9]{1,5})?(?:\/[A-Za-z0-9._~/%-]{0,500})?$/;
const LOCAL = /^http:\/\/(?:127\.0\.0\.1|localhost)(?::[0-9]{1,5})?\/[A-Za-z0-9._~/%-]{0,500}$/;
const LOCAL_BASE = /^http:\/\/(?:127\.0\.0\.1|localhost)(?::[0-9]{1,5})?\/?$/;
const SELF = /^https:\/\/(?:localhost|127\.[0-9.]+|0\.0\.0\.0)(?:[:/]|$)/i;
const MODES: Record<string, string> = { "resource-GET-only": "resource-402", "resource-unpaid": "resource-402", "live-GET-only": "facilitator-supported" };
const NAMES: Record<string, string> = { "resource-server": "LOCAL_PAID_URL", "resource-402": "PAID_URL", "facilitator-supported": "FACILITATOR_URL",
  "resource-402-method": "PAID_URL", "resource-server-method": "LOCAL_ROUTE_URL", "mcp-tool": "LOCAL_MCP_URL", "mcp-tool-unpaid": "LOCAL_MCP_URL", "mcp-tool-remote": "MCP_URL", facilitator: "LOCAL_FACILITATOR_URL" };
/** The runs whose address is on the machine itself: the address is taken from the report when it has this form, and never another. */
const ON_THIS_MACHINE = ["resource-server", "resource-server-method", "mcp-tool", "mcp-tool-unpaid", "facilitator"];
const METHOD = /^(?:POST|PUT|PATCH|DELETE)$/, TOOL = /^[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}$/;
const CLIENT_NETWORKS = ["eip155:84532", "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1"];
const MAX_TARGETS = 20;
// What the CI step of each kind grades. A report with any other check is of another run: a client's, a discovery API's, an agent's
// or an MCP tool's. A file for it would show a green tick that says nothing about what the report is of.
const GRADES: Record<string, RegExp> = { "resource-server": /^R\d/, "resource-402": /^(?:P\d|R16a\b|R24\b)/, "facilitator-supported": /^S\d/, "self-test": /^[FS]\d/,
  client: /^(?:C\d|R20b\b)/, "mcp-tool": /^[XP]\d/, facilitator: /^[SF]\d/ };
// A piece of a path that looks like a key: 20 or more letters and digits, mixed, or a UUID. An EVM address or hash is none.
const KEY = /(?=[A-Za-z]*[0-9])(?=[0-9]*[A-Za-z])[A-Za-z0-9]{20,}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}/i;
const HEX = /0x(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})(?![0-9A-Za-z])/g;
const OTHER_RUN = "the CI step can't repeat this kind of run (a discovery API, an agent, an MCP tool, the demo): run "
  + "the same command in a step of your own";

/** Where GitLab has no file: the command itself, which any CI can run. The twin of no_gitlab in src/x402conf/ci_file.py. */
const noGitlab = (command: string) => `there is no GitLab file for this kind of run. Put the command itself into a job of your own: ${command}`;

/** No file can be written from this report, and why. */
export class NoFile extends Error {}
const obj = (v: unknown): v is Record<string, any> => typeof v === "object" && v !== null && !Array.isArray(v);

/** Whether the CI step of this kind repeats a run that graded these checks. */
export function repeatable(kind: string, checks: unknown[], subject?: unknown, method = "GET"): boolean {
  return Object.hasOwn(GRADES, kind) && (subject === undefined || subject === null) && (method.toUpperCase() === "GET" || METHOD.test(method.toUpperCase()))
    && checks.every((c) => typeof c === "string" && GRADES[kind].test(c));
}

/** The names of the checks in a report's results, or in those of each target. */
function checksOf(rows: unknown): unknown[] {
  const list = Array.isArray(rows) ? rows : obj(rows) && Object.values(rows).every(Array.isArray) ? Object.values(rows).flat() : [];
  return list.flatMap((r) => obj(r) && Array.isArray(r.checks) ? r.checks.filter(obj).map((c) => c.check ?? null) : obj(r) && "check" in r ? [r.check] : []);
}

function runOf(doc: unknown): { kind: string; targets: string[]; method: string; options: Record<string, any>; tool: unknown } {
  if (!obj(doc)) throw new NoFile("the file holds no report of this suite");
  let kind: unknown, at: unknown[];
  if (doc.mode === "resource-advertised") {   // first: this command's own document is a report and says its mode as well
    throw new NoFile("a run over a list of advertised addresses needs that list beside it: docs/ADVERTISED.md shows its CI step");
  }
  if (doc.schema === "x402-conformance.report/1") { kind = doc.kind; at = Array.isArray(doc.targets) && doc.targets.length ? doc.targets : [doc.target]; }  // `targets`: XC-465
  else if (Array.isArray(doc.results) && typeof doc.mode === "string" && Object.hasOwn(MODES, doc.mode)) {
    kind = MODES[doc.mode]; at = doc.results.filter(obj).map((r) => r.target);
  } else if (obj(doc.results) && Object.hasOwn(doc.results, "reference")) { kind = "self-test"; at = []; }
  else throw new NoFile("the file holds no report of this suite");
  let subject = doc.subject;
  if (subject === "client" && (kind === "client" || (kind === "self-test" && checksOf(doc.results).length))) { kind = "client"; subject = undefined; } // how a client's run was written until 2.1.0
  if (kind === "resource-402" && (doc.mode === "mcp-paid" || doc.mode === "mcp-unpaid")) kind = "mcp-tool";   // how a paid tool's run was written until 2.1.0
  if (doc.mode === "mcp-wallet") throw new NoFile("a run of mcp --pays needs your wallet, and a CI job of its own: repeat that command there, with a test key that holds nothing");
  if (typeof kind !== "string" || !Object.hasOwn(DATA.templates.github, kind)) throw new NoFile("the report is of a kind this command doesn't know");
  if (!repeatable(kind, checksOf(doc.results), subject)) throw new NoFile(OTHER_RUN);
  const made = obj(doc.provenance) ? doc.provenance.run : doc.evidence;
  const options: Record<string, any> = obj(made) && obj(made.options) ? { ...made.options } : {};
  if (kind === "client") at = [clientFlags(options)];
  const method = doc.method || options.method || "GET";
  if (kind === "mcp-tool" && doc.mode === "mcp-paid") options.paid = true;
  return { kind, targets: at.filter((a): a is string => typeof a === "string"), method: typeof method === "string" ? method : "GET", options, tool: options.tool ?? doc.mcp_tool };
}

/** The two options that change what a client's run grades, each in one of a few fixed forms. */
function clientFlags(o: Record<string, any>): string {
  return (CLIENT_NETWORKS.includes(o.network) ? ` --network ${o.network}` : "") + (o.returns_response === true ? " --returns-response" : "");
}

/** A shop's file with what its run was given, so that the fresh job asks the same thing. A value goes in when it has its form, a word when it is
 *  `true`; an address of the owner's stays a placeholder. The twin of _as_given in src/x402conf/ci_file.py. */
function asGiven(text: string, side: "github" | "gitlab", options: Record<string, any>): string {
  const shop = DATA.shop, taken = new Set<string>();
  let lines = "", flags = "";
  for (const c of shop.carry) {
    const v = Object.hasOwn(options, c.option) ? options[c.option] : undefined;
    let each: string[];
    if (c.form !== undefined) {
      const all: unknown[] = c.many && Array.isArray(v) ? v : [v], form = new RegExp(`^(?:${c.form})$`);
      if (!all.length || all.length > MAX_TARGETS || !all.every((x) => typeof x === "string" && form.test(x))) continue;
      each = all as string[];
    } else if (v === true) each = [c.asks !== undefined ? `<${c.asks}>` : '"true"'];
    else continue;
    taken.add(c.option);
    lines += `          ${c.input}: ${each.join(" ")}\n`;
    flags += each.map((x) => (x === '"true"' ? ` ${c.flag}` : ` ${c.flag} ${x}`)).join("");
  }
  if ((taken.has("cheap") && taken.has("expensive")) || taken.has("one_route")) text = text.replaceAll(shop.hint[side], "");
  text = text.replaceAll(shop.at[side], () => shop.at[side] + (side === "github" ? lines : flags));
  const left = shop.carry.filter((c) => Object.hasOwn(options, c.option) && options[c.option] !== false && !taken.has(c.option)
    && !(c.option === "network" && options.network === "auto")).map((c) => c.flag)
    .concat(shop.by_hand.filter((o) => Object.hasOwn(options, o)).map((o) => `--${o.replaceAll("_", "-")}`));
  if (!left.length) return text;
  const at = side === "github" ? shop.at.github : shop.script, said = shop.left_out[side] + left.join(", ");
  return text.includes(at) ? text.replaceAll(at, () => `${said}\n${at}`) : `${text} ${said.trim()}`;   // the second: behind the command alone
}

/** The file's text and the placeholders left in it. Throws NoFile when the report has no such run. */
export function ciFile(doc: unknown, opts: { gitlab?: boolean } = {}): { text: string; left: string[] } {
  const run = runOf(doc), { targets, method, options, tool } = run;
  let kind = run.kind;
  if ((kind === "resource-402" || kind === "resource-server") && method.toUpperCase() !== "GET") kind += "-method";
  if (kind === "mcp-tool" && options.paid !== true) kind = targets.length > 0 && targets.every((a) => LOCAL.test(a)) ? "mcp-tool-unpaid" : "mcp-tool-remote";
  const from = DATA.templates[opts.gitlab ? "gitlab" : "github"], own = Object.hasOwn(DATA.commands, kind) ? DATA.commands[kind] : undefined;
  if (own === undefined && !Object.hasOwn(from, kind)) throw new NoFile("the GitLab template has no such run; leave out --gitlab, or run the command itself in a job of your own");
  let text = own !== undefined && opts.gitlab ? own : from[kind].replace("<COMMAND_LINE>", () => own ?? "");
  if (own !== undefined) {
    const flags = kind.endsWith("-method") ? ` --method ${method.toUpperCase()}${options.body === true ? " --body <BODY_FILE>" : ""}` : "";
    text = text.replace("<METHOD_FLAGS>", () => flags).replace("<METHOD>", () => method.toUpperCase())   // the second: the Action's own place
      .replace(options.body === true ? "" : "          resource-body: <BODY_FILE>\n", "")
      .replace("<TOOL_FLAGS>", () => (options.no_initialize === true ? " --no-initialize" : "") + (options.arguments === true ? " --arguments '<ARGUMENTS>'" : ""));
    if (typeof tool === "string" && TOOL.test(tool)) text = text.replaceAll("<TOOL_NAME>", () => tool);
  }
  if (kind === "client") text = text.replace("<CLIENT_FLAGS>", () => targets.splice(0)[0]);
  if (kind.startsWith("resource-server")) text = asGiven(text, opts.gitlab ? "gitlab" : "github", options);
  const near = ON_THIS_MACHINE.includes(kind);
  const form = kind === "facilitator" ? LOCAL_BASE : near ? LOCAL : PUBLIC, all = new Set(targets);
  const good = [...all].filter((a) => form.test(a) && !SELF.test(a) && !KEY.test(a.replace(HEX, "")));
  if (Object.hasOwn(NAMES, kind) && good.length && good.length === all.size && good.length <= (own !== undefined ? 1 : MAX_TARGETS)) {   // a command of its own takes one address: of several none is taken for all
    text = text.replaceAll(`<${NAMES[kind]}>`, () => near || own !== undefined ? good[0] : good.join(" "));
  }
  if (own !== undefined && opts.gitlab) throw new NoFile(noGitlab(text));
  const left = Object.keys(DATA.rules).filter((n) => text.includes(`<${n}>`));
  if (left.length) {
    const cut = text.indexOf("\n");
    text = `${text.slice(0, cut)}\n# Before you commit it, put your own value in place of each of these:\n`
      + left.map((n) => `#   ${n}: ${DATA.rules[n]}\n`).join("") + text.slice(cut + 1);
  }
  return { text, left };
}
