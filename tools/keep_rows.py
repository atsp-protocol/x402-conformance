#!/usr/bin/env python3
"""XC-427: open matrix rows stay mergeable, and a row check that breaks off is said in its issue.

    python3 tools/keep_rows.py keep    after a push to main: bring the open row branches that conflict with it up to date
    python3 tools/keep_rows.py say     after a failed run of matrix-row.yml (RUN_ID, RUN_TITLE, RUN_URL): one line in its issue

.github/workflows/matrix-row-keep.yml runs both, from a checkout of main, with the workflow's own token (gh, git). Neither
merges, approves or labels anything, and neither asks anybody's endpoint.

keep: only a branch matrix-row/issue-N of this repository with an open pull request and an open issue, and only when main
can't be merged into it. A branch that merges cleanly gets no commit: a row that waits to be listed by itself is listed 24
hours after its label at an unchanged head (XC-168), and a commit would start that clock again. Where README.md and
docs/MATRIX.md alone conflict, both are taken from main, the row stays the project's own, and main's tools/matrix_rows.py
writes the generated blocks anew: one merge commit, pushed without force. Any other conflict is left alone and named. The
workflow's token starts no CI by such a push, so the summary names each branch it changed.

say: the run's log holds the author's text and is not read. The issue is the open one with the label matrix-row whose title
is the run's title, and only when there is exactly one. A run whose one failed step is 'Needs changes' has answered in the
issue itself and gets no line; that is read from the names of its steps. Where they can't be read, the line is written."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BRANCH = re.compile(r"matrix-row/issue-([1-9]\d{0,9})")
TABLES = {"README.md", "docs/MATRIX.md"}
LABEL, ANSWERED = "matrix-row", "Needs changes"
WHO = ("-c", "user.name=mgillr", "-c", "user.email=36207807+mgillr@users.noreply.github.com")   # as matrix-row.yml commits
START = "Its checks have not started: a maintainer starts them by closing and reopening the pull request."
BY_HAND = ("Merge main into the branch, take main's side of every generated file, run `python3 tools/matrix_rows.py --write` "
           "and commit.")
Gh = Callable[..., str]


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


def git(where: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(where), *args], check=check, capture_output=True, text=True)


def open_rows(ask: Gh) -> list[tuple[str, int]]:
    """(branch, pull request) of each open row whose issue is open, by the names this repository gives them."""
    rows = []
    want = "number,headRefName,isCrossRepository"
    for p in json.loads(ask("pr", "list", "--state", "open", "--limit", "1000", "--json", want)):
        m = BRANCH.fullmatch(p["headRefName"])
        if m and not p["isCrossRepository"] and json.loads(ask("issue", "view", m[1], "--json", "state"))["state"] == "OPEN":
            rows.append((p["headRefName"], int(p["number"])))
    return rows


def bring_up(branch: str, main: Path, tree: Path) -> str | None:
    """Merge main into one branch in a worktree of its own. What was done, for the summary; None when nothing had to be."""
    git(main, "fetch", "-q", "origin", f"+refs/heads/{branch}:refs/remotes/origin/{branch}")
    git(main, "worktree", "add", "-q", "--detach", str(tree), f"origin/{branch}")
    try:
        head = git(main, "rev-parse", "HEAD").stdout.strip()
        merged = git(tree, *WHO, "merge", "--no-commit", "--no-ff", head, check=False)
        if merged.returncode == 0:
            return None
        conflicts = set(git(tree, "diff", "--name-only", "--diff-filter=U").stdout.split("\n")) - {""}
        if not conflicts:
            return "left alone: main could not be merged into it"
        if conflicts - TABLES:
            return ("left alone, a person has to look: conflict in " + ", ".join(f"`{f}`" for f in sorted(conflicts - TABLES))
                    + f". {BY_HAND}")
        git(tree, "checkout", "--theirs", "--", *sorted(conflicts))
        made = subprocess.run([sys.executable, str(main / "tools" / "matrix_rows.py"), "--write", "--root", str(tree)],
                              capture_output=True, text=True)
        if made.returncode:
            return "left alone: the tables could not be written anew"
        git(tree, "add", "-A", "--", "README.md", "docs")   # all the writer writes, docs/ADOPTION.md too
        git(tree, *WHO, "commit", "-q", "-m", "Bring the row up to date with main: the generated tables are written anew")
        if git(tree, "push", "-q", "origin", f"HEAD:refs/heads/{branch}", check=False).returncode:
            return "not changed: the branch moved meanwhile, or the push was refused"
        return f"brought up to date with main. {START}"
    finally:
        git(main, "worktree", "remove", "--force", str(tree), check=False)


def keep(ask: Gh = gh, main: Path = ROOT) -> list[str]:
    said = []
    for branch, number in open_rows(ask):
        with tempfile.TemporaryDirectory() as d:
            try:
                done = bring_up(branch, main, Path(d) / "tree")
            except subprocess.CalledProcessError as e:   # the next branch still gets its turn
                done = f"left alone: git ended with {e.returncode}"
        if done:
            said.append(f"- `{branch}`, #{number}: {done}")
    return said or ["No open row had a conflict with main. No branch was changed."]


def say(ask: Gh, run: str, title: str, url: str) -> list[str]:
    if not re.fullmatch(r"\d{1,20}", run) or not re.fullmatch(r"https://github\.com/[\w.-]+/[\w.-]+/actions/runs/\d+", url):
        return ["No line was written: the run's number or address is not one."]
    try:
        jobs = json.loads(ask("run", "view", run, "--json", "jobs"))["jobs"]
        failed = [s["name"] for j in jobs for s in j["steps"] if s["conclusion"] == "failure"]
    except (subprocess.CalledProcessError, KeyError, TypeError, ValueError):
        failed = []
    if failed == [ANSWERED]:
        return [f"Run {run}: the form needs changes, and the run said so in the issue. No line was written."]
    listed = json.loads(ask("issue", "list", "--state", "open", "--label", LABEL, "--limit", "1000", "--json", "number,title"))
    same = [int(i["number"]) for i in listed if i["title"] == title]
    if len(same) != 1:
        return [f"Run {run} failed, and {len(same) or 'no'} open issues have its title. No line was written: "
                "a maintainer looks for the row."]
    mark = f"<!-- matrix-row run {run} -->"
    issue = str(same[0])
    if any(mark in c["body"] for c in json.loads(ask("issue", "view", issue, "--json", "comments"))["comments"]):
        return [f"Run {run} is already named in #{issue}."]
    ask("issue", "comment", issue, "--body", "This row could not be checked. The fault is on our side, not in your form, and a "
        f"maintainer looks at it. You don't have to do anything: [the run]({url}).\n{mark}")
    return [f"Run {run} failed: one line was written in #{issue}."]


def main(argv: list[str]) -> int:
    if argv == ["keep"]:
        lines = keep()
    elif argv == ["say"]:
        lines = say(gh, os.environ["RUN_ID"], os.environ["RUN_TITLE"], os.environ["RUN_URL"])
    else:
        print("usage: keep_rows.py keep|say", file=sys.stderr)
        return 2
    print("\n".join(lines))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
