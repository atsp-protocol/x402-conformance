// Two small helpers for the suite's own loopback proxies and argument handling (CodeQL first run on main, 17 Dec 2026).

/** `s` without any run of `ch` at its end, in one linear pass (a regex like /=+$/ backtracks on a long run that is not
 * at the end: js/polynomial-redos). `ch` is a single character. */
export function trimTrailing(s: string, ch: string): string {
  let end = s.length;
  while (end > 0 && s[end - 1] === ch) end--;
  return end === s.length ? s : s.slice(0, end);
}

/** The text a loopback proxy sends to the client under test when its upstream fetch fails. Fixed: the cause (which can
 * name the internal upstream URL) goes to the suite's own stderr, for whoever runs the suite, and not to the client. */
export const UPSTREAM_ERROR = "502 upstream error";

interface ProxyResponse { headersSent: boolean; writeHead(status: number, headers?: Record<string, string>): unknown; end(chunk?: string): unknown }

/** Answers the client under test with a fixed 502 and logs `e` to stderr (js/stack-trace-exposure). */
export function upstreamFailed(rs: ProxyResponse, e: unknown, where: string): void {
  process.stderr.write(`x402conf: ${where}: upstream fetch failed: ${String(e)}\n`);
  if (!rs.headersSent) rs.writeHead(502, { "content-type": "text/plain" });
  rs.end(UPSTREAM_ERROR);
}
