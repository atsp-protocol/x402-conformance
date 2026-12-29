// The seller's own count of how its payments end (XC-400, docs/MONITOR.md). It runs inside the seller's server, on the
// two settle hooks of the SDK's x402ResourceServer, and sends nothing to anybody. No check, listing or badge reads it.
//
// The sale comes first. The SDK waits for both hooks, fails a sale for an error named AfterSettleAbortError from the
// first, and takes a returned 'recovered' from the second as a sale. So both only add to a number in memory: they
// resolve to nothing, never throw, and never wait for the seller's output, which a timer calls later.
//
// A row is built from six fields by name. Nothing else is read out of the hook's context, and the payment object is only
// a key in a WeakMap.

export type MonitorOutcome = "settled" | "refused" | "unknown";
export const MONITOR_OUTCOMES: readonly MonitorOutcome[] = ["settled", "refused", "unknown"];
/** The SDK's own three (SettlePhase). */
export const MONITOR_PHASES = ["before-handler", "after-handler", "cancel"] as const;
/** The reasons that are kept, named by the x402 v2 specification, section 9, or by the SDK's packages at the pinned release. */
export const MONITOR_REASONS: readonly string[] = [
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
/** No reason was given. */
const NONE = "none";
const OTHER = "other";

export const MONITOR_HOURS = 48;
export const MONITOR_ROWS_PER_HOUR = 64;
export const MONITOR_INTERVAL_MS = 300_000;
/** The longest flush() waits for the seller's output. */
export const MONITOR_FLUSH_MS = 5_000;

/** One row: six fields and how often. A row whose six fields are all "other" holds what was beyond the limits. */
export interface MonitorCount {
  /** The hour the settlement ended in, UTC: "2026-12-23T01:00Z". */
  hour: string; network: string; scheme: string; phase: string; outcome: MonitorOutcome | "other"; reason: string;
  count: number;
}
export const MONITOR_FIELDS: readonly (keyof MonitorCount)[] = ["hour", "network", "scheme", "phase", "outcome", "reason"];

/** What the monitor reads of the SDK's hook contexts. */
export interface MonitorContext {
  readonly paymentPayload: object;
  readonly requirements: { readonly network: string; readonly scheme: string };
  readonly phase: string;
  readonly result?: { readonly success: boolean; readonly errorReason?: string };
  readonly error?: unknown;
}
export interface MonitorOptions {
  /** Called with the counts that are new since the last call; it may be an empty list. */
  output?: (counts: MonitorCount[]) => unknown;
  /** Milliseconds between two calls. */
  intervalMs?: number;
}
export interface PaymentMonitor {
  /** For server.onAfterSettle. */
  afterSettle: (context: MonitorContext) => Promise<void>;
  /** For server.onSettleFailure. */
  settleFailure: (context: MonitorContext) => Promise<void>;
  /** Every count held in memory, oldest hour first. */
  totals: () => MonitorCount[];
  /** Calls the output now. True when it took the counts, false when it failed or took too long. Never rejects. */
  flush: () => Promise<boolean>;
}

type Fields = Omit<MonitorCount, "count">;

/** Counts inside the limits: the newest 48 hours, 64 rows each, and one row for the rest. */
class Counts {
  private hours = new Map<string, Map<string, MonitorCount>>();
  private beyond = 0;

  add(f: Fields): void {
    let rows = this.hours.get(f.hour);
    if (!rows) {
      if (this.hours.size >= MONITOR_HOURS) {
        const oldest = [...this.hours.keys()].sort()[0];
        if (f.hour < oldest) { this.beyond++; return; }
        for (const row of this.hours.get(oldest)!.values()) this.beyond += row.count;
        this.hours.delete(oldest);
      }
      this.hours.set(f.hour, rows = new Map());
    }
    const key = [f.network, f.scheme, f.phase, f.outcome, f.reason].join(" ");
    const row = rows.get(key);
    if (row) row.count++;
    else if (rows.size < MONITOR_ROWS_PER_HOUR) rows.set(key, { ...f, count: 1 });
    else this.beyond++;
  }

  list(): MonitorCount[] {
    const out = [...this.hours.keys()].sort().flatMap((h) => [...this.hours.get(h)!.values()].map((row) => ({ ...row })));
    if (this.beyond) out.push({ hour: OTHER, network: OTHER, scheme: OTHER, phase: OTHER, outcome: OTHER, reason: OTHER, count: this.beyond });
    return out;
  }
}

/** The network and the scheme come from the seller's own route. A text that is neither shape is not kept. */
const NETWORK = /^(?:[-a-z0-9]{3,8}:[-_a-zA-Z0-9]{1,32}|[a-z][-a-z0-9]{0,31})$/;
const SCHEME = /^[a-z][-a-z0-9]{0,31}$/;
const shaped = (v: unknown, shape: RegExp): string => typeof v === "string" && shape.test(v) ? v : OTHER;
const reasonOf = (v: unknown): string => v === undefined || v === null || v === "" ? NONE
  : typeof v === "string" && MONITOR_REASONS.includes(v) ? v : OTHER;

/** The answer decides, never the hook that brought it. */
function outcomeOf(c: MonitorContext): { outcome: MonitorOutcome; reason: string } {
  const said = c.result;
  if (said && typeof said === "object") {
    if (said.success === true) return { outcome: "settled", reason: NONE };
    const reason = reasonOf(said.errorReason);
    return { outcome: said.success === false && reason !== "settlement_pending" ? "refused" : "unknown", reason };
  }
  // A facilitator's own answer behind an HTTP error comes as a SettleError. Without a reason the SDK's error doesn't
  // say whether the answer was a no, so it is not counted as one. Every other error is no readable answer.
  const e = c.error as { name?: unknown; errorReason?: unknown } | null | undefined;
  if (e && typeof e === "object" && e.name === "SettleError") {
    const reason = reasonOf(e.errorReason);
    return { outcome: reason === NONE || reason === "settlement_pending" ? "unknown" : "refused", reason };
  }
  return { outcome: "unknown", reason: NONE };
}

/** Counts the seller's own settlements, in memory. Register it before other settle hooks:
 * `const m = paymentMonitor(); server.onAfterSettle(m.afterSettle).onSettleFailure(m.settleFailure);` */
export function paymentMonitor(options: MonitorOptions = {}): PaymentMonitor {
  const { output, intervalMs = MONITOR_INTERVAL_MS } = options;
  if (output !== undefined && typeof output !== "function") throw new TypeError("paymentMonitor: output is not a function");
  if (!Number.isInteger(intervalMs) || intervalMs < 1 || intervalMs > 2_147_483_647)
    throw new TypeError("paymentMonitor: intervalMs is not a whole number of milliseconds a timer can take");

  const all = new Counts();
  let fresh = new Counts();
  const counted = new WeakMap<object, Set<string>>();
  let timer: ReturnType<typeof setInterval> | undefined;
  let open: Promise<boolean> | undefined;
  let flushing: Promise<boolean> | undefined;

  /** One call of the output at a time. While one is open the counts stay where they are, for the next. */
  function call(): Promise<boolean> {
    if (open) return open;
    const rows = fresh.list();
    fresh = new Counts();
    const mine = (async () => { try { await output!(rows); return true; } catch { return false; } })();
    open = mine;
    void mine.then(() => { open = undefined; });
    return mine;
  }
  /** Some hosts refuse a timer outside a request: then the first settlement starts it. */
  function start(): void {
    if (!output || timer !== undefined) return;
    try {
      timer = setInterval(() => { void call(); }, intervalMs);
      (timer as { unref?: () => void }).unref?.();
    } catch { /* no timer here: the seller calls flush */ }
  }
  function count(c: MonitorContext): void {
    try {
      const phase = (MONITOR_PHASES as readonly unknown[]).includes(c.phase) ? c.phase : OTHER;
      const payment: unknown = c.paymentPayload;
      if (payment !== null && typeof payment === "object") {
        const phases = counted.get(payment) ?? new Set<string>();
        if (phases.has(phase)) return;
        counted.set(payment, phases.add(phase));
      }
      const row: Fields = { hour: `${new Date().toISOString().slice(0, 13)}:00Z`, network: shaped(c.requirements?.network, NETWORK),
        scheme: shaped(c.requirements?.scheme, SCHEME), phase, ...outcomeOf(c) };
      all.add(row);
      if (output) { fresh.add(row); start(); }
    } catch { /* a count is never worth a sale */ }
  }
  const within = (p: Promise<boolean>, ms: number): Promise<boolean> => new Promise((ok) => {
    const late = setTimeout(() => ok(false), Math.max(0, ms));
    void p.then((took) => { clearTimeout(late); ok(took); });
  });

  start();
  return {
    afterSettle: async (context) => { count(context); },
    settleFailure: async (context) => { count(context); },
    totals: () => all.list(),
    flush: () => {
      if (!output) return Promise.resolve(true);
      return flushing ??= (async () => {
        const end = Date.now() + MONITOR_FLUSH_MS;
        const before = open;
        if (before) {
          await within(before, MONITOR_FLUSH_MS);
          if (open === before) return false;
        }
        return within(call(), end - Date.now());
      })().finally(() => { flushing = undefined; });
    },
  };
}
