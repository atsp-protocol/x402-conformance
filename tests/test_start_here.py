"""XC-470: START HERE has one command for each of six kinds of reader, the same in the four places a reader begins at, and each
of them, its places filled in with an example of ours, ends with a result that graded something."""
from __future__ import annotations

import html
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from tests.ports import free_port

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools")]

import agent_surface  # noqa: E402
import first_steps  # noqa: E402

KINDS = ["seller", "seller-post", "mcp-tool", "buyer", "facilitator", "address"]
DIST = (ROOT / "ts/dist").as_uri()
# The examples that have no command of their own, each a line of JavaScript.
OWN = {
    "post.mjs": f'import {{ startPostServer }} from "{DIST}/example/post-server.js";\n'
                "await startPostServer(process.env.X402_FACILITATOR_URL, undefined, 200, Number(process.env.PORT));\n",
    "tool.mjs": f'import {{ startMcpServer }} from "{DIST}/example/mcp-server.js";\n'
                'await startMcpServer(process.env.X402_FACILITATOR_URL, "", undefined, Number(process.env.PORT));\n',
    # a payment service and a shop that ask nothing of a run but an unpaid GET
    "there.mjs": f'import {{ startDouble }} from "{DIST}/src/double.js";\n'
                 f'import {{ startExample }} from "{DIST}/example/server.js";\n'
                 "const service = await startDouble(), shop = await startExample(service.url);\n"
                 "console.log(JSON.stringify({ service: service.url, shop: shop.url }));\n",
}


def start_here() -> list[dict[str, Any]]:
    return list(json.loads((ROOT / "agent/index.json").read_text(encoding="utf-8"))["start_here"])


class Kinds(unittest.TestCase):
    def test_each_kind_has_one_command_and_it_grades_something_on_our_example(self) -> None:
        self.assertTrue((ROOT / "ts/dist/src/cli.js").is_file(), "the Node suite is not built: cd ts && npm run build")
        here = start_here()
        self.assertEqual([c["for"] for c in here], KINDS)
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in OWN.items():
                Path(tmp, name).write_text(text, encoding="utf-8")
            there = subprocess.Popen(["node", str(Path(tmp, "there.mjs"))], stdout=subprocess.PIPE, text=True)
            self.addCleanup(there.wait)
            self.addCleanup(there.kill)
            assert there.stdout
            self.addCleanup(there.stdout.close)
            up = json.loads(there.stdout.readline())

            def graded(c: dict[str, Any]) -> tuple[str, int, list[str], str]:
                kind, port, work = c["for"], str(free_port()), Path(tmp, c["for"])
                work.mkdir()
                (work / "body.json").write_text('{"jsonrpc": "2.0", "id": 1, "method": "ask"}', encoding="utf-8")
                example = {"seller": ROOT / "ts/dist/example/server.js", "seller-post": Path(tmp, "post.mjs"),
                           "mcp-tool": Path(tmp, "tool.mjs"),
                           "buyer": ROOT / "ts/dist/example/client-run-clients.js"}.get(kind)
                fill = {"https://<YOUR_FACILITATOR>": up["service"], "https://<ADDRESS>": up["shop"], "<PORT>": port,
                        "<PAID_ROUTE>": "paid", "<MCP_PATH>": "mcp", "<TOOL>": "forecast", "<ARGUMENTS>": "{}",
                        "<BODY_FILE>": "body.json",
                        "<COMMAND>": shlex.join(["node", str(example), *(["stock"] if kind == "buyer" else [])])}
                command = []
                for w in c["command"]:
                    for place, value in fill.items():
                        w = w.replace(place, value)
                    self.assertNotRegex(w, r"<[A-Z_]+>", f"{kind}: a place that nothing here fills in")
                    command.append(w)
                if "--start" in command and kind != "buyer":   # all six run at once here: each stand-in on a port of its own
                    command += ["--port", str(free_port())]
                env = {**os.environ, "PORT": port, "PYTHONPATH": str(ROOT / "src")}
                p = subprocess.run(first_steps.program(command, "0.0.0", lambda *_: False), cwd=work, env=env,
                                   stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=250)
                out = work / "result.json"
                doc = json.loads(out.read_text(encoding="utf-8") if out.is_file() else p.stdout or "{}")
                rows = [r for x in doc.get("results", []) for r in x.get("checks", [x])]
                checked = [r["check"] for r in rows if r.get("status") in ("pass", "fail") or r["pass"]]
                return kind, p.returncode, checked, p.stderr[-600:]

            with ThreadPoolExecutor(len(here)) as pool:
                for kind, code, checks, said in pool.map(graded, here):
                    with self.subTest(kind):
                        self.assertIn(code, (0, 1), said)
                        own = {"mcp-tool": "X", "buyer": "C", "facilitator": "S", "address": "P"}.get(kind, "R")
                        self.assertTrue([c for c in checks if c.startswith(own)], f"nothing of its kind: {checks} {said}")

    def test_the_form_for_a_package_that_is_installed_already_is_a_command(self) -> None:
        made = agent_surface.build(str(ROOT))
        self.assertIn(agent_surface.INSTALLED, made["docs/site/llms.txt"])
        self.assertEqual(json.loads(made["agent/index.json"])["installed_already"], agent_surface.INSTALLED)
        with tempfile.TemporaryDirectory() as d:   # as an install leaves it: the package, and its commands in .bin
            bins = json.loads((ROOT / "ts/package.json").read_text(encoding="utf-8"))["bin"]
            Path(d, "node_modules/.bin").mkdir(parents=True)
            Path(d, "node_modules/x402-conformance-svm").symlink_to(ROOT / "ts")
            Path(d, "package.json").write_text('{"private": true}', encoding="utf-8")
            for name, file in bins.items():
                Path(d, "node_modules/.bin", name).symlink_to(f"../x402-conformance-svm/{file}")
                os.chmod(ROOT / "ts" / file, 0o755)   # npm does it at an install
            p = subprocess.run(["npx", "--no-install", "x402-conformance-svm", "probe", "--list-checks"], cwd=d,
                               capture_output=True, text=True, timeout=60)
        self.assertEqual((p.returncode, json.loads(p.stdout or "{}").get("command")), (0, "probe"), p.stderr[-400:])

    def test_the_four_places_say_the_same_commands(self) -> None:
        shown = [agent_surface._shown(c["command"]) for c in start_here()]
        self.assertEqual(len(shown), len(KINDS))
        for page in ("docs/site/llms.txt", "README.md", "docs/site/index.html"):
            text = html.unescape((ROOT / page).read_text(encoding="utf-8"))
            at = [text.find(s) for s in shown]
            with self.subTest(page):
                self.assertNotIn(-1, at, f"{page} lacks {[s for s, i in zip(shown, at, strict=True) if i < 0]}")
                self.assertEqual(at, sorted(at), "in the same order")
                part = text[at[0]:at[-1]]
                ours = r"(?:npx -y x402-conformance-svm|pipx run --spec x402-conformance x402conf) [a-z]+ --?\S+.*"
                others = [c for c in re.findall(ours, part)
                          if not any(s in c for s in shown) and "--help" not in c]
                self.assertEqual(others, [], "no other command stands between them")


if __name__ == "__main__":
    unittest.main()
