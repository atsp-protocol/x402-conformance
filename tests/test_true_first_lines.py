"""The first line of the Node command's help, and the heading of the site's table of safety checks, say what is there. A walk
read 'resource-server checks R0-R11, R14 and R20' above a command that grades many more, and 'F1 to F23 ... in your resource
server' above a probe that reports R numbers."""
from __future__ import annotations

import os
import re
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(rel: str) -> str:
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


class FirstLines(unittest.TestCase):
    def test_the_helps_first_line_names_no_narrower_set_than_the_command_grades(self) -> None:
        cli = read("ts/src/cli.ts")
        m = re.search(r"const USAGE = `(.*?)\n\nusage:", cli, re.S)
        assert m is not None
        top = " ".join(m.group(1).split())
        self.assertNotRegex(top, r"\b[RCFPSXUBWGD]\d+[a-z]?\b", "it names no check: --list-checks prints them")
        self.assertIn("--list-checks", top)
        runs = re.search(r"const RUNS: Record<string, string> = \{(.*?)\n\};", cli, re.S)
        assert runs is not None
        commands = re.findall(r"^\s+([a-z0-9]+): \"", runs.group(1), re.M)
        self.assertGreaterEqual(len(commands), 8)
        for word in ("sellers", "buyers", "paid tools", "probe", "resource", "live", "client", "mcp"):
            self.assertIn(word, top)
        self.assertTrue({"probe", "resource", "live", "client", "mcp"} <= set(commands), commands)

    def test_the_sites_heading_says_who_is_asked_and_under_which_numbers(self) -> None:
        page = read("docs/site/index.html")
        self.assertNotIn("Safety: against doubles, on devnet and in your resource server", page)
        head = re.search(r"<em>Safety\.(.*?)</em>", page)
        assert head is not None
        for part in ("F1 to F24 ask a facilitator", "In your resource server the probe asks the same faults",
                     "reports them under R numbers", "the row R0-R10 below"):
            self.assertIn(part, head.group(1))
        self.assertIn("<tr><td>R0-R10</td>", page[head.end():], "and that row is below it")

    def test_the_python_helps_usage_line_names_every_command_the_parser_holds(self) -> None:
        # it named eight of twelve: the list was written by hand. Now it is made from the parser, and held equal to it here.
        env = {**os.environ, "PYTHONPATH": os.path.join(ROOT, "src")}
        whole = [sys.executable, "-m", "x402conf", "--help"]
        said = subprocess.run(whole, env=env, capture_output=True, text=True).stdout
        usage = " ".join(said.split("\n\n", 1)[0].split())
        named = re.search(r"\{([a-z0-9,-]+)\}", usage)
        assert named is not None, usage
        in_usage = named.group(1).split(",")
        listed = re.findall(r"^    ([a-z][a-z0-9-]+) ", said, re.M)
        self.assertEqual(sorted(in_usage), sorted(set(listed)), "the usage line and the list of commands below it")
        self.assertGreaterEqual(len(in_usage), 12)
        for command in ("facilitator", "ci-file", "watch", "evidence", "resource", "live"):
            self.assertIn(command, in_usage)
            help_of = [sys.executable, "-m", "x402conf", command, "--help"]
            code = subprocess.run(help_of, env=env, capture_output=True).returncode
            self.assertEqual(code, 0, f"{command} is a command of this parser")


if __name__ == "__main__":
    unittest.main()
