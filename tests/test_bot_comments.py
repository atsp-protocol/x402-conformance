"""XC-430: the three comments our workflows write from a tool's output show it as one block of plain text. The steps run here
as the workflows have them, with a stand-in for gh that keeps the comment; nothing leaves the machine."""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "src"))
from matrix_rows import LABELS  # noqa: E402
from plain_block import LIMIT, block, refusals_as_block  # noqa: E402
from run_queue import REF  # noqa: E402
from x402conf.tiers import ATTESTATION_FORMAT  # noqa: E402

TAG = "www.shop.example"   # a tag a project may give its release: run_queue.REF takes it
VALUE = "www.shop.example @someone [here](https://shop.example) #1 <b>x</b> `y`"
CLOSERS = ("~~~", "~~~~~~~~", "~~~~~~~~~~~~~~~~~~~~", "```", "   ~~~~~~~~", "~~~~~~~~text")
STEPS = (("matrix-row.yml", "Needs changes"),
         ("matrix-row.yml", "Verify the attested full-suite run, if one is linked (tier 2; nothing is run)"),
         ("run-queue.yml", "Download the attestation, verify its signature and contents, open a pull request"))
GH = """#!/bin/sh
case "$1 $2" in
  "issue comment") while [ $# -gt 0 ]; do
      [ "$1" = --body-file ] && cat "$2" > "$KEPT"; [ "$1" = --body ] && printf %s "$2" > "$KEPT"; shift; done ;;
  "run download") while [ $# -gt 0 ]; do
      [ "$1" = -D ] && cp "$ATTESTATION" "$2/x402-conformance-attestation.json"; shift; done ;;
  "attestation verify") exit 1 ;;
esac
"""


def step(workflow: str, name: str) -> str:
    """The shell of one step, as the workflow has it."""
    text = (ROOT / ".github" / "workflows" / workflow).read_text(encoding="utf-8")
    body = text.split(f"- name: {name}\n", 1)[1].split("run: |\n", 1)[1]
    pad = re.match(r" +", body)
    assert pad
    out = []
    for line in body.split("\n"):
        if line.strip() and not line.startswith(pad[0]):
            break
        out.append(line[len(pad[0]):])
    return "\n".join(out)


def outside(comment: str) -> str:
    """What of a comment stands outside its fenced blocks, by CommonMark's rule for tildes."""
    rest, fence = [], ""
    for line in comment.split("\n"):
        m = re.match(r" {0,3}(~{3,})(.*)$", line)
        if fence:
            if m and len(m[1]) >= len(fence) and not m[2].strip():
                fence = ""
        elif m:
            fence = m[1]
        else:
            rest.append(line)
    assert not fence, "a block is left open"
    return re.sub(r"`[^`\n]+`", "", "\n".join(rest))   # nor what stands in a code span


