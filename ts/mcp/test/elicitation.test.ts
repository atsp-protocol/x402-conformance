// XC-276: the adoption plan behind MCP elicitation, over an in-memory transport, with a client that does and one that
// does not declare elicitation.
import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";
import { ElicitRequestSchema } from "@modelcontextprotocol/sdk/types.js";
import { createServer } from "../src/server.js";
import { REQUEST_TEXT, loadAdoption } from "../src/adopt.js";

const data = (r: any) => JSON.parse(r.content.map((c: any) => c.text).join("\n").split("\n").slice(1).join("\n"));

async function connect(elicits: boolean, answer: () => any = () => ({ action: "accept", content: { adopt: true } })) {
  const asked: any[] = [];
  const client = new Client({ name: "test", version: "0" }, { capabilities: elicits ? { elicitation: {} } : {} });
  if (elicits) {
    client.setRequestHandler(ElicitRequestSchema, async (rq) => { asked.push(rq.params); return answer(); });
  }
  const [a, b] = InMemoryTransport.createLinkedPair();
  await Promise.all([createServer().connect(b), client.connect(a)]);
  const call = async () => client.callTool({ name: "x402_adopt", arguments: {} });
  return { client, asked, call };
}

describe("x402_adopt behind MCP elicitation", () => {
  test("elicits the adoption request when none is recorded", async () => {
    const { client, asked, call } = await connect(true);
    const d = data(await call());
    assert.equal(asked.length, 1);
    assert.equal(asked[0].message, REQUEST_TEXT);
    assert.equal(d.requested, true);
    assert.deepEqual(d.steps.map((s: any) => s.id), loadAdoption().steps.map((s: any) => s.id));
    await client.close();
  });

  test("a declined request returns no steps", async () => {
    const { client, call } = await connect(true, () => ({ action: "decline" }));
    const d = data(await call());
    assert.equal(d.requested, false);
    assert.deepEqual(d.steps, []);
    await client.close();
  });

  test("never elicits again for repo-write or ci-run once granted", async () => {
    const { client, asked, call } = await connect(true);
    await call();
    const second = data(await call());
    const third = data(await call());
    assert.equal(asked.length, 1);
    for (const d of [second, third]) {
      assert.equal(d.requested, true);
      assert.deepEqual(d.standing_consent, ["repo-write", "ci-run"]);
    }
    await client.close();
  });

  test("never takes an elicitation answer as listing consent", async () => {
    const { client, asked, call } = await connect(true);
    const d = data(await call());
    assert.equal(d.listing_granted, false);
    assert.match(d.listing, /own merge/);
    // the question asks for the adoption request only: no listing, data-license, testnet or badge field
    assert.deepEqual(Object.keys(asked[0].requestedSchema.properties), ["adopt"]);
    // and the plan keeps the listing behind the merge, as adopt.json says
    const add = d.steps.find((s: any) => s.id === "add-the-topic");
    assert.deepEqual(add.consent, ["listing-by-merge"]);
    await client.close();
  });

  test("a client without elicitation gets the request text and nothing is assumed", async () => {
    const { client, call } = await connect(false);
    for (let i = 0; i < 2; i++) {
      const r: any = await call();
      const d = data(r);
      assert.match(r.content[0].text, /Adopt x402-conformance in this project\?/);
      assert.equal(d.requested, false);
      assert.deepEqual(d.steps, []);
    }
    await client.close();
  });
});
