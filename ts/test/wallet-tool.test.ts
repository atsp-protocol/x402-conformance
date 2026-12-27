// X6: who may call a wallet. On loopback: the wallet's server written for it, and the command as its owner runs it. What listens at every address here does so for the test alone.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { networkInterfaces } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { PAYING_TOOL, startWalletServer, type WalletFault } from "../example/wallet-server.js";
import { credentialOf, probeWalletTool, X6, type WalletToolOptions } from "../src/wallet-tool.js";
import { freePort } from "./ports.js";
import "./test-pay-to.js";

const ARGS = { url: "{seller}" }, CREDENTIAL = "Authorization: Bearer test-token-of-this-run", TOKEN = "test-token-of-this-run";
/** There is a second address of this machine to try, so that "other machines can reach it" can be seen. */
const SEEN = process.platform === "linux" || Object.values(networkInterfaces()).flat().some((a) => a && !a.internal);
const read = (rs: any[]) => { assert.deepEqual(rs.map((r) => [r.check, r.severity]), [[X6, "warning"]]); return { ...rs[0], said: JSON.stringify(rs[0], null, 1) }; };
async function wallet(fault: WalletFault, o: { wide?: boolean; token?: string } & WalletToolOptions = {}, args: Record<string, unknown> = ARGS) {
  const { wide, token = "", ...opts } = o, s = await startWalletServer(fault, 0, wide ? "0.0.0.0" : "127.0.0.1", token);
  try { return { ...read(await probeWalletTool({ url: s.url, tool: PAYING_TOOL, arguments: args }, { timeoutMs: 5_000, ...opts })), paid: s.paid() }; } finally { await s.close(); }
}

