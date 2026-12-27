// THE JUDGE'S RUN of XC-481: the stories in which money gets lost (money-stories.ts, XC-460), played against a project that somebody
// started from a folder. The walker who mended the project never sees them. It prints one JSON line: {"stories": n, "wrong": {story: [rules]}}.
//   node ts/dist/test/walk-stories.js '{"dir": "<folder>", "start": "<command>", "path": "/paid"}'
// The command is started in a copy of the folder, with PORT and X402_FACILITATOR_URL (or the name in "facilitator_env") set, or, for a Node
// shop whose payment service stands in its code, with the hook of --facilitator-is for the address in "facilitator_is"; and once more
// in the same copy where a story starts the shop anew: what the shop wrote down is there again, what it only remembered is not.
import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { hooked } from "../src/hooked.js";
import { httpShop, play, rows, RULES, world, type Seller } from "./money-stories.js";
import { freePort } from "./ports.js";
import "./test-pay-to.js";

interface Project { dir: string; start: string; path: string; facilitator_env?: string; facilitator_is?: string; init?: { method?: string; headers?: Record<string, string>; body?: string } }

const seller = (p: Project): Seller => ({ name: p.start, start: async (service, node, store) => {
  const dir = path.join(path.dirname(store), "shop"), port = await freePort(), url = `http://127.0.0.1:${port}${p.path}`;
  if (!fs.existsSync(dir)) {
    fs.cpSync(p.dir, dir, { recursive: true, filter: (f) => path.basename(f) !== "node_modules" });
    const packages = path.join(p.dir, "node_modules");
    if (fs.existsSync(packages)) fs.symlinkSync(fs.realpathSync(packages), path.join(dir, "node_modules"));
  }
  const child = spawn("sh", ["-c", p.start], { cwd: dir, stdio: "ignore", detached: true,
    env: { ...process.env, PORT: String(port), X402_RPC_URL: node, [p.facilitator_env ?? "X402_FACILITATOR_URL"]: service,
      ...(p.facilitator_is ? hooked({ "facilitator-is": p.facilitator_is }, service) : {}) } });
  const gone = new Promise<void>((ok) => child.once("exit", () => ok()));
  for (let i = 0; ; i++) {
    try { await fetch(url, p.init); break; } catch { await new Promise((ok) => setTimeout(ok, 100)); }
    if (child.exitCode !== null || i > 300) throw new Error("the project's server did not answer");
  }
  return httpShop(url, async () => {   // the shell and the server below it: one group
    try { process.kill(-child.pid!, "SIGKILL"); } catch { /* it has ended */ }
    await gone;
    for (let i = 0; i < 100; i++) { try { await fetch(url, p.init); await new Promise((ok) => setTimeout(ok, 50)); } catch { return; } }
  }, p.init);
} });

export async function judge(p: Project): Promise<{ stories: number; wrong: Record<string, string[]> }> {
  const wrong: Record<string, string[]> = {}, all = rows(), shop = seller(p);
  for (const { story, order, key } of all) {
    const w = await world(), dir = fs.mkdtempSync(path.join(os.tmpdir(), "walk-"));
    try {
      const got = await play(w, shop, story, order, path.join(dir, "store"));
      if (got.wrong.length) wrong[key] = got.wrong.map((r) => RULES[r]);
    } catch (e) { wrong[key] = [`the story could not be played: ${String(e).slice(0, 120)}`]; } finally { w.close(); fs.rmSync(dir, { recursive: true, force: true }); }
  }
  return { stories: all.length, wrong };
}
if (process.argv[1]?.endsWith("walk-stories.js")) {
  console.log(JSON.stringify(await judge(JSON.parse(process.argv[2]))));
  process.exit(0);
}