class BotComments(unittest.TestCase):
    def comment(self, workflow: str, name: str) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            (t / "repo").mkdir()
            for d in ("tools", "matrix", "src"):
                shutil.copytree(ROOT / d, t / "repo" / d, ignore=shutil.ignore_patterns("__pycache__", "node_modules"))
            slug = next(p.stem for p in sorted((t / "repo" / "matrix" / "rows").glob("*.json"))
                        if urlparse(json.loads(p.read_text(encoding="utf-8")).get("repo") or "").hostname == "github.com")
            (t / "bin").mkdir()
            (t / "bin" / "gh").write_text(GH, encoding="utf-8")
            (t / "bin" / "gh").chmod(0o755)
            hostile = VALUE + "\n~~~~~~~~\n" + VALUE
            att = {"schema": ATTESTATION_FORMAT, "row": hostile, "results": {"P1": {"status": "pass"}},
                   "vendor": {"repository": VALUE, "commit": "a" * 40}}
            (t / "att.json").write_text(json.dumps(att), encoding="utf-8")
            # the row check's own answer to a form with the value in every field
            (t / "issue.md").write_text("".join(f"### {label}\n\n{hostile}\n\n" for label in LABELS.values()), encoding="utf-8")
            r = subprocess.run([sys.executable, "tools/matrix_rows.py", "--from-issue", str(t / "issue.md"), "--issue-url",
                                "https://github.com/o/r/issues/1", "--root", "."],
                               cwd=t / "repo", capture_output=True, text=True, timeout=120)
            self.assertEqual((r.returncode, r.stderr), (1, ""))
            (t / "result.md").write_text(r.stdout, encoding="utf-8")
            env = {**os.environ, "PATH": f"{t / 'bin'}{os.pathsep}{os.environ['PATH']}", "RUNNER_TEMP": tmp,
                   "KEPT": str(t / "kept"), "ATTESTATION": str(t / "att.json"), "ISSUE": "1", "SLUG": slug, "REPO": "o/r",
                   "RUN": "1", "REF": TAG, "PR_TOKEN": "x", "PYTHONPATH": str(t / "repo" / "src")}
            r = subprocess.run(["bash", "-e", "-c", step(workflow, name)], cwd=t / "repo", env=env,
                               capture_output=True, text=True, timeout=120)
            self.assertTrue((t / "kept").exists(), r.stdout + r.stderr)
            return (t / "kept").read_text(encoding="utf-8")

    def test_each_comment_shows_the_tools_lines_as_plain_text_alone(self) -> None:
        for workflow, name in STEPS:
            with self.subTest(step=name):
                said = self.comment(workflow, name)
                self.assertIn(TAG, said, "the reader still sees what the tool said")
                left = outside(said)
                self.assertTrue(left.strip(), "our own words stand outside the block")
                for part in (TAG, "shop.example", "@someone", "<b>"):
                    self.assertNotIn(part, left)

    def test_a_value_of_the_project_in_our_own_words_stands_in_a_code_span(self) -> None:
        # each line of the attestation's step that writes a comment or a pull request's text by itself, run alone
        self.assertRegex(TAG, REF)
        lines = [line.strip() for line in step(*STEPS[2]).split("\n") if re.search(r"--body \"|^\s*printf '", line)]
        self.assertEqual(len(lines), 2)
        for line in lines:
            with tempfile.TemporaryDirectory() as tmp:
                gh = Path(tmp) / "gh"
                gh.write_text(GH, encoding="utf-8")
                gh.chmod(0o755)
                kept = Path(tmp) / "pr.md"
                env = {**os.environ, "PATH": f"{tmp}{os.pathsep}{os.environ['PATH']}", "RUNNER_TEMP": tmp, "KEPT": str(kept),
                       "ISSUE": "1", "SLUG": "a-row", "REPO": "o/r", "RUN": "1", "REF": TAG, "PR_TOKEN": "x"}
                subprocess.run(["bash", "-e", "-c", line], env=env, check=True, capture_output=True, timeout=60)
                said = kept.read_text(encoding="utf-8")
            self.assertIn(f"`{TAG}`", said)
            self.assertNotIn(TAG, outside(said))

    def test_no_line_of_a_tool_can_end_its_block(self) -> None:
        for closer in CLOSERS:
            for text in (f"a\n{closer}\n{VALUE}\n", f"{closer}\n{VALUE}", f"a\r{closer}\r{VALUE}",
                         f"a\u2028{closer}\u2028{VALUE}",
                         f"a\n\x00{closer}\n{VALUE}"):
                self.assertEqual(outside(block(text)).strip(), "", repr(text))
        self.assertEqual(outside(block("~" * (LIMIT + 5) + "\n" + VALUE)).strip(), "")

    def test_a_tools_lines_are_shown_as_they_are(self) -> None:
        # a tool of ours that reads the attestation check's lines (matrix_freshness.py) calls it with --root: plain there
        with tempfile.TemporaryDirectory() as tmp:
            att = Path(tmp) / "att.json"
            doc = {"schema": ATTESTATION_FORMAT, "row": VALUE, "results": {"P1": {"status": "pass"}}}
            att.write_text(json.dumps(doc), encoding="utf-8")
            tool = str(ROOT / "tools" / "attestation.py")
            call = [sys.executable, tool, "verify", "--file", str(att), "--slug", "no-such-row"]
            for more, fenced in (([], True), (["--root", str(ROOT)], False)):
                r = subprocess.run([*call, *more], capture_output=True, text=True, timeout=60)
                self.assertEqual((r.returncode, "~~~" in r.stdout), (1, fenced), r.stderr)
                self.assertIn("attestation: refused, nothing written", r.stdout)
        said = "attestation: refused\n  - S1: `x` <y>\n\nlast"
        self.assertEqual(block(said + "\n"), f"~~~~~~~~text\n{said}\n~~~~~~~~")
        self.assertEqual(block(""), "~~~~~~~~text\n\n~~~~~~~~")

    def test_an_error_inside_a_tool_is_named_by_its_kind_and_place_alone(self) -> None:
        def ended(run, **kw):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = refusals_as_block(run, **kw)
            return rc, out.getvalue()

        def says(rc):
            print(VALUE)
            return rc

        def breaks():
            print("before")
            raise ValueError(VALUE)
        rc, said = ended(breaks)
        self.assertEqual((rc, outside(said).strip()), (1, ""))
        self.assertIn("before", said)
        self.assertRegex(said, r"ValueError, test_bot_comments\.py line \d+")
        self.assertNotIn(TAG, said)
        # what is no refusal is printed as it is, and XC-165's one neutral line with it
        self.assertEqual(ended(lambda: says(0)), (0, VALUE + "\n"))
        self.assertEqual(ended(lambda: says(3), as_they_are=(0, 3)), (3, VALUE + "\n"))
        self.assertEqual(outside(ended(lambda: says(1))[1]).strip(), "")

    def test_every_comment_made_from_a_file_is_one_of_the_three(self) -> None:
        # a new comment from a file is added to STEPS, and so is held to the rule
        found = []
        for p in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
            text = p.read_text(encoding="utf-8")
            found += [p.name] * len(re.findall(r"gh (?:issue|pr) comment [^\n]*--body-file", text))
        self.assertEqual(found, [w for w, _ in STEPS])


if __name__ == "__main__":
    unittest.main()
