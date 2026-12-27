"""XC-434: the Action hands the method and the body of a POST route to the probe, and the page shows a paid MCP tool."""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def step(name: str) -> str:
    """One step of action.yml, as text, from its name to the next one's."""
    text = (ROOT / "action.yml").read_text(encoding="utf-8")
    at = text.index(f"    - name: {name}")
    end = text.find("\n    - name:", at + 1)
    return text[at:end if end > 0 else None]


class Action(unittest.TestCase):
    PROBE = "Resource-server checks R0-R11, R14 and R20 (facilitator double on loopback)"

    def args(self, **env: str) -> list[str]:
        """The step's own shell lines, run with a stand-in for node that writes down what it was given."""
        script = textwrap.dedent(step(self.PROBE).split("      run: |\n", 1)[1])
        with tempfile.TemporaryDirectory() as d:
            node = Path(d, "x402c-node", "bin", "node")
            node.parent.mkdir(parents=True)
            node.write_text('#!/bin/bash\nshift\nprintf "%s\\0" "$@" > "$RUNNER_TEMP/args"\n', encoding="utf-8")
            node.chmod(0o755)
            given = {"PATH": os.environ["PATH"], "RUNNER_TEMP": d, "GITHUB_ACTION_PATH": str(ROOT),
                     "X402C_DIR": str(Path(d, "out")), "X402C_PORT": "4402", "X402C_NETWORK": "auto", **env}
            r = subprocess.run(["bash", "-eo", "pipefail", "-c", script], cwd=d, capture_output=True, text=True,
                               timeout=60, env=given)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()), ["args", "out", "x402c-node"], "nothing else ran")
            return [v.replace(d, "DIR") for v in Path(d, "args").read_text(encoding="utf-8").split("\0")[:-1]]

    def test_the_two_inputs_reach_the_probe_and_no_shell_line(self) -> None:
        text = step(self.PROBE)
        for name, var in (("resource-method", "X402C_METHOD"), ("resource-body", "X402C_BODY")):
            self.assertIn(f"        {var}: ${{{{ inputs.{name} }}}}\n", text.split("      run: |\n", 1)[0])
        self.assertNotIn("${{", text.split("      run: |\n", 1)[1], "no input stands in the shell lines as text")
        plain = self.args(X402C_RESOURCE="http://127.0.0.1:4020/mcp")
        self.assertNotIn("--method", plain)
        self.assertNotIn("--body", plain)
        with_both = self.args(X402C_RESOURCE="http://127.0.0.1:4020/mcp", X402C_METHOD="POST", X402C_BODY="tests/call.json")
        at = with_both.index("--method")
        self.assertEqual(with_both[at:at + 4], ["--method", "POST", "--body", "tests/call.json"])
        self.assertEqual([a for a in with_both if a not in with_both[at:at + 4]], plain, "and nothing else changes")
        # a value that would run as shell text arrives as one argument, and runs nothing
        evil = 'a.json"; touch "$RUNNER_TEMP/ran"; $(touch "$RUNNER_TEMP/ran") `id` #'
        self.assertIn(evil, self.args(X402C_RESOURCE="http://127.0.0.1:4020/mcp", X402C_METHOD="POST", X402C_BODY=evil))
        # without resource-url neither is handed on: the binding routes are asked as they always were
        alone = self.args(X402C_B_CHEAP="http://127.0.0.1:4020/a", X402C_B_DEAR="http://127.0.0.1:4020/b",
                          X402C_METHOD="POST", X402C_BODY="tests/call.json")
        self.assertNotIn("--method", alone)
        self.assertNotIn("--body", alone)


class Page(unittest.TestCase):
    def test_the_page_shows_a_paid_tool_called_with_post(self) -> None:
        page = (ROOT / "docs" / "USING.md").read_text(encoding="utf-8")
        section = page.split("## Probe a route that takes POST: a paid MCP tool\n", 1)[1].split("\n## ", 1)[0]
        block = re.search(r"```json\n(.+?)\n```", section, re.S)
        assert block is not None
        call = json.loads(block.group(1))
        self.assertEqual((call["jsonrpc"], call["method"]), ("2.0", "tools/call"))
        self.assertIsInstance(call["params"]["name"], str)
        command = re.search(r"^x402conf-svm probe .+$", section, re.M)
        assert command is not None
        self.assertIn("--method POST --body call.json", command.group(0))
        flags = re.findall(r"--[a-z-]+", command.group(0))
        cli = (ROOT / "ts" / "src" / "cli.ts").read_text(encoding="utf-8")
        for f in flags:
            self.assertIn(f, cli.split("const FLAGS")[0], f"{f} is in the command's help")
        for name in ("resource-method: POST", "resource-body: tests/call.json"):
            self.assertIn(name, section)
        guide = (ROOT / "docs" / "GUIDE.md").read_text(encoding="utf-8")
        self.assertIn("(USING.md#probe-a-route-that-takes-post-a-paid-mcp-tool)", guide)


if __name__ == "__main__":
    unittest.main()
