"""XC-279: the Range Worker serves, byte for byte, what src/x402conf/range.py answers, and its table is current."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import range_worker as W  # noqa: E402

WORKER = os.path.join(ROOT, "deploy", "cloudflare", "range-worker", "src", "index.js")
TABLE = os.path.join(ROOT, "deploy", "cloudflare", "range-worker", "answers.json")
HARNESS = """
const store = new Map();
globalThis.caches = { default: { async match(r) { const e = store.get(r.url); return e && new Response(e.b, e.i); },
  async put(r, res) { store.set(r.url, { b: await res.text(), i: { status: res.status, headers: [...res.headers] } }); } } };
import { pathToFileURL } from "node:url";
const mod = await import(pathToFileURL(process.argv[2]).href);
const out = {};
for (const p of JSON.parse(process.argv[3])) {
  const r = await mod.default.fetch(new Request("https://worker.invalid" + p), {}, {});
  out[p] = { status: r.status, headers: [...r.headers.entries()], body: await r.text() };
}
console.log(JSON.stringify(out));
"""


def worker_answers(paths: list[str]) -> dict:
    """Run the Worker in node with its table inlined (as wrangler bundles it) and an in-memory caches.default, from a
    scratch copy of the kit so its imports resolve, and ask it for each path."""
    import shutil  # noqa: PLC0415
    with tempfile.TemporaryDirectory() as d:
        kit = os.path.join(d, "cloudflare")
        shutil.copytree(os.path.dirname(os.path.dirname(os.path.dirname(WORKER))), kit)
        mod = os.path.join(kit, "range-worker", "src", "index.js")
        table = open(TABLE, encoding="utf-8").read()
        with open(mod, encoding="utf-8") as f:
            src = f.read().replace('import table from "../answers.json";', "const table = " + table + ";", 1)
        with open(mod, "w", encoding="utf-8") as f:
            f.write(src)
        h = os.path.join(kit, "h.mjs")
        with open(h, "w", encoding="utf-8") as f:
            f.write(HARNESS)
        out = subprocess.run(["node", h, mod, json.dumps(paths)], capture_output=True, text=True, timeout=60)
        if out.returncode:
            raise AssertionError(out.stderr)
        return json.loads(out.stdout)


class RangeWorker(unittest.TestCase):
    def test_every_answer_byte_equals_range_py(self) -> None:
        self.assertTrue(shutil.which("node"), "node is needed to run the Worker: a missing node fails, never skips")
        live = W.record(W.base())["answers"]
        unknown = ["/range/Z9", "/range/nothing-here"]
        got = worker_answers(list(live) + ["/range/"] + unknown)
        for p, a in live.items():
            w = got[p]
            self.assertEqual(w["status"], a["status"], p)
            self.assertEqual(w["body"].encode(), a["body"].encode(), p)
            want = {k.lower(): v for k, v in a["headers"]}
            self.assertEqual({k: v for k, v in w["headers"] if k in want}, want, p)
        self.assertEqual(got["/range/"]["body"], live["/range"]["body"])
        # an unknown case: the same bytes range.py sends
        sys.path.insert(0, os.path.join(ROOT, "src"))
        from x402conf import range as R  # noqa: PLC0415
        for p in unknown:
            cid = p.split("/")[2]
            want = json.dumps({"error": f"no case {cid}", "cases": sorted(R.BY_ID)})
            self.assertEqual((got[p]["status"], got[p]["body"]), (404, want), p)

    def test_the_generated_table_is_current(self) -> None:
        self.assertEqual(W.main(["--check"]), 0)


if __name__ == "__main__":
    unittest.main()
