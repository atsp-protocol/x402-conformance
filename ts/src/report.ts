// The one report format every entry point emits: the CLI, the Action, the test-framework matchers, the MCP server,
// the agent tools and the Docker image. Same check IDs, same fields, so a result from any of them is comparable with
// any other and can become a corpus case unchanged.
import { reportWords, saidOf, type Verdict } from "./verdict.js";
import { readFileSync } from "node:fs";
import { CATALOG, retiredFor, shown } from "./catalog.js";
import { buyerFacts, type BuyerFacts } from "./buyer-facts.js";
import { FIXES, fixUrl } from "./fix-page.js";
import { evidenceOf, type Evidence, type RunFacts } from "./evidence.js";
import { provenance, type Provenance } from "./provenance.js";
import { besideLine, knownFaultsOf, type KnownFault, type KnownFaults } from "./known-faults.js";

export const VERSION: string = JSON.parse(readFileSync(new URL("../../package.json", import.meta.url), "utf8")).version;
export const REPO = "https://github.com/atsp-protocol/x402-conformance";
export const LINKS = {
  repo: REPO,
  fixes: FIXES,
  corpus: `${REPO}/tree/main/corpus`,
  contribute: `${REPO}/issues/new?template=corpus-case.yml`,
  using: `${REPO}/blob/main/docs/USING.md`,
  ci_file: `${REPO}/blob/main/docs/USING.md#from-a-run-to-your-own-ci`,
  badge: `[![Tested with x402-conformance](https://img.shields.io/badge/tested%20with-x402--conformance-2ea44f)](${REPO})`,
} as const;
/** XC-375: the last line of every report a person reads; the same words as CI_LINE in the Python CLI. */
export const CI_LINE = "Repeat this run in your own CI: x402conf ci-file --from REPORT.json writes the file";
export const CI_NONE = "Repeat this run in your own CI with the same command: x402conf ci-file has no file for this kind of run";
export const REPORT_SCHEMA = "x402-conformance.report/1";

/**
 * Which entry point produced a run. It goes into the User-Agent and the report, and nowhere else: no machine id, no
 * user id, nothing is sent anywhere by default. It lets public signals (shared corpus cases, committed reports) be
 * counted per ecosystem.
 */
export type Via = "cli-ts" | "cli-py" | "action" | "testing" | "vitest" | "jest" | "node-test" | "mcp" | "ai-sdk"
  | "langchain" | "pytest" | "docker" | "gitlab" | "library" | "http";
// "http": a run sold over x402's HTTP transport by the hosted surface (GET /full-run, XC-303).
export const VIAS: readonly Via[] = ["cli-ts", "cli-py", "action", "testing", "vitest", "jest", "node-test", "mcp",
  "ai-sdk", "langchain", "pytest", "docker", "gitlab", "library", "http"];

export function userAgent(via: Via = "library"): string {
  return `x402-conformance/${VERSION} (+${REPO}; via=${via})`;
}

/** "info": a deprecated check, shown and counted nowhere (XC-451). */
export type Severity = "error" | "warning" | "info";
export type Status = "pass" | "fail" | "unsupported" | "not_applicable" | "not_run";
export interface CheckResult {
  check: string; pass: boolean; status: Status; severity: Severity; detail: unknown;
  /** Evidence v2 labels from spec.CATALOG: normative, security-profile or resilience, and the spec basis. */
  profile?: string; basis?: string;
  /** The check's id, and in a failed one the first step of its fix (XC-447). */
  id?: string; fix?: string;
  /** What the list of known faults says of this very line, for the release that ran (XC-479): there when an entry speaks of it. */
  known_fault?: KnownFault[];
}
export type Kind = "resource-402" | "resource-server" | "facilitator-supported" | "self-test" | "client" | "mcp-tool";
/** A warning of a run: the check's id and the suite's own sentence, in one line (XC-483). */
export interface Warning { check: string; warning: string }

