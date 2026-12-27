"""XC-463: where a seller looks for the way to name his own variable: the help, the pages and the Action. The Action's
step is run as it stands, with a stand-in for the runner's Node that writes down what it was given."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "ts/dist/src/cli.js"


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def step() -> tuple[str, str]:
    """The Action's probe step: what stands before its script, and the script."""
    text = read("action.yml").split("- name: Resource-server checks", 1)[1].split("\n    - name: ", 1)[0]
    head, script = text.split("      run: |\n", 1)
    return head, textwrap.dedent(script)


def given_to_the_probe(**env: str) -> list[str]:
    """The arguments the step hands the probe."""
    with tempfile.TemporaryDirectory() as d:
        node, probe = Path(d, "x402c-node/bin/node"), Path(d, "action-dist/dist/src/probe.mjs")
        for f in (node, probe):
            f.parent.mkdir(parents=True)
        probe.touch()
        node.write_text('#!/bin/sh\nshift\nfor a in "$@"; do printf "%s\\n" "$a"; done > "$SAID"\n')
        node.chmod(0o755)
        head, script = step()
        names = re.findall(r"^        (X402C_\w+):", head, re.M)
        said = Path(d, "said")
        # in an empty folder with a file in it: a name with a star must not become a file's name
        work = Path(d, "work")
        work.mkdir()
        (work / "A_FILE").touch()
        given = {"PATH": os.environ["PATH"], **dict.fromkeys(names, ""), "X402C_DIR": str(work / "out"), "X402C_PORT": "4402",
                 "X402C_NETWORK": "auto", "RUNNER_TEMP": d, "GITHUB_ACTION_PATH": d, "SAID": str(said), **env}
        r = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", script], cwd=work, capture_output=True, text=True, timeout=60,
                           env=given)
        assert r.returncode == 0, r.stderr
        return said.read_text().splitlines()


class Pages(unittest.TestCase):
    def test_the_help_the_pages_and_the_action_say_it(self) -> None:
        node = shutil.which("node")
        assert node and CLI.exists(), "node and ts/dist are needed: cd ts && npm ci && npm run build"
        shown = subprocess.run([node, str(CLI), "--help"], capture_output=True, text=True, timeout=60).stdout
        self.assertRegex(shown, r"(?m)^  --facilitator-env  .*variable")
        self.assertRegex(shown, r"(?m)^  --offers  .*network")
        self.assertIn("[--facilitator-env NAME]...", shown)

        using = read("docs/USING.md")
        title = "## A shop that reads its own variable, or offers a main network\n"
        section = using.split(title, 1)[1].split("\n## ", 1)[0]
        for part in ("--facilitator-env FACILITATOR_URL", "--offers eip155:31337", "`facilitator-env`", "test networks alone",
                     "PATH", "NODE_OPTIONS"):
            self.assertIn(part, section)

        seller = read("docs/site/llms.txt").split("- **Seller.**", 1)[1].split("\n- **", 1)[0]
        self.assertIn("--facilitator-env NAME", seller)
        first = json.loads(read("agent/index.json"))
        self.assertIn("--facilitator-env NAME", json.dumps(first), "the same words stand in the agents' index")

        action = read("action.yml")
        self.assertRegex(action, r"(?m)^  facilitator-env:\n    description: >-\n")
        self.assertIn("X402C_FACILITATOR_ENV: ${{ inputs.facilitator-env }}", action)
        self.assertIn("| `facilitator-env` | empty |", read("docs/GUIDE.md"))
        run = {"X402C_RESOURCE": "http://127.0.0.1:1/paid", "X402C_START": "node server.js"}
        self.assertNotIn("--facilitator-env", given_to_the_probe(**run))
        told = given_to_the_probe(**run, X402C_FACILITATOR_ENV="FACILITATOR_URL  A_*\nPAY_URL")
        names = [told[i + 1] for i, a in enumerate(told) if a == "--facilitator-env"]
        self.assertEqual(names, ["FACILITATOR_URL", "A_*", "PAY_URL"])


if __name__ == "__main__":
    unittest.main()
