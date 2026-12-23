#!/usr/bin/env python3
"""XC-390: reviews of a check by somebody outside the project: where one is recorded, and an honest count.

    python3 tools/reviews.py --check             every review file meets the rule; reads the tree alone, opens no connection
    python3 tools/reviews.py --docs [--check]    write (or check) docs/REVIEWS.md, docs/site/reviews.json, the line on the
                                                 site's front page and the disagreements in docs/FALSE-POSITIVES.md
    python3 tools/reviews.py --snapshot          ask GitHub about every pull request a review names: who opened it, and whether
                                                 it brought this very file; write reviews/pulls.json, or stop and say why not

A review is reviews/<check id>/<reviewer login>.json:
    check, login, name, profile, affiliation, commit (40 hex, the one they read), date, verdict, reason, and
    pull_request (its number)
verdict: agrees              with the reading of the specification
         disagrees           `reason` says why
         agrees-not-class    with the behaviour, and not with the class of the check
It enters the repository through a pull request opened by the reviewer's own account: who opened it is what GitHub knows,
not what a commit says of its author, and so is which files it brought. reviews/pulls.json holds both, with the git hash of
each file as it came: a review that somebody changed later, or that names a pull request which did not bring it, is refused.
The maintainer writes that file with --snapshot before a merge; one that a pull request brings along is asked again and
stops the tool where it says anything else. No review is written, edited or counted for anybody. The count is of checks, and it
is never rounded."""
from __future__ import annotations

import argparse
import datetime
import hashlib
import html
import importlib
import json
import re
import sys
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
REPO = "atsp-protocol/x402-conformance"
VERDICTS = {"agrees": "agrees with the reading of the specification", "disagrees": "disagrees",
            "agrees-not-class": "agrees with the behaviour and not with the class"}
MEMBERS = ("check", "login", "name", "profile", "affiliation", "commit", "date", "verdict", "reason", "pull_request")
LOGIN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?")
PULLS, PAGE, DATA = "reviews/pulls.json", "docs/REVIEWS.md", "docs/site/reviews.json"
FRONT, REGISTER = "docs/site/index.html", "docs/FALSE-POSITIVES.md"
BEGIN, END = "<!-- outside reviews, written by tools/reviews.py -->", "<!-- end outside reviews -->"
Review = dict[str, Any]
Pull = dict[str, Any]   # login, and files: each review file it brought, with its git blob hash


def text(root: Path, rel: str) -> str:
    file = root / rel
    return file.read_text(encoding="utf-8") if file.is_file() else ""


def catalogue(root: Path) -> dict[str, Any]:
    sys.path.insert(0, str(root / "src"))
    return dict(importlib.import_module("x402conf.spec").CATALOG)


def maintainers(root: Path) -> set[str]:
    """The GitHub names in the Maintainers section of GOVERNANCE.md, written there as (GitHub: `name`)."""
    m = re.search(r"(?ms)^## Maintainers\n(.*?)^## ", text(root, "GOVERNANCE.md"))
    names = {x.lower() for x in re.findall(r"\(GitHub: `([^`]+)`\)", m.group(1) if m else "")}
    if not names:
        raise SystemExit("reviews: GOVERNANCE.md names no maintainer's GitHub account")
    return names


def files(root: Path) -> list[Path]:
    return sorted((root / "reviews").glob("*/*.json"))


def blob(path: Path) -> str:
    """The hash git and GitHub give a file with these bytes."""
    body = path.read_bytes()
    return hashlib.sha1(b"blob %d\0" % len(body) + body).hexdigest()   # noqa: S324 - git's own name for the file


def came_wrong(at: str, login: str, now: str, number: int, pull: Pull) -> list[str]:
    """What GitHub says of the pull request against what the review says of itself."""
    if pull["login"] != login:   # GitHub's own spelling, exactly: one person is one name
        return [f"pull request {number} was opened by {pull['login']}, not by {login}"]
    if at not in pull["files"]:
        return [f"pull request {number} did not bring this file"]
    if pull["files"][at] != now:
        return [f"it is not the file that pull request {number} brought: somebody has changed it since"]
    return []


