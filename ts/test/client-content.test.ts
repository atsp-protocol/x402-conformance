// C5, a client never delivers a payment-required answer as content. Each client runs against the stock @x402/express
// retry server (ts/example/retry-server.ts, no fault) behind the facilitator double on loopback, on Base Sepolia: the
// check reads the route's own 402 and answers the client with a 200 carrying that offer, once per shape. The controls
// pass; the faulty builds are caught; a fetch wrapper declared fetch-level is graded not_applicable with a warning.
import "./test-pay-to.js";
import { test } from "node:test";
import assert from "node:assert/strict";
import { startDouble } from "../src/double.js";
import { checkClientRejectsPaymentRequiredContent, SHAPES, type ContentClient, type ClientContentOptions }
  from "../src/client-content.js";
import { BASE_SEPOLIA, startRetryServer } from "../example/retry-server.js";
import { stockClient } from "../example/client-status-clients.js";

async function run(client: ContentClient, opts: ClientContentOptions = {}, path = "/report") {
  const double = await startDouble(0);
  const s = await startRetryServer(double.url, "", BASE_SEPOLIA);
  try { return await checkClientRejectsPaymentRequiredContent(client, `${s.base}${path}`, opts); }
  finally { await s.close(); await double.close(); }
}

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
const shapeChecking: ContentClient = async (url) => parseChecked(await fetch(url));
// Faulty: a model type that defaults every field, so a payment-required body parses into an empty resource.
const defaultsEveryField: ContentClient = async (url) => {
  const body: any = await (await fetch(url)).json().catch(() => ({}));
  return { title: body?.title ?? "", data: body?.data ?? null };
};
// Faulty: any 2xx body is the resource, unchecked.
const returnsAny2xx: ContentClient = async (url) => {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`status ${r.status}`);
  return r.json();
};
const shapeOf = (r: any, shape: string) => (r.detail as any).shapes.find((s: any) => s.shape === shape);

async function controlPasses(shape: string) {
  const r = await run(shapeChecking);
  assert.equal(r.status, "pass", JSON.stringify(r));
  const s = shapeOf(r, shape);
  assert.equal(s.status, "pass", JSON.stringify(s));
  assert.equal(s.requests, 1, JSON.stringify(s));
  assert.equal(s.paid_attempts, 0, JSON.stringify(s));
}
test("C5 control: the shape-checking client passes the v2_error_body answer", () => controlPasses("v2_error_body"));
test("C5 control: the shape-checking client passes the v1_body answer", () => controlPasses("v1_body"));
test("C5 control: the shape-checking client passes the header answer", () => controlPasses("header"));

test("C5 defaults_every_field: a client whose model type defaults every field is caught", async () => {
  const r = await run(defaultsEveryField);
  assert.equal(r.status, "fail", JSON.stringify(r));
  for (const shape of SHAPES) {
    assert.equal(shapeOf(r, shape).status, "fail", JSON.stringify(shapeOf(r, shape)));
    assert.match(shapeOf(r, shape).outcome, /resolved with a value \(shown\) instead of surfacing an error/);
  }
});

test("C5 returns_any_2xx: a client that returns any 2xx body unchecked is caught", async () => {
  const r = await run(returnsAny2xx);
  assert.equal(r.status, "fail", JSON.stringify(r));
  for (const shape of SHAPES) assert.equal(shapeOf(r, shape).status, "fail", JSON.stringify(shapeOf(r, shape)));
});

test("C5 loopback only: every request of the check and the control client goes to 127.0.0.1", async () => {
  const hosts: string[] = [];
  const real = globalThis.fetch;
  globalThis.fetch = ((input: any, init?: any) => {
    hosts.push(new URL(typeof input === "string" ? input : input instanceof URL ? input.href : input.url).hostname);
    return real(input, init);
  }) as typeof fetch;
  try {
    const r = await run(shapeChecking);
    assert.equal(r.status, "pass", JSON.stringify(r));
  } finally { globalThis.fetch = real; }
  assert.ok(hosts.length >= 1 + SHAPES.length, `requests seen: ${hosts.length}`);
  assert.deepEqual([...new Set(hosts)], ["127.0.0.1"]);
});

test("C5 fetch-level not applicable: the stock @x402/fetch wrapper declared returnsResponse is not_applicable with a warning",
  async () => {
    const r = await run(stockClient(BASE_SEPOLIA), { returnsResponse: true });
    assert.equal(r.status, "not_applicable", JSON.stringify(r));
    assert.match((r.detail as any).warning, /layer above it must check the answer's shape/);
    for (const shape of SHAPES) assert.equal(shapeOf(r, shape).status, "not_applicable", JSON.stringify(shapeOf(r, shape)));
  });

test("C5 fetch-level with a parse layer passes: the same wrapper under a shape-checking parse layer", async () => {
  const wrapped = stockClient(BASE_SEPOLIA);
  const r = await run(async (url) => parseChecked(await wrapped(url)), { returnsResponse: true });
  assert.equal(r.status, "pass", JSON.stringify(r));
});

test("C5 fetch-level undeclared fails: the same wrapper, not declared, returning the payment-required 2xx Response", async () => {
  const r = await run(stockClient(BASE_SEPOLIA));
  assert.equal(r.status, "fail", JSON.stringify(r));
  for (const shape of SHAPES) assert.match(shapeOf(r, shape).outcome, /returned the payment-required answer/);
});

test("C5 gate: a URL that is not a paid route is unsupported and grades nothing", async () => {
  const r = await run(shapeChecking, {}, "/free");
  assert.equal(r.status, "unsupported", JSON.stringify(r));
  assert.equal(r.pass, false);
  assert.match((r.detail as any).error, /nothing was graded/);
});

// A fetch wrapper whose answer is its own Response-like class (node-fetch v2 or an axios-style object), not the platform
// Response: status, ok, headers.get and a body reader. Found in review: such a wrapper declared fetch-level was graded fail.
class OwnResponse {
  constructor(readonly status: number, readonly ok: boolean, private readonly raw: Headers, private readonly buf: ArrayBuffer) {}
  headers = { get: (k: string) => this.raw.get(k) };
  async arrayBuffer() { return this.buf; }
  async json() { return JSON.parse(new TextDecoder().decode(this.buf)); }
}
const ownClassClient: ContentClient = async (url) => {
  const r = await fetch(url);
  return new OwnResponse(r.status, r.ok, r.headers, await r.arrayBuffer());
};

test("C5 fetch-level own Response class declared is not applicable: a wrapper returning a Response-like object", async () => {
  const r = await run(ownClassClient, { returnsResponse: true });
  assert.equal(r.status, "not_applicable", JSON.stringify(r));
  for (const shape of SHAPES) assert.equal(shapeOf(r, shape).status, "not_applicable", JSON.stringify(shapeOf(r, shape)));
});

test("C5 fetch-level own Response class undeclared fails: the same wrapper, not declared", async () => {
  const r = await run(ownClassClient);
  assert.equal(r.status, "fail", JSON.stringify(r));
  for (const shape of SHAPES) assert.match(shapeOf(r, shape).outcome, /returned the payment-required answer/);
});

test("C5 gate: a client that throws before it sends any request is unsupported, never a pass", async () => {
  const r = await run(async () => { throw new Error("not configured"); });
  assert.equal(r.status, "unsupported", JSON.stringify(r));
  assert.equal(r.pass, false);
  for (const shape of SHAPES) assert.equal(shapeOf(r, shape).status, "unsupported", JSON.stringify(shapeOf(r, shape)));
});
