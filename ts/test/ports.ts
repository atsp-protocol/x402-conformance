// Loopback ports for tests that hand a port number to a subprocess: the CLI's double (--port) or a server the CLI
// starts (PORT=... --start). The test files run in parallel processes. A number the OS just handed out is free only
// until something else binds it, and the kernel reuses a released port at once, so a port taken between the choice and
// the subprocess's bind is a race the suite has hit twice: once as the CLI's port-taken exit (#67), and once as another
// test's server answering on the port, so the probe graded the wrong server (404 on R0, 14 Dec 2026).
// So these ports no longer come from the OS. Each test process claims a window of its own, below every kernel's
// ephemeral range, and hands out ports from it in turn:
//   - no socket the OS numbers itself (another test's listen(0), an outgoing connection) can get one of them;
//   - two test processes never hold the same window (an exclusive lock file per window);
//   - a port is handed out again only after the whole window has been used once.
// withPorts() still runs a CLI test again on fresh ports when the CLI says a port was taken.
import { closeSync, mkdirSync, openSync, readFileSync, rmSync, writeSync } from "node:fs";
import net from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";

/** Windows of PORT_WINDOW ports from PORT_BASE up: 20000 to 29999. Linux numbers its own sockets from 32768, macOS
 * and Windows from 49152, and none of these is a port fetch refuses (such as 5060, 6000 or 10080). */
export const PORT_BASE = 20000, PORT_WINDOW = 40, PORT_WINDOWS = 250;
export const PORT_LOCKS = join(tmpdir(), "x402c-test-ports");

function alive(pid: number): boolean {
  try { process.kill(pid, 0); return true; } catch (e) { return (e as NodeJS.ErrnoException).code === "EPERM"; }
}

let claimed: number | undefined;

/** The index of this process's window: the first whose lock file it could create. A lock left by a process that no
 * longer exists is taken over; one whose owner cannot be read yet counts as held. The lock is removed on exit. */
export function claimWindow(): number {
  if (claimed !== undefined) return claimed;
  mkdirSync(PORT_LOCKS, { recursive: true });
  for (let i = 0; i < PORT_WINDOWS; i++) {
    const w = (process.pid + i) % PORT_WINDOWS, lock = join(PORT_LOCKS, `${w}.lock`);
    for (let attempt = 0; attempt < 2; attempt++) {
      try {
        const fd = openSync(lock, "wx");
        writeSync(fd, String(process.pid));
        closeSync(fd);
        process.once("exit", () => { try { rmSync(lock); } catch { /* already gone */ } });
        return (claimed = w);
      } catch (e) {
        if ((e as NodeJS.ErrnoException).code !== "EEXIST") throw e;
        let owner = 0;
        try { owner = Number(readFileSync(lock, "utf8")); } catch { /* being written or removed: held */ }
        if (!(Number.isInteger(owner) && owner > 0 && !alive(owner))) break;
        try { rmSync(lock); } catch { /* another process took it over first */ }
      }
    }
  }
  throw new Error(`no free port window for this test process in ${PORT_LOCKS}`);
}

function bindable(port: number): Promise<boolean> {
  return new Promise((ok) => {
    const s = net.createServer();
    s.once("error", () => ok(false));
    s.listen(port, "127.0.0.1", () => s.close(() => ok(true)));
  });
}

let cursor = 0;

/** n distinct ports from this process's window that nothing is bound to now. They are taken in turn, so a port is
 * offered again only after the rest of the window has been; one that something still holds is passed over. */
export async function freePorts(n: number): Promise<number[]> {
  const first = PORT_BASE + claimWindow() * PORT_WINDOW, ports: number[] = [];
  for (let tried = 0; ports.length < n && tried < PORT_WINDOW; tried++) {
    const p = first + (cursor++ % PORT_WINDOW);
    if (await bindable(p)) ports.push(p);
  }
  if (ports.length < n) throw new Error(`fewer than ${n} free ports in this process's window, ${first} to ${first + PORT_WINDOW - 1}`);
  return ports;
}

export const freePort = async (): Promise<number> => (await freePorts(1))[0];

export type CliResult = { code: number; out: string; err: string };

/** What the CLI prints when a port it was given is taken: "already in use" for its double's --port, and for a --start
 * server that died on EADDRINUSE (its stderr, "address already in use", reaches the CLI's); "already answering" for a
 * resource port something else holds before --start runs. All three exit 2. */
export const PORT_TAKEN = /already in use|already answering/;

/** Runs `fn` with n fresh ports. When the result is the CLI's port-taken exit (code 2 with PORT_TAKEN in its output),
 * takes n new ports and runs `fn` again, up to `attempts` times; any other result, pass or fail, is returned at once.
 * After the last attempt the result's stderr says how many times the ports were taken, so a failure reads as ports. */
export async function withPorts<T extends CliResult>(n: number, fn: (ports: number[]) => Promise<T>, attempts = 3): Promise<T> {
  let r!: T;
  for (let i = 0; i < attempts; i++) {
    r = await fn(await freePorts(n));
    if (!(r.code === 2 && PORT_TAKEN.test(r.err + r.out))) return r;
  }
  return { ...r, err: `${r.err}\n(withPorts: a port was taken on all ${attempts} attempts)` };
}
