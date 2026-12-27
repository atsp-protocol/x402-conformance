// The example of R14 started by hand without a payment service: it says what is missing and ends with 1, where it ended without a word and with 0.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import "./test-pay-to.js";

test("crash-server without X402_FACILITATOR_URL says so and ends with 1", () => {
  const { X402_FACILITATOR_URL: _none, ...env } = process.env;
  const r = spawnSync(process.execPath, [fileURLToPath(new URL("../example/crash-server.js", import.meta.url))], { env, encoding: "utf8", timeout: 20_000 });
  assert.deepEqual([r.status, r.stdout], [1, ""], r.stderr);
  assert.match(r.stderr, /^crash-server: X402_FACILITATOR_URL is not set[^\n]*\n$/);
});
