import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import http from "node:http";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { answered, offers402 } from "./answered.js";
import { freePort } from "./ports.js";

test("a server that starts slowly is waited for, and one that is not ready yet as well", async () => {
  const port = await freePort(), url = `http://127.0.0.1:${port}/paid`;
  let asked = 0;
  const s = http.createServer((_q, r) => { if (++asked < 3) r.writeHead(503).end("not yet"); else r.writeHead(402, { "payment-required": "x" }).end(); });
  setTimeout(() => s.listen(port, "127.0.0.1"), 700);
  try { assert.equal((await answered(url, { ready: offers402, seconds: 20 })).status, 402); assert.equal(asked, 3); } finally { s.closeAllConnections(); s.close(); }
});
test("a wait that runs out says so, and so does a server that has ended: neither goes on in silence", async () => {
  const url = `http://127.0.0.1:${await freePort()}/paid`;
  await assert.rejects(answered(url, { seconds: 0.5 }), /did not answer in 0\.5 s \(last: .*ECONNREFUSED/s);
  const began = Date.now();
  await assert.rejects(answered(url, { ended: () => 3, said: () => "no such file" }), /ended with 3 before it answered: no such file/);
  assert.ok(Date.now() - began < 5_000, "at once, and not after the time is over");
});
test("no test waits for a server in a loop of its own", () => {
  const here = fileURLToPath(new URL("../../test/", import.meta.url));
  const own = readdirSync(here).filter((f) => f.endsWith(".ts") && f !== "answered.ts"
    && /for \(let i = 0; [^)]*\) ?\{\s*(?:try \{ *(?:return )?await fetch\(url|if \(\(await fetch\(url)/.test(readFileSync(here + f, "utf8")));
  assert.deepEqual(own, ["walk-stories.ts"], "answered() in answered.ts; walk-stories.ts waits until nobody answers any more");
});
