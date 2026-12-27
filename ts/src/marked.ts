// What a command of the user's prints is passed on to stderr, line by line, with a mark before each: stdout is the report's, and a line of a
// shop is never read as one of ours.
import type { Readable } from "node:stream";

export const MARK = "[your server] ";
/** A log breaks a line at a bare carriage return too, so what follows one has the mark as well. */
const marked = (line: string): string => `${MARK}${line.replace(/\r$/, "").replace(/\r/g, `\n${MARK}`)}\n`;
const LONGEST = 65_536;   // a line without an end is passed on in pieces

export function passOn(from: Readable | null, write: (text: string) => void = (text) => { process.stderr.write(text); }): void {
  if (!from) return;
  let rest = "";
  from.setEncoding("utf8");
  from.on("data", (text: string) => {
    const lines = (rest + text).split("\n");
    rest = lines.pop() ?? "";
    while (rest.length > LONGEST) { lines.push(rest.slice(0, LONGEST)); rest = rest.slice(LONGEST); }
    if (lines.length) write(lines.map(marked).join(""));
  });
  from.on("close", () => { if (rest) write(marked(rest)); rest = ""; });
  from.on("error", () => { /* the shop is gone */ });
}
