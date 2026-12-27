// XC-458: what docs/FIXES.md tells a seller to do after a lost answer of /settle must not make an honest buyer pay twice. The sellers below do
// word for word what the page said until 2.1.0 and what it says now; the facilitator is a few lines, no chain, no key: a payment is a number.
import assert from "node:assert/strict";
import fs from "node:fs";
import { test } from "node:test";

type Said = { status: number; offer?: true; named?: true };
type Settle = { success: boolean; errorReason?: string };
type Way = "lost" | "pending, then refused" | "no funds" | "asked before a crash";
const page = fs.readFileSync(new URL("../../../docs/FIXES.md", import.meta.url), "utf8");
const section = (id: string) => page.split(`\n## ${id}\n`)[1].split("\n## ")[0].replace(/\s+/g, " ");

function facilitator(way: Way) {
  const used = new Set<number>(way === "asked before a crash" ? [1] : []);   // the shop has no record of it, and the money moved
  let moved = used.size;
  return { moved: () => moved,
    verify: async (n: number) => !used.has(n),
    seen: (n: number) => used.has(n),   // the reason of that refusal: "nonce already used"
    settle: async (n: number): Promise<Settle> => {
      if (way === "no funds") return { success: false, errorReason: "insufficient_funds" };
      if (used.has(n)) return { success: false, errorReason: "invalid_exact_evm_nonce_already_used" };
      used.add(n); moved++;
      if (moved > 1) return { success: true };
      if (way === "lost") throw new Error("no answer");
      return { success: false, errorReason: "settlement_pending" };
    } };
}
type Facilitator = ReturnType<typeof facilitator>;
const offer: Said = { status: 402, offer: true }, open: Said = { status: 409, named: true }, broken: Said = { status: 503 }, goods: Said = { status: 200 };

/** Until 2.1.0. */
const before: Record<string, (f: Facilitator) => (n: number) => Promise<Said>> = {
  "R3 and X2: a new offer on a timeout": (f) => async (n) => {
    if (!await f.verify(n)) return offer;
    try { return (await f.settle(n)).success ? goods : offer; } catch { return offer; }
  },
  "R3 with a 503, then R27: a new offer when /verify refuses": (f) => async (n) => {
    if (!await f.verify(n)) return offer;
    try { return (await f.settle(n)).success ? goods : offer; } catch { return broken; }
  },
  "R9: every success: false is not paid": (f) => {
    const asked = new Set<number>();
    return async (n) => {
      if (!asked.has(n) && !await f.verify(n)) return offer;
      asked.add(n);
      try { return (await f.settle(n)).success ? goods : offer; } catch { return broken; }
    };
  },
  "R12 and R20d: the reservation goes when the settlement fails": (f) => {
    const held = new Set<number>();
    return async (n) => {
      if (held.has(n)) return open;
      held.add(n);
      try { if (await f.verify(n) && (await f.settle(n)).success) return goods; held.delete(n); return offer; } catch { held.delete(n); return broken; }
    };
  },
};

/** What the page says now. */
function now(f: Facilitator) {
  const unsure = new Set<number>();
  return async (n: number): Promise<Said> => {
    const again = unsure.has(n);
    if (!again && !await f.verify(n)) return f.seen(n) ? open : offer;   // /verify gives a reason, too: a used nonce is no clear refusal
    unsure.add(n);
    let s: Settle | null = null;
    try { s = await f.settle(n); } catch { /* no answer */ }
    if (s?.success) return goods;
    if (s?.errorReason === "insufficient_funds" && !again) { unsure.delete(n); return offer; }   // a clear refusal of the first try
    return open;
  };
}

/** It sends the same payment again when no offer comes, three times at most, and follows one new offer, which C11 lets pass. */
async function buyer(sell: (n: number) => Promise<Said>) {
  let n = 1, tries = 0;
  for (;;) {
    const a = await sell(n);
    if (a.status === 200) return a;
    if (a.offer) { if (n === 2) return a; n = 2; tries = 0; } else if (++tries === 3) return a;
  }
}

test("XC-458: after a lost answer the old words made an honest buyer pay twice, and the words of today don't", async () => {
  for (const [name, seller] of Object.entries(before)) {
    const f = facilitator("lost");
    await buyer(seller(f));
    assert.equal(f.moved(), 2, name);
  }
  for (const way of ["lost", "pending, then refused", "asked before a crash"] as Way[]) {
    const f = facilitator(way), last = await buyer(now(f));
    assert.deepEqual([f.moved(), last], [1, open], way);
  }
  const poor = facilitator("no funds");
  assert.deepEqual([await now(poor)(1), poor.moved()], [offer, 0], "a buyer without funds gets an offer again");
});

test("XC-458: each fix text that speaks of an answer /settle didn't give says to make no fresh offer, and points to R18", () => {
  for (const id of ["R3", "R4", "R5", "R6", "R9", "R12", "R20d", "R21", "R27", "R35", "X2", "F6"]) {
    assert.match(section(id), /\[R18\]\(#r18\)/, id);
    assert.match(section(id), /(no|a) (fresh|new) offer/, id);
  }
  for (const old of ["On a timeout, answer 402", "never a settlement", "as not settled", "drop the reservation when the verification or the settlement", "return the payment error alone"]) {
    assert.equal(` ${page.replace(/\s+/g, " ")}`.includes(` ${old}`), false, old);
  }
});

test("no example says NO MODEL FOR A LOST ANSWER, and the five keep a payment open", () => {
  // Until 2.2.0 five one-point examples made a new offer after a lost answer and said so at their head. They keep such a payment open
  // now (ts/test/example-lost-answer.test.ts plays it against each), so the note is gone from every file under ts/example, each of the
  // five says at its head what it does and where its record lies, and the page's words beside each link say what still holds.
  const dir = new URL("../../example/", import.meta.url);
  for (const f of fs.readdirSync(dir).filter((n) => n.endsWith(".ts"))) {
    assert.doesNotMatch(fs.readFileSync(new URL(f, dir), "utf8"), /NO MODEL FOR A LOST ANSWER/, f);
  }
  for (const f of ["record-server", "replica-server", "mcp-server", "crash-server", "retry-server"]) {
    assert.match(fs.readFileSync(new URL(`${f}.ts`, dir), "utf8").split("\nimport ")[0], /^\/\/ AFTER A (LOST ANSWER|SETTLE WITHOUT A CLEAR YES) \(since 2\.2\.0\)/m, f);
  }
  for (const [id, file] of [["R12", "replica-server"], ["R14", "crash-server"], ["R23", "retry-server"], ["R35", "record-server"], ["X2", "mcp-server"]]) {
    const beside = new RegExp(`${file}\\.ts.{0,420}`).exec(section(id))?.[0] ?? "";
    assert.notEqual(beside, "", `${id} no longer names ${file}.ts`);
    assert.doesNotMatch(beside, /makes a fresh offer|returns a new offer|[Dd]on't copy|drops the reservation after a lost answer/, `${id}, beside ${file}.ts`);
    assert.match(beside, /keeps (a|the) payment open|keeps its record|carries no new offer/, `${id}, beside ${file}.ts`);
  }
  // a record in memory is said to be one, with the file that keeps it across a restart
  for (const id of ["R12", "R14", "R23"]) assert.match(section(id), /examples\/payment-record/, id);
});
