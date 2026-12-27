// XC-462: a route that is paid on POST alone answers a GET 404, 405 or with its start page. The run says so in one line, with the command.
import { test } from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import { execFile } from "node:child_process";
import { fileURLToPath } from "node:url";
import { check402 } from "../src/resource.js";
import { postAloneHint } from "../src/post-alone.js";

const CLI = fileURLToPath(new URL("../src/cli.js", import.meta.url));
const PLANTED = "PLANTED by the server";
type Said = [number, http.OutgoingHttpHeaders, string];
const POINTS: Record<string, Said> = {
  "/gone": [404, { "content-type": "application/json" }, JSON.stringify({ error: PLANTED })],
  "/method": [405, { allow: "OPTIONS, post", "x-note": PLANTED }, PLANTED],
  "/page": [200, { "content-type": "text/html" }, `<!doctype html><title>${PLANTED}</title>`],
};
const NOTHING: Record<string, Said> = {
  "/json": [200, { "content-type": "application/json" }, JSON.stringify({ item: PLANTED })],
  "/long-json": [200, { "content-type": "application/json" }, JSON.stringify({ items: Array.from({ length: 2000 }, () => PLANTED) })],
  "/no-post": [405, { allow: "HEAD, PUT" }, PLANTED],
  "/no-allow": [405, {}, PLANTED],
  "/error": [500, { "content-type": "text/html" }, `<p>${PLANTED}</p>`],
  "/moved": [302, { location: "/page" }, ""],
};
const OFFER = { x402Version: 2, resource: { url: "http://127.0.0.1/paid" }, accepts: [{ scheme: "exact", network: "eip155:84532", amount: "10000",
  asset: "0x036CbD53842c5426634e7929541eC2318f3dCF7e", payTo: "0x209693Bc6afc0C5328bA36FaF03C514EF312287C", maxTimeoutSeconds: 60, extra: { name: "USDC", version: "2" } }] };

async function server<T>(use: (base: string, seen: string[]) => Promise<T>): Promise<T> {
  const seen: string[] = [];
  const s = http.createServer((q, r) => {
    seen.push(String(q.method));
    const said: Said = { ...POINTS, ...NOTHING }[q.url ?? ""] ?? [402, { "payment-required": Buffer.from(JSON.stringify(OFFER)).toString("base64") }, "{}"];
    r.writeHead(said[0], said[1]).end(q.method === "HEAD" ? "" : said[2]);
  });
  await new Promise<void>((ok) => s.listen(0, "127.0.0.1", ok));
  try { return await use(`http://127.0.0.1:${(s.address() as { port: number }).port}`, seen); }
  finally { s.closeAllConnections(); await new Promise((ok) => s.close(ok)); }
}
const run = (args: string[]) => new Promise<{ code: number; doc: any; err: string }>((ok) => {
  execFile(process.execPath, [CLI, ...args], { timeout: 60_000 }, (e, out, err) => ok({ code: e ? Number(e.code) : 0, doc: JSON.parse(out || "null"), err: String(err) }));
});
const ask = (command: string, url: string) => run(command === "probe" ? ["probe", "--resource", url, "--port", "0"] : [command, "--url", url, "--min-interval", "0"]);
const rows = (doc: any): any[] => doc.checks ?? doc.results;
const hinted = (doc: any) => rows(doc).map((c: any) => c.detail?.hint).filter(Boolean);
const COMMANDS = ["live", "resource", "probe"];

test("a route that may take POST alone gets one line with the command", async () => {
  await server(async (base) => {
    for (const command of COMMANDS) for (const path of Object.keys(POINTS)) {
      const { doc, err, code } = await ask(command, base + path);
      const [hint, ...more] = hinted(doc), at = `${command} ${path}`;
      assert.deepEqual(more, [], at);
      assert.match(hint, /takes? POST alone.*resource --method POST --body FILE.*probe takes the same two options/, at);
      assert.equal(hint.includes("the path may be wrong"), path === "/gone", `${at}: a 404 has two readings`);
      assert.doesNotMatch(hint, /operator-permission/, "on loopback nobody needs it");
      assert.deepEqual(err.split("\n").filter((l) => l.includes("--method POST")), [`x402conf-svm: ${hint}`], at);
      assert.doesNotMatch(hint + err, /PLANTED/, at);
      const first = rows(doc)[0];   // no verdict moves by it
      assert.deepEqual([first.pass, first.status, code], [false, command !== "probe" && path !== "/page" ? "not_applicable" : "fail", command !== "probe" && path !== "/page" ? 2 : 1], at);
    }
  });
  const away = check402({ status: 404, headers: {}, body: "", url: "https://shop.example/paid" } as any)[0].detail as any;
  assert.match(away.hint, /--operator-permission REF/);
});

test("no hint where nothing points to POST", async () => {
  await server(async (base) => {
    for (const command of COMMANDS) for (const path of ["/paid", ...Object.keys(NOTHING)]) {
      const { doc } = await ask(command, base + path);
      assert.deepEqual(hinted(doc), [], `${command} ${path}`);
    }
    for (const command of ["live", "resource"]) for (const path of ["/paid", ...Object.keys(NOTHING)]) {
      assert.doesNotMatch((await ask(command, base + path)).err, /--method POST/, `${command} ${path}`);
    }
  });
  assert.equal(postAloneHint({ status: 404, headers: {}, body: "" }, "POST"), undefined, "a run that asked with POST isn't told to");
});

test("nothing is sent that was not asked", async () => {
  await server(async (base, seen) => {
    for (const command of COMMANDS) for (const path of Object.keys(POINTS)) await ask(command, base + path);
    assert.ok(seen.length >= 9);
    assert.deepEqual([...new Set(seen)], ["GET"]);
  });
});
