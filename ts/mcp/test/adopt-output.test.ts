// XC-276 follow-up: x402_adopt declares an outputSchema, and every answer it gives (the plan, the request text for a
// client that cannot be asked, and a declined request) carries structured content that matches it.
import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";
import { ElicitRequestSchema } from "@modelcontextprotocol/sdk/types.js";
import { z } from "zod";
import { createServer } from "../src/server.js";
import { ADOPT_OUTPUT, loadAdoption } from "../src/adopt.js";

async function connect(elicits: boolean, answer: () => any = () => ({ action: "accept", content: { adopt: true } })) {
  const client = new Client({ name: "test", version: "0" }, { capabilities: elicits ? { elicitation: {} } : {} });
  if (elicits) client.setRequestHandler(ElicitRequestSchema, async () => answer());
  const [a, b] = InMemoryTransport.createLinkedPair();
  await Promise.all([createServer().connect(b), client.connect(a)]);
  return client;
}

const shape = z.object(ADOPT_OUTPUT).strict();

describe("x402_adopt's typed output", () => {
  test("x402_adopt advertises an output schema", async () => {
    const client = await connect(true);
    const tool = (await client.listTools()).tools.find((t) => t.name === "x402_adopt");
    assert.ok(tool?.outputSchema, "x402_adopt has an outputSchema");
    assert.deepEqual(Object.keys((tool!.outputSchema as any).properties).sort(), Object.keys(ADOPT_OUTPUT).sort());
    await client.close();
  });

  test("every answer of x402_adopt matches its output schema", async () => {
    const answers: any[] = [];
    for (const [elicits, answer] of [[true, undefined], [true, () => ({ action: "decline" })], [false, undefined]] as const) {
      const client = await connect(elicits, answer as any);
      const r: any = await client.callTool({ name: "x402_adopt", arguments: {} });
      assert.ok(r.structuredContent, "structured content is returned");
      shape.parse(r.structuredContent);   // throws on a field the schema does not name, or a wrong type
      answers.push(r.structuredContent);
      await client.close();
    }
    const [granted, declined, noElicit] = answers;
    assert.equal(granted.requested, true);
    assert.deepEqual(granted.steps.map((s: any) => s.id), loadAdoption().steps.map((s: any) => s.id));
    assert.equal(granted.listing_granted, false);
    assert.deepEqual([declined.requested, declined.steps], [false, []]);
    assert.equal(noElicit.requested, false);
    assert.ok(typeof noElicit.request === "string" && noElicit.request.length > 0);
  });
});