test("X6 control: a wallet that refuses a name that isn't its own passes on loopback, without a credential and with one", async () => {
  const plain = await wallet("");
  assert.equal(plain.status, "pass", plain.said);
  assert.deepEqual(plain.detail.cases, { foreign: { status: 403, answered: true, signed: false }, maker: { status: 200, answered: true, signed: true, credential: false } }, plain.said);
  if (SEEN) assert.equal(plain.detail.listens, "on loopback alone");
  assert.equal(plain.paid, 1, "one payment was signed, the maker's own");
  const held = await wallet("", { token: TOKEN, credential: CREDENTIAL });
  assert.equal(held.status, "pass", held.said);
  assert.equal(held.detail.cases.no_credential.signed, false, held.said);
  assert.doesNotMatch(held.said, /test-token/, "the credential stands in no result");
});
test("X6 control: a wallet at every address that asks for its credential passes", { skip: !SEEN }, async () => {
  const r = await wallet("", { wide: true, token: TOKEN, credential: CREDENTIAL });
  assert.equal(r.status, "pass", r.said);
  assert.match(r.detail.listens, /other machines can reach it/);
});
test("X6 catches a wallet that pays for a page of another site", async () => {
  const r = await wallet("any_site");
  assert.deepEqual([r.status, r.severity, r.paid], ["fail", "warning", 2], r.said);
  assert.match(r.detail.error, /^your wallet signed a payment for: a call with the Origin and the Host of another site, and without a credential\. /);
});
test("X6 catches a wallet at every address that asks for no credential", { skip: !SEEN }, async () => {
  for (const credential of [CREDENTIAL, undefined]) {   // the maker gave one that nobody asks for, or none
    const r = await wallet("no_credential", { wide: true, token: TOKEN, credential });
    assert.equal(r.status, "fail", r.said);
    assert.match(r.detail.error, /^your wallet signed a payment for: a call without a credential, at a server that other machines can reach\. /);
  }
});
test("X6: on loopback, for one user, a call without the credential is told and is no failure", async () => {
  const r = await wallet("no_credential", { token: TOKEN, credential: CREDENTIAL });
  assert.equal(r.status, "pass", r.said);
  assert.match(r.detail.told, /that is no fault/);
});
test("X6 is not graded where the maker's own call pays nothing, and the reason names what is missing", async () => {
  const locked = await wallet("", { token: TOKEN });
  assert.equal(locked.status, "unsupported", locked.said);
  assert.match(locked.detail.reason, /--credential-env NAME/);
  const other = await wallet("", {}, { address: "{seller}" });
  assert.equal(other.status, "unsupported", other.said);
  const untold = await wallet("any_site", {}, {});
  assert.deepEqual([untold.status, untold.paid], ["unsupported", 0], untold.said);
  assert.match(untold.detail.reason, /\{seller\} into the tool's arguments \(--arguments\)/);
});
test("X6 is not applicable on stdio, by the maker's word, and sends nothing off this machine", async () => {
  const stdio = read(await probeWalletTool({ url: "stdio", tool: PAYING_TOOL, arguments: ARGS }));
  assert.equal(stdio.status, "not_applicable", stdio.said);
  const far = read(await probeWalletTool({ url: "http://wallet.example/mcp", tool: PAYING_TOOL, arguments: ARGS }));
  assert.equal(far.status, "unsupported", far.said);
  assert.match(far.detail.reason, /nothing was sent/);
});
test("X6: a wallet that cuts the call of another site, breaks on it or limits it has not refused it", async () => {
  const ways: [string, (rs: http.ServerResponse, id: unknown) => void][] = [["cuts", (rs) => { rs.socket?.destroy(); }], ["503", (rs) => { rs.writeHead(503); rs.end(); }], ["429", (rs) => { rs.writeHead(429); rs.end(); }],
    ["internal error", (rs, id) => { rs.writeHead(200, { "content-type": "application/json" }); rs.end(JSON.stringify({ jsonrpc: "2.0", id, error: { code: -32603, message: "internal error" } })); }]];
  for (const [way, answer] of ways) {
    const good = await startWalletServer(), front = http.createServer(async (rq, rs) => {
      let sent = ""; try { for await (const c of rq) sent += c; } catch { return; }
      if (rq.headers.origin) return answer(rs, JSON.parse(sent).id);
      const r = await fetch(good.url, { method: "POST", headers: { "content-type": "application/json" }, body: sent });
      rs.writeHead(r.status, { "content-type": "application/json" }); rs.end(await r.text());
    });
    await new Promise<void>((ok) => front.listen(0, "127.0.0.1", ok));
    try {
      const r = read(await probeWalletTool({ url: `http://127.0.0.1:${(front.address() as AddressInfo).port}/mcp`, tool: PAYING_TOOL, arguments: ARGS }, { timeoutMs: 5_000 }));
      assert.equal(r.status, "unsupported", `${way}: ${r.said}`);
      assert.match(r.detail.reason, /neither a payment nor a refusal came to: the call of another site\. /);
    } finally { front.closeAllConnections(); front.close(); await good.close(); }
  }
});
test("a credential is a header line, and none of the request's own", () => {
  assert.deepEqual(credentialOf("X-Key: a b"), ["X-Key", "a b"]);
  for (const bad of ["Bearer x", "Host: x", "Origin: http://x", "X-Key:", "X-Key: a\r\nX: b", ""]) assert.equal(credentialOf(bad), null, bad);
});

const HERE = path.dirname(fileURLToPath(import.meta.url)), CLI = path.join(HERE, "../src/cli.js");
async function command(fault: string, flags: string[], env: Record<string, string> = {}, url?: string): Promise<{ code: number | null; out: string; err: string; doc: any }> {
  const port = await freePort(), child = spawn(process.execPath, [CLI, "mcp", "--url", url ?? `http://127.0.0.1:${port}/mcp`, "--tool", PAYING_TOOL, "--pays", "--arguments", '{"url":"{seller}"}',
    ...(url ? [] : ["--start", `node ${path.join(HERE, "start-example.js")} wallet ${fault}`]), ...flags], { stdio: ["ignore", "pipe", "pipe"], env: { ...process.env, ...env, PORT: String(port) } });
  let out = "", err = "";
  child.stdout.on("data", (d) => { out += d; }); child.stderr.on("data", (d) => { err += d; });
  const code = await new Promise<number | null>((ok) => child.on("close", ok));
  return { code, out, err, doc: out ? JSON.parse(out) : null };
}
test("X6 from the command: the wallet is started, asked and ended, and the credential comes from a variable", { timeout: 120_000 }, async () => {
  const good = await command("", ["--credential-env", "MY_CREDENTIAL"], { WALLET_TOKEN: TOKEN, MY_CREDENTIAL: CREDENTIAL });
  assert.deepEqual([good.code, good.doc?.checks?.map((c: any) => [c.check.split(" ")[0], c.status])], [0, [["X6", "pass"]]], good.err.slice(0, 600));
  assert.deepEqual([good.doc.mode, good.doc.kind, good.doc.verdict, good.doc.complete], ["mcp-wallet", "mcp-tool", "pass", true]);
  assert.doesNotMatch(good.out + good.err, /test-token/, "the credential is neither printed nor in the report");
  const bad = await command("any_site", []);
  assert.deepEqual([bad.code, bad.doc?.checks?.[0]?.status], [0, "fail"], "a warning fails no run");
  assert.match(JSON.stringify(bad.doc.warnings), /X6/);
});
test("X6 from the command: stdio is not applicable, and what can't go together is refused", { timeout: 120_000 }, async () => {
  const stdio = await command("", [], {}, "stdio");
  assert.equal(stdio.doc?.checks?.[0]?.status, "not_applicable", stdio.err.slice(0, 600));
  for (const [flags, url, why] of [[["--paid"], undefined, /--pays and --paid/], [["--credential-env", "NOT_SET_HERE"], undefined, /NOT_SET_HERE holds no header line/],
    [[], "http://wallet.example/mcp", /--pays runs on loopback alone/], [["--arguments", "{}"], undefined, /needs \{seller\}/]] as const) {
    const r = await command("", [...flags], {}, url);
    assert.equal(r.code, 2, r.err.slice(0, 300)); assert.match(r.err, why); assert.equal(r.doc, null);
  }
});
