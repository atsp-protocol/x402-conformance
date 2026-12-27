// XC-371: the adoption kit's second run. An MCP client reads the workflow through the server's own resources, and the walk
// with what it was handed ends where the walk with agent/adopt.json ends. The walk itself is tools/adopt_runner.py.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";
import { createServer as createMcp } from "../src/server.js";

const ROOT = (() => {   // the repository, from dist/test or from test
  let d = path.dirname(fileURLToPath(import.meta.url));
  while (!existsSync(path.join(d, "tools/adopt_runner.py"))) d = path.dirname(d);
  return d;
})();
const FIXTURES = ["ci-already-there", "node-server", "nothing-to-adopt", "python-server"];

/** The reference runner on every fixture: exit code 0 only when each end state is the expected one, byte for byte. */
const walk = (...args: string[]) => {
  const r = spawnSync("python3", [path.join(ROOT, "tools/adopt_runner.py"), ...args], { encoding: "utf8" });
  return { code: r.status, out: r.stdout + r.stderr };
};

test("an MCP client reaches the same end state as the reader of the JSON alone on every fixture", async () => {
  const client = new Client({ name: "adoption-kit", version: "0" }, { capabilities: {} });
  const [a, b] = InMemoryTransport.createLinkedPair();
  await Promise.all([createMcp().connect(b), client.connect(a)]);
  const dir = mkdtempSync(path.join(tmpdir(), "adopt-mcp-"));
  try {
    // from the server's list to the workflow, as a client that knows nothing finds it
    const listed = (await client.listResources()).resources.map((r) => r.uri);
    const uri = listed.find((u) => u.endsWith("/adopt"));
    assert.ok(uri, `the server lists the workflow: ${listed.join(", ")}`);
    const text = (await client.readResource({ uri })).contents.map((c) => String((c as { text?: unknown }).text)).join("");
    const file = path.join(dir, "from-the-server.json");
    writeFileSync(file, text);
    const [alone, mcp] = [walk(), walk("--workflow", file)];
    assert.equal(alone.code, 0, alone.out);
    assert.deepEqual(mcp, alone);
    for (const name of FIXTURES) assert.match(mcp.out, new RegExp(`^${name}: `, "m"));
    // and the walk really went by what the server gave: one byte more in a template, and both projects end elsewhere
    const other = JSON.parse(text);
    other.templates["github-actions.yml"].content += "\n";
    writeFileSync(file, JSON.stringify(other));
    const changed = walk("--workflow", file);
    assert.equal(changed.code, 1);
    assert.equal(changed.out.match(/has other bytes/g)?.length, 2, changed.out);
    // the second version is handed out beside it, and a project of each kind ends where the file of the repository leads it
    assert.ok(listed.includes("x402://agent/adopt-2"), listed.join(", "));
    const second = await client.readResource({ uri: "x402://agent/adopt-2" });
    writeFileSync(file, second.contents.map((c) => String((c as { text?: unknown }).text)).join(""));
    const [here, there] = [walk("--workflow", path.join(ROOT, "agent/adopt-2.json")), walk("--workflow", file)];
    assert.equal(here.code, 0, here.out);
    assert.deepEqual(there, here);
    for (const name of [...FIXTURES, "post-seller", "mcp-tool", "buyer", "payment-service"]) assert.match(there.out, new RegExp(`^${name}: `, "m"));
  } finally {
    rmSync(dir, { recursive: true, force: true });
    await client.close();
  }
});
