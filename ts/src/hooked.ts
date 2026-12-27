// XC-469: `probe --start "<command>" --facilitator-is URL`, for a Node shop whose payment service stands in its code. The command is started with one small file
// of ours in the shop's own process (facilitator-hook.ts, which says what it does and what it does not), for this run alone. Nothing in the project is written.
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const HOOK = new URL("./facilitator-hook.js", import.meta.url);
/** The file that is loaded, byte for byte: what --show-hook prints. */
export const hookText = (): string => readFileSync(fileURLToPath(HOOK), "utf8");

/** Why the options can't be used as they are given; null when they can. */
export function wrongHook(o: Record<string, string>): string | null {
  const is = o["facilitator-is"], out = o["let-out"];
  if (is === undefined) return out === undefined ? null : "--let-out goes with --facilitator-is";
  if (!o.start) return "--facilitator-is needs --start: it goes into the shop's process as that starts";
  let url: URL;
  try { url = new URL(is); } catch { return "--facilitator-is takes the address of your payment service as it stands in your code: https://their.facilitator/base"; }
  if (!/^https?:$/.test(url.protocol) || url.username || url.search || url.hash) return "--facilitator-is takes an http or https address, with no user, query or fragment";
  for (const one of out?.split(",") ?? []) {
    const m = /^([^\s:/]+|\[[0-9a-f:]+\]):(\d{1,5})$/i.exec(one);
    if (!m || Number(m[2]) > 65535) return "--let-out takes host:port, as your shop dials it; several with a comma between them";
    if (m[1].toLowerCase() === url.hostname) return "--let-out can't let your payment service through: its calls go to the stand-in";
  }
  return null;
}

/** What the shop's command gets in its environment beside X402_FACILITATOR_URL. */
export function hooked(o: Record<string, string>, standIn: string, env: NodeJS.ProcessEnv = process.env): NodeJS.ProcessEnv {
  if (o["facilitator-is"] === undefined) return {};
  const out = (o["let-out"] ?? "").toLowerCase().split(",").filter(Boolean).map((x) => x.replace(/^\[(.*)\]/, "$1"));
  return { X402C_HOOK: JSON.stringify({ is: o["facilitator-is"], to: standIn, out }), NODE_OPTIONS: [env.NODE_OPTIONS, `--import=${HOOK.href}`].filter(Boolean).join(" ") };
}

/** What the file says on stderr once it is in place, and what is said when a shop that answers never said it: nothing is held back there. */
export const IN_PLACE = "x402conf-svm (--facilitator-is): in place";
export const NOT_LOADED = "--facilitator-is did nothing: the file that it loads works for Node shops alone, and it never came into yours. Your shop runs without it, and its calls go "
  + "where its code sends them. So the run ended here, and no payment was sent. Let the shop read its payment service's address from X402_FACILITATOR_URL, or name its own variable with --facilitator-env";

/** Said when the shop was started by --start and never asked the stand-in: the likely reason, and the way that needs no change in its code. */
export const NEVER_ASKED = "the shop never asked the payment service that this run put in its place (X402_FACILITATOR_URL). If it reads the address from a variable of its own, name "
  + "that with --facilitator-env NAME. If its address stands in your code, a Node shop is tested without a change: add --facilitator-is with that address, for example --facilitator-is https://their.facilitator/base";