def problems_of(path: Path, checks: dict[str, Any], own: set[str], pulls: dict[str, Pull]) -> tuple[list[str], Review]:
    at = f"reviews/{path.parent.name}/{path.name}"
    try:
        r = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return [f"{at}: not JSON"], {}
    if not isinstance(r, dict) or set(r) - set(MEMBERS) or set(MEMBERS) - {"reason"} - set(r):
        return [f"{at}: its members are {', '.join(MEMBERS)}, and only the reason may be left out"], {}
    out = []
    words = [r[k] for k in MEMBERS if k in r and k != "pull_request"]
    if not all(isinstance(v, str) and v.strip() and len(v) <= 1000 and v.isprintable() and "`" not in v for v in words):
        out.append("each member is text of one line, at most 1000 characters, without a backtick")
        return [f"{at}: {x}" for x in out], {}
    login = r["login"]
    if r["check"] != path.parent.name or login != path.stem or not LOGIN.fullmatch(login):
        out.append("its folder is not its check, or its name is not the reviewer's login")
    if r["check"] not in checks:
        out.append(f"there is no check {r['check']}")
    if login.lower() in own:
        out.append(f"{login} is a maintainer of this project, and a review comes from outside it")
    if r["verdict"] not in VERDICTS:
        out.append(f"the verdict is one of {', '.join(VERDICTS)}")
    if r["verdict"] == "disagrees" and not r.get("reason"):
        out.append("a review that disagrees says why")
    if not re.fullmatch(r"[0-9a-f]{40}", r["commit"]):
        out.append("the commit is the 40 hex digits of the one that was read")
    if not re.match(r"https://", r["profile"]):
        out.append("the profile is an https address")
    try:
        datetime.date.fromisoformat(r["date"])
    except ValueError:
        out.append("the date is YYYY-MM-DD")
    number = r["pull_request"]
    if not isinstance(number, int) or isinstance(number, bool) or number < 1:
        out.append("pull_request is the number of the pull request that brought the review")
    elif str(number) not in pulls:
        out.append(f"nobody has read yet who opened pull request {number}: run python3 tools/reviews.py --snapshot")
    else:
        out += came_wrong(at, login, blob(path), number, pulls[str(number)])
    return [f"{at}: {x}" for x in out], r


def load(root: Path) -> tuple[list[str], list[Review]]:
    checks, own = catalogue(root), maintainers(root)
    pulls = json.loads(text(root, PULLS) or "{}")
    bad: list[str] = []
    good: list[Review] = []
    for path in files(root):
        found, review = problems_of(path, checks, own, pulls)
        bad += found
        if not found:
            good.append(review)
    return bad, good


def github(path: str) -> Any:
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/pulls/{path}",
                                 headers={"Accept": "application/vnd.github+json", "User-Agent": "x402-conformance-reviews"})
    with urllib.request.urlopen(req, timeout=20) as r:   # noqa: S310 - GitHub's own API, unauthenticated
        return json.loads(r.read())


def asked_of_github(number: int) -> Pull:
    """Who opened the pull request, and the files under reviews/ that it leaves behind."""
    user = github(str(number)).get("user")
    if not user:
        raise ValueError("GitHub names no account for it any more")
    files: dict[str, str] = {}
    for page_no in range(1, 31):   # GitHub lists at most 3,000 files, 100 a page
        rows = github(f"{number}/files?per_page=100&page={page_no}")
        files.update({f["filename"]: f["sha"] for f in rows
                      if f["filename"].startswith("reviews/") and f["status"] != "removed"})
        if len(rows) < 100:
            break
    return {"login": str(user["login"]), "files": files}


def snapshot(root: Path, ask: Callable[[int], Pull] = asked_of_github) -> tuple[list[str], int]:
    """Asks about every named pull request, once each in a run, whatever the file says already. It writes when all is right."""
    known: dict[str, Pull] = json.loads(text(root, PULLS) or "{}")
    fresh: dict[str, Pull] = {}
    bad = []
    for path in files(root):
        at, review = f"reviews/{path.parent.name}/{path.name}", json.loads(path.read_text(encoding="utf-8"))
        number = review.get("pull_request")
        if not isinstance(number, int) or isinstance(number, bool):
            bad.append(f"{at}: names no pull request")
            continue
        key = str(number)
        if key not in fresh:
            try:
                fresh[key] = ask(number)
            except (OSError, ValueError, KeyError) as e:
                bad.append(f"pull request {number}: GitHub gave no answer to go by ({e})")
                fresh[key] = {"login": "", "files": {}}
                continue
            if key in known and known[key] != fresh[key]:
                bad.append(f"pull request {number}: {PULLS} says something else than GitHub does: {known[key]}, {fresh[key]}")
        if fresh[key]["login"]:
            bad += [f"{at}: {x}" for x in came_wrong(at, str(review.get("login")), blob(path), number, fresh[key])]
    if not bad:
        ordered = dict(sorted(fresh.items(), key=lambda kv: int(kv[0])))
        (root / PULLS).write_text(json.dumps(ordered, indent=1) + "\n", encoding="utf-8")
    return bad, len(fresh)


def total(checks: dict[str, Any], reviews: list[Review]) -> str:
    seen = {r["check"] for r in reviews}
    return f"{len(seen)} of {len(checks)}"


def quoted(words: str) -> str:
    """A reviewer's own words on our page: in a code span, so that they stay words. problems_of lets no backtick in."""
    return "`" + words.replace("|", "\\|") + "`"


def pull(r: Review) -> str:
    return f"[{r['pull_request']}](https://github.com/{REPO}/pull/{r['pull_request']})"


