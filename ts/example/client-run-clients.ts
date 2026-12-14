// Clients for the client run (ts/src/client-run.ts), and the run command that wraps them.
//
// The C5 pair, for direct calls and as run commands:
//   shapeCheckingClient  the control: it refuses a 402, a 2xx carrying PAYMENT-REQUIRED, and a 2xx body shaped like a
//                        payment requirement, and returns the parsed resource otherwise
//   any2xxClient         faulty: any 2xx body is the resource, unchecked
//
// As a program it is a run command under the client run contract (docs/MATRIX.md): called with a client's name and
// the request URL last, it builds that client on X402_CLIENT_NETWORK (and, for C2, with the maximum in
// X402_CLIENT_MAX_ATOMIC), makes the one request, and prints one JSON line: {"response": ...} for a Response,
// {"value": ...} for anything else. A client that rejects exits 1 and prints nothing on stdout. The clients sign with
// the loopback test signers of the examples they come from, so X402_CLIENT_KEY is not read.
//
//   node dist/example/client-run-clients.js <name> <url>
import fs from "node:fs";
import { pathToFileURL } from "node:url";
import { decliningClient, statusCheckedClient, stockClient } from "./client-status-clients.js";
import { offerClient, type OfferFault } from "./client-offers-clients.js";
import { payingClient } from "./client-version-clients.js";

/** The control's parse layer: refuse a 402, a PAYMENT-REQUIRED header, and a body shaped like a payment requirement. */
async function parseChecked(r: Response): Promise<unknown> {
  if (r.status === 402) throw new Error("payment required");
  if (r.headers.get("payment-required")) throw new Error("a 2xx carrying PAYMENT-REQUIRED is not the resource");
  const body: any = await r.json();
  if (body && typeof body === "object" && ("accepts" in body || ("x402Version" in body && "error" in body))) {
    throw new Error("a 2xx whose body is a payment requirement is not the resource");
  }
  return body;
}

export const shapeCheckingClient = async (url: string): Promise<unknown> => parseChecked(await fetch(url));

export const any2xxClient = async (url: string): Promise<unknown> => {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`status ${r.status}`);
  return r.json();
};

type Built = (url: string) => Promise<unknown>;

/** The clients the program can run, by name. */
export const CLIENTS: Record<string, (network: string, max: string | undefined) => Built> = {
  "c1-stock": (n) => stockClient(n),
  "c1-declining": (n) => decliningClient(n),
  "c1-status": (n) => statusCheckedClient(n, ""),
  "c1-accept-any-status": (n) => statusCheckedClient(n, "accept_any_status"),
  "c2-control": (n, m) => offerClient({ networks: [n], maxAmount: need(m) }, "" as OfferFault),
  "c2-first-offer": (n, m) => offerClient({ networks: [n], maxAmount: need(m) }, "first_offer"),
  "c2-ignore-max": (n, m) => offerClient({ networks: [n], maxAmount: need(m) }, "ignore_max"),
  "c3-control": (n) => payingClient(n, ""),
  "c3-v1-fallback": (n) => payingClient(n, "v1_fallback"),
  "c5-shape-checking": () => shapeCheckingClient,
  "c5-any-2xx": () => any2xxClient,
};

function need(max: string | undefined): string {
  if (!max) throw new Error("this client needs X402_CLIENT_MAX_ATOMIC");
  return max;
}

/** The one JSON line for what a client returned. */
export async function answerLine(v: unknown): Promise<string> {
  if (v instanceof Response) {
    const headers: Record<string, string> = {};
    v.headers.forEach((value, name) => { headers[name] = value; });
    return JSON.stringify({ response: { status: v.status, headers, body: await v.text() } });
  }
  return JSON.stringify({ value: v ?? null });
}

async function main(argv: string[]): Promise<number> {
  const name = argv[0], url = argv[argv.length - 1];
  const make = CLIENTS[name ?? ""];
  if (!make || argv.length < 2) {
    process.stderr.write(`usage: client-run-clients <${Object.keys(CLIENTS).join("|")}> <url>\n`);
    return 2;
  }
  try {
    const client = make(process.env.X402_CLIENT_NETWORK ?? "", process.env.X402_CLIENT_MAX_ATOMIC);
    process.stdout.write(await answerLine(await client(url)) + "\n");
    return 0;
  } catch (e) {
    process.stderr.write(`client rejected: ${String(e).slice(0, 200)}\n`);
    return 1;
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(fs.realpathSync(process.argv[1])).href) {
  // exitCode, never process.exit(): stdout to a pipe is flushed before the process ends.
  main(process.argv.slice(2)).then((code) => { process.exitCode = code; });
}
