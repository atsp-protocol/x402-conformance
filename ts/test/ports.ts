// Loopback ports for tests that hand a port number to a subprocess: the CLI's double (--port) or a server the CLI
// starts (PORT=... --start). The test files run in parallel processes. A number the OS just handed out is free only
// until something else binds it, and the kernel reuses a released port at once, so a port taken between the choice and
// the subprocess's bind is a race the suite has hit twice: once as the CLI's port-taken exit (#67), and once as another
// test's server answering on the port, so the probe graded the wrong server (404 on R0, 14 Dec 2026).
// So these ports no longer come from the OS. Each test process claims a window of its own, below every kernel's
// ephemeral range, and hands out ports from it in turn:
//   - no socket the OS numbers itself (another test's listen(0), an outgoing connection) can get one of them;
//   - two test processes never hold the same window: a process claims a window by binding its first port and keeps
//     that socket for as long as it lives, so the kernel is the lock and nothing is left behind when a process is
//     killed;
//   - a port is handed out again only after the whole window has been used once.
// withPorts() still runs a CLI test again on fresh ports when the CLI says a port was taken.
import net from "node:net";

process.env.STARTED_BY ??= String(process.pid);   // start-example.ts ends when this test is gone

/** Windows of PORT_WINDOW ports from PORT_BASE up: 20000 to 29999. Linux numbers its own sockets from 32768, macOS
 * and Windows from 49152, and none of these is a port fetch refuses (such as 5060, 6000 or 10080). A window's first
 * port is its claim and is never handed out; the other PORT_WINDOW - 1 are. */
export const PORT_BASE = 20000, PORT_WINDOW = 40, PORT_WINDOWS = 250;

let claim: Promise<number> | undefined;
let held: net.Server | undefined;

function hold(port: number): Promise<net.Server | undefined> {
  return new Promise((ok) => {
    const s = net.createServer();
    s.once("error", () => ok(undefined));
    s.listen({ port, host: "127.0.0.1", exclusive: true }, () => { s.unref(); ok(s); });
  });
}

/** The index of this process's window: the first, from `start`, whose first port it could bind. The socket stays open
 * until the process ends, so no two live processes hold one window, and a window is free again the moment its process
 * is gone, however it went. A window whose first port anything else holds is passed over. */
export function claimWindow(start = process.pid): Promise<number> {
  return (claim ??= (async () => {
    for (let i = 0; i < PORT_WINDOWS; i++) {
      const w = (start + i) % PORT_WINDOWS;
      if ((held = await hold(PORT_BASE + w * PORT_WINDOW))) return w;
    }
    throw new Error(`no free port window for this test process between ${PORT_BASE} and ${PORT_BASE + PORT_WINDOWS * PORT_WINDOW - 1}`);
  })());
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
  const first = PORT_BASE + (await claimWindow()) * PORT_WINDOW + 1, usable = PORT_WINDOW - 1, ports: number[] = [];
  for (let tried = 0; ports.length < n && tried < usable; tried++) {
    const p = first + (cursor++ % usable);
    if (await bindable(p)) ports.push(p);
  }
  if (ports.length < n) throw new Error(`fewer than ${n} free ports in this process's window, ${first} to ${first + usable - 1}`);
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
