// C8, the PAYMENT-SIGNATURE a client sends is base64-encoded JSON (XC-153). The stock @x402/express retry server behind
// the facilitator double on loopback, on Base Sepolia. The stock @x402/fetch client passes; three faulty clients send
// the header as raw JSON, as a value that is not base64, and as base64 that is not a JSON object, and are caught.
import "./test-pay-to.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { startDouble } from "../src/double.js";
import { checkClientHeaderEncoding, headerCause } from "../src/client-header.js";
import { BASE_SEPOLIA, startRetryServer } from "../example/retry-server.js";
import { payingClient } from "../example/client-version-clients.js";

/** The stock client, with its outgoing PAYMENT-SIGNATURE rewritten by `mutate` (it reads the global fetch when called). */
function rewritingClient(network: string, mutate: (value: string) => string) {
  const stock = payingClient(network, "");
  return async (url: string): Promise<Response> => {
    const real = globalThis.fetch;
    globalThis.fetch = ((input: any, init?: any) => {
      const h = new Headers(init?.headers ?? (input instanceof Request ? input.headers : undefined));
      const v = h.get("payment-signature");
      if (v !== null) {
        h.set("payment-signature", mutate(v));
        return real(input instanceof Request ? input.url : input, { ...init, headers: h });
      }
      return real(input, init);
    }) as typeof fetch;
    try { return await stock(url); } finally { globalThis.fetch = real; }
  };
}

const FAULTS = {
  raw_json: (v: string) => Buffer.from(v, "base64").toString("utf8"),
  not_base64: (v: string) => `%${v}%`,
  not_object: () => Buffer.from(JSON.stringify(["x402Version", 2])).toString("base64"),
};

async function run(client: (u: string) => Promise<Response>) {
  const double = await startDouble(0);
  const s = await startRetryServer(double.url, "", BASE_SEPOLIA);
  try {
    return { r: await checkClientHeaderEncoding(client, s.url, double), settles: double.successes.length };
  } finally { await s.close(); await double.close(); }
}

test("C8 control: the stock @x402/fetch client sends PAYMENT-SIGNATURE as base64-encoded JSON", async () => {
  const { r, settles } = await run(payingClient(BASE_SEPOLIA, ""));
  assert.equal(r.check.split(" ")[0], "C8");
  assert.equal(r.pass, true, JSON.stringify(r));
  const d = r.detail as any;
  assert.ok(d.headers.length >= 1 && d.headers.every((h: any) => h.cause === null), JSON.stringify(d));
  assert.equal(d.final_status, 200, JSON.stringify(d));
  assert.equal(settles, 1);
});

async function caught(name: keyof typeof FAULTS, cause: string) {
  const { r, settles } = await run(rewritingClient(BASE_SEPOLIA, FAULTS[name]));
  assert.equal(r.pass, false, JSON.stringify(r));
  const d = r.detail as any;
  assert.equal(d.headers[0].cause, cause, JSON.stringify(d));
  assert.ok(d.error.includes(cause), d.error);
  assert.equal(settles, 0);
}

test("C8 raw_json: a client that sends the header as raw JSON fails, naming it, and nothing settles", async () => {
  await caught("raw_json", "raw JSON");
});

test("C8 not_base64: a client that sends the header as not base64 fails, naming it, and nothing settles", async () => {
  await caught("not_base64", "not base64");
});

test("C8 not_object: a client that sends the header as base64 but not a JSON object fails, naming it, and nothing settles", async () => {
  await caught("not_object", "base64 but not a JSON object");
});

test("C8 headerCause: padding is accepted, the URL-safe alphabet and a JSON string are not", () => {
  const obj = Buffer.from(JSON.stringify({ x402Version: 2 })).toString("base64");
  assert.equal(headerCause(obj), null);
  assert.equal(headerCause(obj.replace(/=+$/, "")), null);
  assert.equal(headerCause('{"x402Version":2}'), "raw JSON");
  assert.equal(headerCause("ab-_"), "not base64");
  assert.equal(headerCause(Buffer.from('"payment"').toString("base64")), "base64 but not a JSON object");
});