export interface Report {
  schema: typeof REPORT_SCHEMA;
  tool: string;
  version: string;
  via: Via;
  kind: Kind;
  run_at: string;
  target: string;
  /** Who made the tool that wrote this report (XC-95). */
  provenance: Provenance;
  /** What produced it: release, commit, catalogue, checks, runtime, options and log (XC-387). */
  evidence?: Evidence;
  /** Every warning of the run, restated from the results so that it is read first (XC-483): the first member when one stands, and
   *  absent when none does. A warning fails no run: the verdict and the exit code are what they are without it. */
  warnings?: Warning[];
  /** What a buyer's program acts on, restated from the results (XC-407): in a report about a paid route. */
  buyer_facts?: BuyerFacts;
  results: CheckResult[];
  summary: { checks: number; failed: number; failed_ids: string[]; unsupported: boolean; not_applicable?: string[];
    /** Deprecated checks that ran: shown in `results`, and in none of these counts (XC-451). */
    deprecated?: string[];
    /** Checks that passed; an unsupported check is never counted here (XC-140). */
    passed?: number;
    /** The checks graded "unsupported", counted apart from passes and failures (XC-140). */
    unsupported_ids?: string[] };
  /** What a program needs first, in the suite's own words (XC-447). */
  verdict: Verdict; complete: boolean; not_tested: string[]; exit_code_note: string;
  /** The public list of this suite's own known faults: which one was used, and what it says of this release (XC-479). */
  known_faults: KnownFaults;
  error?: string;
  links: typeof LINKS;
}

/** The ID at the start of a check name, e.g. "P4" or "R11a". */
export const checkId = (check: string): string => check.split(" ")[0];
export { fixUrl };

export function normalise(result: { check: string; pass: boolean; status?: Status; severity?: Severity; detail?: unknown }):
    CheckResult {
  const r = shown(result);
  const e = CATALOG[checkId(r.check).replace(/:$/, "")];
  return { check: r.check, pass: r.pass, status: r.status ?? (r.pass ? "pass" : "fail"),
    severity: r.severity ?? "error", detail: r.detail ?? null, ...(e ? { profile: e.profile, basis: e.basis } : {}),
    ...saidOf(r.check, r.status ?? (r.pass ? "pass" : "fail")) };
}

/** XC-483: every warning that a run's results carry, in the results' order, each in one line. Three shapes count: a check of
 *  warning severity that FAILED (its own sentence: its error, else its first problem, else its title); a line `warning` in a
 *  result's detail; and each entry of `warnings` there, a sentence or an object that holds one. A note is no warning. A check of
 *  warning severity that was not graded (unsupported, not applicable) is none by its severity; a `warning` that such a result
 *  carries in its detail is one. The result of a deprecated check decides nothing. The same rule as warnings_of() in
 *  src/x402conf/cli.py: the Action's summary reads Node's results with that one. */
export function warningsOf(results: ReadonlyArray<{ check: string; pass: boolean; status?: string; severity?: string; detail?: unknown }>): Warning[] {
  return warned(results).map(({ check, warning }) => ({ check, warning }));
}

/** Every warning of a run with one thing more: whether it IS a failed check of warning severity (and not a line in a detail). */
export function warned(results: ReadonlyArray<{ check: string; pass: boolean; status?: string; severity?: string; detail?: unknown }>):
    Array<Warning & { itself: boolean }> {
  const out: Array<Warning & { itself: boolean }> = [];
  const add = (check: string, said: unknown, itself = false): void => {
    const warning = typeof said === "string" ? said.replace(/\s+/g, " ").trim() : "";
    if (warning && !out.some((w) => w.check === check && w.warning === warning)) out.push({ check, warning, itself });
  };
  for (const r of results) {
    const id = checkId(r.check).replace(/:$/, "");
    if (retiredFor(id) !== null) continue;
    const d = (r.detail !== null && typeof r.detail === "object" && !Array.isArray(r.detail) ? r.detail : {}) as Record<string, unknown>;
    if (r.severity === "warning" && (r.status ?? (r.pass ? "pass" : "fail")) === "fail") {
      const first = Array.isArray(d.problems) ? d.problems[0] : undefined;
      add(id, typeof d.error === "string" && d.error ? d.error : typeof first === "string" && first ? first
        : `${r.check.slice(r.check.indexOf(" ") + 1)}: this did not hold`, true);
    }
    add(id, d.warning);
    for (const w of Array.isArray(d.warnings) ? d.warnings : []) add(id, typeof w === "string" ? w : (w as { warning?: unknown } | null)?.warning);
  }
  return out;
}