def page(checks: dict[str, Any], reviews: list[Review]) -> str:
    rows = []
    for check in checks:
        mine = [r for r in reviews if r["check"] == check]
        said = "; ".join(f"[{r['login']}](https://github.com/{r['login']}): {VERDICTS[r['verdict']]}" for r in mine)
        rows.append(f"| {check} | {len(mine)} | {said or 'no outside review'} |")
    each = "\n".join(
        f"- **{r['check']}**, [{r['login']}](https://github.com/{r['login']}), {quoted(r['name'])}, "
        f"{quoted(r['affiliation'])}, {r['date']}, read at `{r['commit'][:8]}`, pull request {pull(r)}: "
        f"{VERDICTS[r['verdict']]}" + (f": {quoted(r['reason'])}" if r.get("reason") else "") for r in reviews)
    return f"""# Reviews from outside the project

Written by `python3 tools/reviews.py --docs` from the files under `reviews/`; don't edit it by hand.

**{total(checks, reviews)} checks have a review by somebody outside the project.** A review says whether its author agrees
with how this suite reads the specification for one check. It is no endorsement of the suite, and a check without one says so
here. [GOVERNANCE.md](../GOVERNANCE.md#outside-reviews) says how to become a reviewer. A disagreement stays on this page and has
a row in the [false-positive register](FALSE-POSITIVES.md#disagreements-from-outside-reviews).

## The reviews

{each or 'None yet.'}

## By check

| check | outside reviews | what they say |
|---|---|---|
{chr(10).join(rows)}
"""


def data(checks: dict[str, Any], reviews: list[Review]) -> str:
    each = {c: {"reviews": len(mine), "verdicts": {v: n for v in VERDICTS if (n := sum(r["verdict"] == v for r in mine))}}
            for c in checks for mine in [[r for r in reviews if r["check"] == c]]}
    doc = {"reviewed": len({r["check"] for r in reviews}), "checks": len(checks), "by_check": each}
    return json.dumps(doc, indent=1) + "\n"


def front(checks: dict[str, Any], reviews: list[Review]) -> str:
    against = sum(r["verdict"] == "disagrees" for r in reviews)
    more = f"; {against} of the reviews {'disagrees' if against == 1 else 'disagree'}" if against else ""
    return (f'<p class="note">{html.escape(total(checks, reviews))} checks have a review by somebody outside the project{more} '
            f'(<a href="https://github.com/{REPO}/blob/main/{PAGE}">the reviews, check by check</a>, <a href="reviews.json">as '
            "JSON</a>).</p>")


def register(reviews: list[Review], above: str) -> str:
    """A row for each disagreement: open until the register's own table, above this block, has a row with its pull request."""
    rows = [f"| {pull(r)} | {r['check']} | [{r['login']}](https://github.com/{r['login']}) | {quoted(r['reason'])} | "
            f"{'decided: its row is above' if pull(r) in above else 'open'} |"
            for r in reviews if r["verdict"] == "disagrees"]
    if not rows:
        return "No outside review has disagreed so far."
    return "| pull request | check | reviewer | reason | outcome |\n|---|---|---|---|---|\n" + "\n".join(rows)


def between(page_text: str, rel: str, block: str) -> str:
    a, b = page_text.find(BEGIN), page_text.find(END)
    if a < 0 or b < a:
        raise SystemExit(f"reviews: {rel} has no place for the outside reviews: it needs the two marker comments")
    return page_text[:a] + BEGIN + "\n" + block + "\n" + page_text[b:]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="reviews of a check from outside the project")
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--docs", action="store_true")
    ap.add_argument("--snapshot", action="store_true")
    a = ap.parse_args(argv)
    root = Path(a.root).resolve()
    if a.snapshot:
        bad, asked = snapshot(root)
        for x in bad:
            print(f"reviews: {x}", file=sys.stderr)
        print(f"reviews: asked GitHub about {asked} pull request(s); {PULLS} is {'NOT written' if bad else 'written'}")
        return 1 if bad else 0
    if not a.check and not a.docs:
        ap.print_usage()
        return 2
    bad, reviews = load(root)
    checks = catalogue(root)
    if not bad and a.docs:
        want = {PAGE: page(checks, reviews), DATA: data(checks, reviews),
                FRONT: between(text(root, FRONT), FRONT, front(checks, reviews)),
                REGISTER: between(kept := text(root, REGISTER), REGISTER, register(reviews, kept.split(BEGIN)[0]))}
        stale = [rel for rel, body in want.items() if text(root, rel) != body]
        if a.check:
            bad = [f"{rel} is not what the review files say: run python3 tools/reviews.py --docs" for rel in stale]
        else:
            for rel in stale:
                (root / rel).write_text(want[rel], encoding="utf-8")
    if bad:
        print("\n".join(f"reviews: {x}" for x in bad), file=sys.stderr)
        return 1
    print(f"reviews: {len(reviews)} review(s); {total(checks, reviews)} checks have one")
    return 0


if __name__ == "__main__":
    sys.exit(main())
