// XC-465: the table of the commands that x402conf-svm has. The usage line, the parser and the line that answers an unknown command are
// made from it, so none of them can name fewer than there are.
export const COMMANDS = ["probe", "resource", "live", "mcp", "client", "upto", "batch", "siwx", "a2a", "discovery", "compare", "ci-file", "demo"] as const;
export type Command = (typeof COMMANDS)[number];
/** Those that read their options themselves. */
export const APART: readonly string[] = ["compare", "ci-file", "demo"] satisfies Command[];

/** The commands that take the one address they ask alone, without --url, as `x402conf` does. */
const ONE_ADDRESS: readonly string[] = ["resource", "live"] satisfies Command[];

/** `argv` with an address that stands alone written as --url, or what is wrong with it. `flags` are the options that take a value. */
export function addressAlone(argv: string[], flags: ReadonlySet<string>): string[] | string {
  if (!ONE_ADDRESS.includes(argv[0])) return argv;
  const out = [argv[0]];
  let alone = 0;
  for (let i = 1; i < argv.length; i++) {
    const k = argv[i];
    if (flags.has(k) && argv[i + 1] !== undefined && !argv[i + 1].startsWith("--")) out.push(k, argv[++i]);
    else if (k.startsWith("-")) out.push(k);
    else { out.push("--url", k); alone++; }
  }
  return alone && out.filter((k) => k === "--url").length > 1 ? `${argv[0]} takes one address, alone or as --url <url>` : out;
}