export function makeReport(kind: Kind, target: string, results: Array<Parameters<typeof normalise>[0]>,
    via: Via = "library", error?: string, facts?: RunFacts): Report {
  const rs = results.map(normalise).map((r) => {
    const said = besideLine(r.check, r.status, VERSION);   // XC-479: beside a line that this release is known to have wrong
    return said.length ? { ...r, known_fault: said } : r;
  });
  const warnings = warningsOf(rs);
  const failed = rs.filter((r) => !r.pass && !["unsupported", "not_applicable", "not_run"].includes(r.status));
  const retired = rs.map((r) => checkId(r.check)).filter((id) => retiredFor(id) !== null);
  const na = rs.filter((r) => r.status === "not_applicable").map((r) => checkId(r.check)).filter((id) => !retired.includes(id));
  const unsupportedIds = rs.filter((r) => r.status === "unsupported").map((r) => checkId(r.check));
  const run_at = new Date().toISOString();
  return {
    ...(warnings.length ? { warnings } : {}),   // XC-483: read first, so it stands first
    schema: REPORT_SCHEMA, tool: "x402-conformance-svm", version: VERSION, via, kind, run_at,
    target, provenance: provenance(VERSION), evidence: evidenceOf(rs, target, via, VERSION, run_at, facts),
    ...(["resource-402", "resource-server", "mcp-tool"].includes(kind) ? { buyer_facts: buyerFacts(rs, facts?.required) } : {}), results: rs,
    summary: { checks: rs.length - retired.length, failed: failed.length, failed_ids: failed.map((r) => checkId(r.check)),
      unsupported: unsupportedIds.length > 0, ...(na.length ? { not_applicable: na } : {}), ...(retired.length ? { deprecated: retired } : {}),
      passed: rs.filter((r) => r.pass && r.status === "pass").length, unsupported_ids: unsupportedIds },
    ...reportWords(kind, rs.filter((r) => retiredFor(checkId(r.check)) === null), error, facts?.untold), known_faults: knownFaultsOf(VERSION), ...(error ? { error } : {}), links: LINKS,
  };
}

/** True when nothing failed at error severity and the run completed. Warnings never fail. */
export const passed = (r: Report): boolean =>
  !r.error && !r.summary.unsupported
    && r.results.every((x) => x.pass || x.severity === "warning" || x.status === "not_applicable");

/** A short human summary ending with where to go next. Used by every integration's failure message. */
export function explain(r: Report): string {
  const lines = [`x402-conformance ${r.version} (${r.kind}, via ${r.via}) on ${r.target}: ` +
    (r.error ? `could not complete: ${r.error}` : `${r.summary.checks} checks, ${r.summary.failed} failed`
      + (r.summary.unsupported_ids?.length ? `, ${r.summary.unsupported_ids.length} unsupported` : "")
      + (r.summary.not_applicable?.length ? `, ${r.summary.not_applicable.length} not applicable` : ""))];
  for (const x of r.results.filter((x) => x.status === "not_applicable")) {
    lines.push(`  N/A ${x.check}`);
    lines.push(`    why: ${JSON.stringify((x.detail as any)?.reason ?? x.detail).slice(0, 300)}`);
  }
  for (const x of r.results.filter((x) => !x.pass && x.status !== "not_applicable")) {
    lines.push(`  ${x.status === "unsupported" ? "UNSUPPORTED" : x.severity.toUpperCase()} ${x.check}`);
    lines.push(`    detail: ${JSON.stringify(x.detail).slice(0, 300)}`);
    lines.push(`    how to fix: ${fixUrl(checkId(x.check))}`);
  }
  if (r.summary.failed) {
    lines.push(`Think this failure is real and new? Share an anonymised case (opt-in): ${LINKS.contribute}`);
    lines.push(`False positive? ${LINKS.repo}/issues/new?template=false-positive.yml`);
  }
  return lines.join("\n");
}
