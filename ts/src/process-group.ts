// A command of the user's, started in a process group of its own, so that everything it starts can be ended with it and nothing
// else is (XC-416). The group is known by the process id the start gave back: no process is looked for by its name. When this
// program itself is told to stop (SIGINT, SIGTERM, SIGHUP), what is open is undone first: a group of its own would outlive it.
import { spawn, type ChildProcess, type StdioOptions } from "node:child_process";

const SIGNALS = ["SIGINT", "SIGTERM", "SIGHUP"] as const;
const open = new Set<() => void>();

function stopped(signal: NodeJS.Signals): void {
  for (const undo of [...open].reverse()) { try { undo(); } catch { /* the next one all the same */ } }
  open.clear();
  for (const s of SIGNALS) process.removeListener(s, stopped);
  process.kill(process.pid, signal);
}

/** `undo` runs if this program is told to stop before the function handed back is called. */
export function untilDone(undo: () => void): () => void {
  if (open.size === 0) for (const s of SIGNALS) process.on(s, stopped);
  open.add(undo);
  return () => {
    if (open.delete(undo) && open.size === 0) for (const s of SIGNALS) process.removeListener(s, stopped);
  };
}

/** Whether a process group can be made and ended here. */
export const HAS_GROUPS = process.platform !== "win32";

export interface Group {
  child: ChildProcess;
  /** Ends every process of the group at once. */
  end(): void;
  /** Asks every process of the group to stop, as Ctrl-C does. Each may do with it what it likes. */
  interrupt(): void;
}

/** Start `command` through the shell, as the leader of a new group. When the leader has ended, what it left behind in the group is
 * ended too: a helper in the background would hold the command's output open, and the call would seem to go on. */
export function startGroup(command: string, env: NodeJS.ProcessEnv, stdio: StdioOptions): Group {
  const child = spawn(command, { shell: true, detached: true, stdio, env });
  // Once the leader has ended and the rest was ended with it, the number is not ours any more: the system may give it to another
  // program, so nothing is sent to it again.
  let over = false;
  const tell = (signal: NodeJS.Signals) => {
    if (over || !child.pid) return;
    try { process.kill(-child.pid, signal); } catch { /* the group is gone */ }
  };
  const kill = () => tell("SIGKILL");
  child.once("exit", () => { kill(); over = true; });
  const done = untilDone(kill);
  return { child, end: () => { kill(); done(); }, interrupt: () => tell("SIGINT") };
}
