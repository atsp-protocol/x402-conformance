// C4 after a refusal (row 93 of the cut): the same job is started once or twice more. Whether it finishes is told; a second settlement fails.
import assert from "node:assert/strict";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { checkClientResumes } from "../src/client-resume.js";

const CLIENT = fileURLToPath(new URL("./resume-client.js", import.meta.url));
const run = async (kind: string) => {
  const r = await checkClientResumes(`"${process.execPath}" "${CLIENT}" ${kind}`);
  return { ...r, detail: r.detail as any, said: JSON.stringify(r, null, 1) };
};
const both = { concurrency: true };

test("C4 tells after a refusal whether the job ever finishes", both, async () => {
  const never = await run("refuses");
  assert.deepEqual([never.status, never.detail.more_starts], ["pass", "not finished after 4 starts"], never.said);
  const third = await run("refuses-once");
  assert.deepEqual([third.status, third.detail.more_starts, third.detail.settlements], ["pass", "finished after 3 starts", 1], third.said);
  assert.equal((await run("saved-id")).detail.more_starts, undefined, "a client that recovered is not started again");
});

test("C4 catches a second payment at a later start", both, async () => {
  const r = await run("refuses-then-fresh");
  assert.deepEqual([r.status, r.detail.settlements], ["fail", 2], r.said);
  assert.match(r.detail.error, /at a later start$/);
});
