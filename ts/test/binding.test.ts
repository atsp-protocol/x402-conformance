import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { BASE_SEPOLIA, DEVNET, startDouble } from "../src/double.js";
import { probeBinding } from "../src/binding.js";
import { decodePaymentRequiredHeader, encodePaymentRequiredHeader } from "@x402/core/http";
import { parseSIWxHeader } from "@x402/extensions/sign-in-with-x";
import { startBindingServer, startSiwxServer, type BindingFault, type SiwxMode } from "../example/binding-server.js";

const failed = (rs: { check: string; pass: boolean }[]) => rs.filter((r) => !r.pass).map((r) => r.check.split(" ")[0]);

async function run(fault: BindingFault, network: string) {
  const double = await startDouble(0);
  const srv = await startBindingServer(double.url, fault, network, 0);
  try {
    const results = await probeBinding({ cheap: `${srv.base}/cheap`, expensive: `${srv.base}/expensive`,
      parameterised: `${srv.base}/items/{id}/premium`, byMethod: `${srv.base}/item`,
      byQuery: [`${srv.base}/report?tier=basic`, `${srv.base}/report?tier=pro`] }, double, network);
    return { results, failed: failed(results) };
  } finally {
    await srv.close();
    await double.close();
  }
}

async function runSiwx(mode: SiwxMode) {
  const double = await startDouble(0);
  const srv = await startSiwxServer(double.url, mode, 0);
  try {
    const results = await probeBinding({ siwx: { cheap: `${srv.base}/siwx/cheap`, expensive: `${srv.base}/siwx/expensive` } },
      double, BASE_SEPOLIA);
    return results.find((r) => r.check.startsWith("R11f "))!;
  } finally {
    await srv.close();
    await double.close();
  }
}

// The SIWX server with a Base mainnet (eip155:8453) offer, in another scheme, listed before the exact Base Sepolia one,
// sign-in-with-x declared for 8453 too, and the chain of every SIGN-IN-WITH-X it receives recorded.
async function runSiwxMainnetFirst() {
  const double = await startDouble(0);
  const chains: string[] = [];
  const pre = (req: any, res: any, next: () => void) => {
    const h = req.headers["sign-in-with-x"];
    if (typeof h === "string") chains.push(String(parseSIWxHeader(h).chainId));
    const set = res.setHeader.bind(res);
    res.setHeader = (name: string, value: any) => {
      if (String(name).toLowerCase() !== "payment-required") return set(name, value);
      const pr: any = decodePaymentRequiredHeader(String(value));
      pr.accepts = [{ ...pr.accepts[0], scheme: "upto", network: "eip155:8453" }, ...pr.accepts];
      const ext = pr.extensions["sign-in-with-x"];
      ext.supportedChains = [{ ...ext.supportedChains[0], chainId: "eip155:8453" }, ...ext.supportedChains];
      return set(name, encodePaymentRequiredHeader(pr));
    };
    next();
  };
  const srv = await startSiwxServer(double.url, "fixed", 0, pre);
  try {
    const results = await probeBinding({ siwx: { cheap: `${srv.base}/siwx/cheap`, expensive: `${srv.base}/siwx/expensive` } },
      double, BASE_SEPOLIA);
    return { r: results.find((x) => x.check.startsWith("R11f "))!, chains };
  } finally {
    await srv.close();
    await double.close();
  }
}

// The SIWX server with another exact offer on the expensive route only (Solana devnet, or Base mainnet): listed before
// its exact Base Sepolia offer ("first"), or in its place ("only"); sign-in-with-x declared for it too; or ("free") the
// expensive route answers 200 with no PAYMENT-REQUIRED. The chain of every SIGN-IN-WITH-X it receives is recorded.
async function runSiwxOtherOfferOnExpensive(where: "first" | "only" | "free", network: string = DEVNET) {
  const double = await startDouble(0);
  const chains: string[] = [];
  const pre = (req: any, res: any, next: () => void) => {
    const h = req.headers["sign-in-with-x"];
    if (typeof h === "string") chains.push(String(parseSIWxHeader(h).chainId));
    if (where === "free" && String(req.url).includes("/expensive")) {
      res.status(200).end("free");
      return;
    }
    const set = res.setHeader.bind(res);
    res.setHeader = (name: string, value: any) => {
      if (String(name).toLowerCase() !== "payment-required" || !String(req.url).includes("/expensive")) {
        return set(name, value);
      }
      const pr: any = decodePaymentRequiredHeader(String(value));
      const other = { ...pr.accepts[0], network };
      pr.accepts = where === "first" ? [other, ...pr.accepts] : [other];
      const ext = pr.extensions["sign-in-with-x"];
      const otherChain = { ...ext.supportedChains[0], chainId: network };
      ext.supportedChains = where === "first" ? [otherChain, ...ext.supportedChains] : [otherChain];
      return set(name, encodePaymentRequiredHeader(pr));
    };
    next();
  };
  const srv = await startSiwxServer(double.url, "fixed", 0, pre);
  try {
    const results = await probeBinding({ siwx: { cheap: `${srv.base}/siwx/cheap`, expensive: `${srv.base}/siwx/expensive` } },
      double, BASE_SEPOLIA);
    const paths = double.calls.map((c) => c.path);
    return { r: results.find((x) => x.check.startsWith("R11f "))!, chains, paths,
      facilitatorCalls: paths.filter((p) => p === "/verify" || p === "/settle").length };
  } finally {
    await srv.close();
    await double.close();
  }
}

describe("R11f sign-in-with-x binding", () => {
  test("R11f: an exact Solana offer listed before the exact Base Sepolia one: the EVM offer is tested, Solana never signed",
    async () => {
      const { r, chains } = await runSiwxOtherOfferOnExpensive("first");
      assert.ok(chains.length > 0, `no SIGN-IN-WITH-X reached the server: ${JSON.stringify(r)}`);
      assert.deepEqual(chains.filter((c) => c !== BASE_SEPOLIA), [], `chains signed for: ${chains.join(", ")}`);
      assert.equal(r.status, "pass", JSON.stringify(r, null, 1));
    });
  test("R11f: an exact Base mainnet offer listed before the Base Sepolia one: Sepolia is tested, mainnet never signed",
    async () => {
      const { r, chains } = await runSiwxOtherOfferOnExpensive("first", "eip155:8453");
      assert.ok(chains.length > 0, `no SIGN-IN-WITH-X reached the server: ${JSON.stringify(r)}`);
      assert.deepEqual(chains.filter((c) => c !== BASE_SEPOLIA), [], `chains signed for: ${chains.join(", ")}`);
      assert.equal(r.status, "pass", JSON.stringify(r, null, 1));
    });
  test("R11f: an expensive route that answers 200 with no PAYMENT-REQUIRED is a failure, with nothing paid or signed",
    async () => {
      const { r, chains, facilitatorCalls, paths } = await runSiwxOtherOfferOnExpensive("free");
      assert.equal(r.status, "fail", JSON.stringify(r, null, 1));
      assert.deepEqual(chains, [], "a SIGN-IN-WITH-X was sent");
      assert.equal(facilitatorCalls, 0, `the facilitator double was asked to verify or settle: ${paths.join(", ")}`);
    });
  test("R11f: an expensive route with no exact EVM offer is unsupported, with nothing paid or signed", async () => {
    const { r, chains, facilitatorCalls, paths } = await runSiwxOtherOfferOnExpensive("only");
    assert.equal(r.status, "unsupported", JSON.stringify(r, null, 1));
    assert.match(String((r.detail as any).reason), /no exact offer on an EVM test chain/, JSON.stringify(r, null, 1));
    assert.deepEqual(chains, [], "a SIGN-IN-WITH-X was sent");
    assert.equal(facilitatorCalls, 0, `the facilitator double was asked to verify or settle: ${paths.join(", ")}`);
  });
  test("R11f: with a mainnet offer listed first, the sign-in is signed for the gated test-chain offer only", async () => {
    const { r, chains } = await runSiwxMainnetFirst();
    assert.ok(chains.length > 0, `no SIGN-IN-WITH-X reached the server: ${JSON.stringify(r)}`);
    assert.deepEqual(chains.filter((c) => c !== BASE_SEPOLIA), [], `chains signed for: ${chains.join(", ")}`);
    assert.equal(r.pass, true, JSON.stringify(r, null, 1));
  });
  test("R11f control: a SIWX server that records the settled route passes", async () => {
    const r = await runSiwx("fixed");
    assert.equal(r.pass, true, JSON.stringify(r, null, 1));
  });
  test("R11f: a SIWX server that records the client's resource.url is caught (stock 2.28.0, x402#3838)", async () => {
    const r = await runSiwx("stock");
    assert.equal(r.pass, false, JSON.stringify(r, null, 1));
    assert.equal((r.detail as any).substituted_resource_url_then_siwx_on_expensive, 200);
  });
});

describe("R11 payment-to-request binding", { concurrency: true }, () => {
  for (const net of [DEVNET, BASE_SEPOLIA]) {
    test(`R11 control: the stock @x402/express server passes R11 on ${net}`, async () => {
      const { results, failed: f } = await run("", net);
      assert.deepEqual(f, [], JSON.stringify(results, null, 1));
      assert.equal(results.length, 6);
    });
    test(`R11a R11b: a server that settles against the client's accepted requirements is caught on ${net}`,
      async () => {
        const { failed: f } = await run("trust_client", net);
        assert.deepEqual(f, ["R11a", "R11b", "R11c", "R11d"]);
      });
    test(`R11c R11d: a server that prices from the client's accepted requirements is caught on ${net}`, async () => {
      const { failed: f } = await run("trust_client", net);
      assert.ok(f.includes("R11c") && f.includes("R11d"), f.join(","));
    });
    test(`R11 control: a server that never serves a paid route is caught on ${net}`, async () => {
      const { failed: f } = await run("refuse_paid", net);
      assert.ok(f.includes("R11"), f.join(","));
    });
    test(`R11e: a server whose route matching sees the decoded path is caught on ${net}`, async () => {
      const { failed: f } = await run("decoded_match", net);
      assert.deepEqual(f, ["R11e"]);
    });
  }
});
