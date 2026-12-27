#!/usr/bin/env python3
"""Pin the suite release that listings are verified against (XC-168): matrix/queue/suite.json, read from git.

    python3 tools/pin_suite.py --tag vX.Y.Z [--today YYYY-MM-DD] [--root DIR]     write the pin from the tag
    python3 tools/pin_suite.py --check [--require-pinned] [--today YYYY-MM-DD] [--root DIR]
    python3 tools/pin_suite.py --rehearse X.Y.Z [--root DIR]                      would the pin after that release be green?

--tag resolves the tag to its commit and writes the tag, that commit, the version in the commit's pyproject.toml
(which must be the tag without its 'v'), the check ids of spec.CATALOG at that commit and the file's description.
It refuses a tag git does not know and a commit without .github/workflows/conformance.yml, the reusable workflow
listings are signed by.

--check reads git and passes on a null pin (tag, commit and version all null), printing 'not pinned'. On a set pin
it fails unless the tag resolves to the commit, .github/workflows/conformance.yml exists at that commit, the version
and the check ids equal that commit's, and, when .github/workflows/acceptance-listing.yml exists, every call it
makes to conformance.yml names the pinned tag. --require-pinned also fails on a null pin.

Accepted releases (XC-210, addendum 7; XC-459). suite.json also lists 'accepted': entries {tag, commit, tag_object,
v1_tag_object, until}, read from git, never from input. The first is the pin (until null); behind it, the newest first,
stands each release pinned before it, accepted until 30 days after the pin that followed it was written: two quick
releases shorten nobody's days. tag_object is the release
tag's annotated tag object (null for a lightweight tag); v1_tag_object is the major tag's (v1) object while that tag
points at the release. A caller at an annotated tag is signed with the tag object's digest, not the commit, so
tools/attestation.py accepts either for that one release. --tag moves the old pin behind the new one, keeps
every other entry with the date it has, and drops one whose until has passed.

The keeping tag (XC-243). When v1 moves to a new release, the v1 tag object it pointed at is referenced by nothing any
more, and a run signed through @v1 before the move would match no accepted entry. So before v1 moves, the release
procedure pushes one more tag name, kept-v1-at-<version v1 is leaving> (kept-v1-at-1.7.1), pointing at that v1 tag
object itself. For an entry whose release v1 no longer points at, --tag reads v1_tag_object from that keeping tag, when
it peels to the entry's commit. --check prints a note naming the keeping tag for an entry without a v1 object; the
note does not fail the check. --check also fails when 'accepted' names a release twice, holds an until more than 30
days away, its first entry is not the pin, a tag does not resolve to its entry's commit, a recorded tag object does not
peel to its entry's commit, a commit has no .github/workflows/conformance.yml, or an until is in the past for --today
(default: today, UTC).

The rehearsal (XC-374). --rehearse makes, in a scratch clone that is removed afterwards, the commit the pin will be: this
tree as the release, tagged there and nowhere else, then the pin written by --tag, the acceptance workflow's calls and the
generated pages, by the commands the real pin uses. In it, it runs every test module that reads the pin and every command
criterion of proofline.json that names the pin file or this tool, both found by reading them. One red ends 1 and is named.
A criterion of a task that is not claimed yet (vv/claims.json) may be red because the task is not done: when it is red
before the pin too, it is named and does not count. This tree, its tags and its pin stay as they are.

Nothing here reaches the network; git is read locally. CI fetches tags (fetch-depth: 0) before --check.
"""
from __future__ import annotations

import ast
import concurrent.futures
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from datetime import date, datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIN = "matrix/queue/suite.json"
WORKFLOW = ".github/workflows/conformance.yml"
ACCEPT = ".github/workflows/acceptance-listing.yml"
REPOSITORY = "atsp-protocol/x402-conformance"
TAG = re.compile(r"^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
CALL = re.compile(r"atsp-protocol/x402-conformance/\.github/workflows/conformance\.yml@([^\s'\"#]+)")
VERSION = re.compile(r'(?m)^version\s*=\s*"([^"]+)"\s*$')
DAY = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
SHA = re.compile(r"^[0-9a-f]{40}$")
GRACE_DAYS = 30
# Written into the pin file with every pin, so it never says less than what is pinned (audit C12, 14 Dec 2026).
DESCRIPTION = ("The suite release that tier-1 runs use and that tier-2 attestations must come from (XC-98): its tag, commit "
               "and version and the check ids of its catalogue, written from git by tools/pin_suite.py --tag. accepted "
               "lists that release and each one before it for 30 days after the pin that followed it. "
               "tools/pin_suite.py --check fails when any of them differs from git.")


class Refused(Exception):
    pass


def git(root: str, *args: str, binary: bool = False) -> bytes | str | None:
    """git's stdout, or None when git fails. stderr is dropped: it can quote a ref that was asked for."""
    p = subprocess.run(["git", "-C", root, *args], capture_output=True)
    if p.returncode != 0:
        return None
    return p.stdout if binary else p.stdout.decode("utf-8", "replace")


def commit_of(root: str, tag: str) -> str | None:
    if not TAG.match(tag):
        return None
    out = git(root, "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}^{{commit}}")
    return str(out).strip() if out else None


def tag_object(root: str, tag: str) -> str | None:
    """The annotated tag object the tag ref points at, or None for a lightweight tag or an unknown tag."""
    out = git(root, "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}")
    obj = str(out).strip() if out else ""
    kind = git(root, "cat-file", "-t", obj) if SHA.match(obj) else None
    return obj if kind is not None and str(kind).strip() == "tag" else None


def peels_to(root: str, obj: str) -> str | None:
    """The commit a tag object (or commit) peels to, or None when the object is not in this clone."""
    if not SHA.match(obj):
        return None
    out = git(root, "rev-parse", "--verify", "--quiet", f"{obj}^{{commit}}")
    return str(out).strip() if out else None


def major_of(tag: str) -> str:
    return tag.split(".")[0]


def keeping_tag(tag: str) -> str:
    """The tag name that keeps the major tag's object for a release after the major tag has moved on (XC-243)."""
    return f"kept-{major_of(tag)}-at-{tag[1:]}"


def entry_from_git(root: str, tag: str, until: str | None) -> dict[str, object]:
    """One accepted entry, read from git: the tag, its commit, its tag object, and the major tag's object while the
    major tag points at the same commit; after it has moved, the object its keeping tag holds, when that peels to the
    release's commit (XC-243)."""
    commit = commit_of(root, tag)
    if not commit:
        raise Refused(f"no tag {tag!r} in this clone (a vX.Y.Z release tag; fetch tags first)")
    major = major_of(tag)
    major_commit = git(root, "rev-parse", "--verify", "--quiet", f"refs/tags/{major}^{{commit}}")
    v1_obj = tag_object(root, major) if major_commit and str(major_commit).strip() == commit else None
    if v1_obj is None:
        kept = tag_object(root, keeping_tag(tag))
        if kept and peels_to(root, kept) == commit:
            v1_obj = kept
    return {"tag": tag, "commit": commit, "tag_object": tag_object(root, tag), "v1_tag_object": v1_obj,
            "until": until}


def today_utc() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def check_accepted(root: str, pin: dict[str, object], today: str) -> None:
    acc = pin.get("accepted")
    if not isinstance(acc, list) or not acc:
        raise Refused(f"{PIN} has no 'accepted' list: write the pin with --tag (XC-210)")
    named = [str(e.get("tag")) for e in acc if isinstance(e, dict)]
    if len(set(named)) != len(named):
        raise Refused(f"{PIN} 'accepted' names a release twice: {', '.join(named)}")
    last = (date.fromisoformat(today) + timedelta(days=GRACE_DAYS)).isoformat()
    first = acc[0]
    if not isinstance(first, dict) or first.get("tag") != pin.get("tag") or first.get("until") is not None:
        raise Refused(f"{PIN} 'accepted' must start with the pin {pin.get('tag')!r}, with until null")
    for e in acc:
        if not isinstance(e, dict) or not isinstance(e.get("tag"), str):
            raise Refused(f"{PIN} has an accepted entry that is not an object with a tag")
        tag = str(e["tag"])
        commit = commit_of(root, tag)
        if not commit or commit != e.get("commit"):
            raise Refused(f"accepted {tag}: the tag does not resolve to the recorded commit")
        if not has_file(root, commit, WORKFLOW):
            raise Refused(f"accepted {tag} ({commit}) has no {WORKFLOW}")
        for key in ("tag_object", "v1_tag_object"):
            obj = e.get(key)
            if obj is None:
                continue
            if not isinstance(obj, str) or not SHA.match(obj):
                raise Refused(f"accepted {tag}: {key} is not a 40-hex object id")
            peeled = peels_to(root, obj)
            if peeled is not None and peeled != commit:
                raise Refused(f"accepted {tag}: {key} {obj} does not peel to the entry's commit {commit}")
            if peeled is None and key == "tag_object":
                raise Refused(f"accepted {tag}: tag_object {obj} is not in this clone")
        if e is not first:
            until = e.get("until")
            if not isinstance(until, str) or not DAY.match(until):
                raise Refused(f"accepted {tag}: the release before the pin needs an until date")
            if until < today:
                raise Refused(f"accepted {tag}: its window ended on {until} (today {today}); write the pin again")
            if until > last:
                raise Refused(f"accepted {tag}: until {until} is more than {GRACE_DAYS} days after {today}")


def has_file(root: str, commit: str, path: str) -> bool:
    return git(root, "cat-file", "-e", f"{commit}:{path}") is not None


def version_at(root: str, commit: str) -> str | None:
    text = git(root, "show", f"{commit}:pyproject.toml")
    m = VERSION.search(str(text)) if text else None
    return m.group(1) if m else None


def checks_at(root: str, commit: str) -> list[str] | None:
    """The check ids of spec.CATALOG at the commit, in catalogue order. The catalogue is built with code, so the
    package at that commit is unpacked into a temporary directory and imported there in an isolated interpreter."""
    raw = git(root, "archive", "--format=tar", commit, "src/x402conf", binary=True)
    if not raw:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        with tarfile.open(fileobj=io.BytesIO(raw)) as tf:  # type: ignore[arg-type]
            for m in tf.getmembers():
                if m.name.startswith("/") or ".." in m.name.split("/") or not (m.isfile() or m.isdir()):
                    return None
            tf.extractall(tmp, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))
        code = ("import json,sys; sys.path.insert(0, sys.argv[1]); from x402conf import spec; "
                "print(json.dumps([str(k) for k in spec.CATALOG]))")
        p = subprocess.run([sys.executable, "-I", "-c", code, os.path.join(tmp, "src")], capture_output=True, cwd=tmp)
    if p.returncode != 0:
        return None
    try:
        ids = json.loads(p.stdout)
    except ValueError:
        return None
    return ids if isinstance(ids, list) and ids and all(isinstance(i, str) for i in ids) else None


def from_git(root: str, tag: str) -> dict[str, object]:
    commit = commit_of(root, tag)
    if not commit:
        raise Refused(f"no tag {tag!r} in this clone (a vX.Y.Z release tag; fetch tags first)")
    if not has_file(root, commit, WORKFLOW):
        raise Refused(f"{tag} ({commit}) has no {WORKFLOW}: listings cannot be signed by that release")
    version = version_at(root, commit)
    if version != tag[1:]:
        raise Refused(f"{tag} carries version {version!r} in pyproject.toml, not {tag[1:]!r}")
    checks = checks_at(root, commit)
    if not checks:
        raise Refused(f"cannot read spec.CATALOG at {tag} ({commit})")
    return {"tag": tag, "commit": commit, "version": version, "checks": checks}


def load_pin(root: str) -> dict[str, object]:
    try:
        with open(os.path.join(root, PIN), encoding="utf-8") as f:
            pin = json.load(f)
    except (OSError, ValueError) as e:
        raise Refused(f"{PIN} is missing or not JSON") from e
    if not isinstance(pin, dict):
        raise Refused(f"{PIN} is not an object")
    return pin


def check(root: str, require: bool, today: str | None = None) -> str:
    pin = load_pin(root)
    keys = ("tag", "commit", "version")
    if all(pin.get(k) is None for k in keys):
        if require:
            raise Refused("not pinned: a suite release must be pinned (XC-169)")
        return "not pinned"
    if not all(isinstance(pin.get(k), str) and pin.get(k) for k in keys):
        raise Refused("the pin is partly set: tag, commit and version are all set or all null")
    if pin.get("repository") != REPOSITORY:
        raise Refused(f"the pin names repository {pin.get('repository')!r}, not {REPOSITORY}")
    tag = str(pin["tag"])
    want = from_git(root, tag)
    for k in ("commit", "version", "checks"):
        if pin.get(k) != want[k]:
            raise Refused(f"{PIN} {k} differs from git at {tag}")
    ap = os.path.join(root, ACCEPT)
    if os.path.isfile(ap):
        with open(ap, encoding="utf-8") as f:
            calls = CALL.findall(f.read())
        if not calls:
            raise Refused(f"{ACCEPT} does not call {REPOSITORY}/{WORKFLOW} at a tag")
        if any(c != tag for c in calls):
            raise Refused(f"{ACCEPT} calls conformance.yml at {sorted(set(calls) - {tag})}, not the pinned {tag}")
    check_accepted(root, pin, today or today_utc())
    notes = []
    for e in pin.get("accepted") or []:  # type: ignore[union-attr]
        if not isinstance(e, dict) or e.get("until") is None:
            continue
        obj = e.get("v1_tag_object")
        if obj is None or peels_to(root, str(obj)) is None:
            why = "has no v1 tag object" if obj is None else f"records v1 tag object {obj}, which is not in this clone"
            notes.append(f"note: accepted {e.get('tag')} {why}: tag {keeping_tag(str(e.get('tag')))} is missing; a run signed "
                         f"through @{major_of(str(e.get('tag')))} at that release is not accepted")
    return "\n".join([f"pinned {tag} at {want['commit']}: {len(want['checks'])} checks"] + notes)  # type: ignore[arg-type]


def kept(root: str, tag: str, until: str) -> dict[str, object]:
    """The entry of an earlier release. One that git can't show here stops the pin: no release loses its days without a word."""
    try:
        return entry_from_git(root, tag, until)
    except Refused as e:
        raise Refused(f"{tag} is accepted until {until} and can't be kept: {e}; nothing was written") from e


def write(root: str, tag: str, today: str | None = None) -> str:
    day = today or today_utc()
    pin = load_pin(root)
    old_tag = pin.get("tag") if isinstance(pin.get("tag"), str) else None
    old = [e for e in (pin.get("accepted") or []) if isinstance(e, dict)]  # type: ignore[union-attr]
    pin.update(from_git(root, tag))
    pin["repository"] = REPOSITORY
    accepted: list[dict[str, object]] = [entry_from_git(root, tag, None)]
    if old_tag and old_tag != tag:
        until = (date.fromisoformat(day) + timedelta(days=GRACE_DAYS)).isoformat()
        accepted.append(kept(root, str(old_tag), until))
    for e in old:   # XC-459: each earlier release keeps the days it was given, however soon the next one comes
        if isinstance(e.get("until"), str) and str(e["until"]) >= day and e.get("tag") not in [a["tag"] for a in accepted]:
            accepted.append(kept(root, str(e["tag"]), str(e["until"])))
    pin["accepted"] = accepted
    pin["description"] = DESCRIPTION
    with open(os.path.join(root, PIN), "w", encoding="utf-8") as f:
        json.dump(pin, f, indent=1)
        f.write("\n")
    return f"pinned {tag} at {pin['commit']}"


# ---------------- the rehearsal of the pin (XC-374) ----------------
NAMES_PIN = re.compile(r"queue['\"]?\s*[/,]\s*['\"]?suite\.json\b|\bpin_suite\b")
AS_NOBODY = ("-c", "user.name=rehearsal", "-c", "user.email=rehearsal@invalid", "-c", "commit.gpgsign=false",
             "-c", "tag.gpgsign=false", "-c", "core.hooksPath=/dev/null")
FOLLOW_PIN = (("tools/matrix_rows.py", "--write"), ("tools/interdeps.py", "--docs", "--fix"))   # what the real pin runs
WORKERS, LIMIT_S = 4, 800


def reads_pin(text: str) -> bool:
    """Python code that names the pin file or this tool. A docstring does not count, and neither does a table that only lists
    the file (a tuple, a list, a set or a dict of names); a suite.json in another folder is another file."""
    tree = ast.parse(text)
    for n in ast.walk(tree):
        if isinstance(n, ast.Tuple | ast.List | ast.Set | ast.Dict):
            for x in ast.iter_child_nodes(n):
                if isinstance(x, ast.Constant):
                    x.value = None
        elif isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant):
            n.value.value = None
    return bool(NAMES_PIN.search(ast.unparse(tree)))


def uses(text: str, tools: set[str]) -> bool:
    """A Python file that imports one of the tools, or names its file or its module in a string."""
    for n in ast.walk(ast.parse(text)):
        named: set[str] = set()
        if isinstance(n, ast.Import):
            named = {a.name for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            named = {str(n.module)}
        elif isinstance(n, ast.Constant) and isinstance(n.value, str):
            named = {n.value, *re.findall(r"\b(\w+)\.py\b", n.value)}
        if named & tools:
            return True
    return False


def pin_modules(root: str) -> list[str]:
    """Every test module that reads the pin: by itself, or through a tool that reads it."""
    def sources(folder: str) -> dict[str, str]:
        out = {}
        for name in sorted(os.listdir(os.path.join(root, folder))):
            if name.endswith(".py"):
                with open(os.path.join(root, folder, name), encoding="utf-8") as f:
                    out[name[:-3]] = f.read()
        return out
    tools = {m for m, text in sources("tools").items() if reads_pin(text)} | {"pin_suite"}
    return [m for m, text in sources("tests").items()
            if m.startswith("test_") and (reads_pin(text) or uses(text, tools))]


def pin_criteria(root: str) -> list[tuple[str, str, bool]]:
    """(id, command, its task is claimed) of every command criterion that names the pin file or this tool, except those that
    start a rehearsal, which would start itself."""
    def load(rel: str) -> dict[str, object]:
        with open(os.path.join(root, rel), encoding="utf-8") as f:
            return dict(json.load(f))
    claimed = set(load("vv/claims.json").get("done") or [])  # type: ignore[call-overload]
    return [(str(c["id"]), str(c["verifier"]["cmd"]), str(t["id"]) in claimed)
            for t in load("proofline.json").get("tasks") or [] for c in t.get("criteria") or []  # type: ignore[attr-defined]
            if (c.get("verifier") or {}).get("type") == "command" and NAMES_PIN.search(str(c["verifier"].get("cmd")))
            and "--rehearse" not in str(c["verifier"]["cmd"])]


def must(scratch: str, *args: str) -> str:
    p = subprocess.run(["git", "-C", scratch, *AS_NOBODY, *args], capture_output=True, text=True)
    if p.returncode != 0:
        raise Refused(f"rehearsal: git {args[0]} failed in the scratch copy: {p.stderr.strip()[-200:]}")
    return p.stdout.strip()


def scratch_pin(root: str, version: str, scratch: str) -> list[str]:
    """The pin commit of the release `version` as this tree stands, in a scratch clone. Returns the files the pin changes."""
    tag = "v" + version
    if not TAG.match(tag):
        raise Refused(f"--rehearse takes a version X.Y.Z, not {version!r}")
    with open(os.path.join(root, "pyproject.toml"), encoding="utf-8") as f:
        m = VERSION.search(f.read())
    if not m or m.group(1) != version:
        raise Refused(f"pyproject.toml says {m.group(1) if m else 'nothing'}, not {version}: rehearse it on its own tree")
    p = subprocess.run(["git", "clone", "-q", "--shared", root, scratch], capture_output=True, text=True)
    if p.returncode != 0:
        raise Refused(f"rehearsal: this tree cannot be cloned: {p.stderr.strip()[-200:]}")
    must(scratch, "checkout", "-q", "-B", "rehearsal", str(git(root, "rev-parse", "HEAD")).strip())
    main = git(root, "rev-parse", "--verify", "--quiet", "refs/remotes/origin/main")
    if main:
        must(scratch, "update-ref", "refs/remotes/origin/main", str(main).strip())
    listed = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    for rel in {x for x in str(listed).split("\0") if x}:
        src, dst = os.path.join(root, rel), os.path.join(scratch, rel)
        if os.path.lexists(dst):
            os.remove(dst)
        if os.path.lexists(src):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst, follow_symlinks=False)
    must(scratch, "add", "-A")
    must(scratch, "commit", "-q", "--allow-empty", "-m", f"rehearsal: {tag} as this tree stands")
    major = major_of(tag)
    old = load_pin(scratch).get("tag")
    held = tag_object(scratch, major)
    moves = isinstance(old, str) and old != tag and major_of(old) == major
    if moves and held and commit_of(scratch, str(old)) == peels_to(scratch, held):   # the keeping tag, as the release makes it
        must(scratch, "update-ref", f"refs/tags/{keeping_tag(str(old))}", held)
    for name in (tag, major):
        must(scratch, "tag", "-f", "-a", name, "-m", f"rehearsal of {name}, in a scratch copy only")
    write(scratch, tag)
    ap = os.path.join(scratch, ACCEPT)
    if os.path.isfile(ap):
        with open(ap, encoding="utf-8") as f:
            text = f.read()
        with open(ap, "w", encoding="utf-8") as f:
            f.write(CALL.sub(lambda c: c.group(0)[:-len(c.group(1))] + tag, text))
    for cmd in FOLLOW_PIN:
        rc, out = ran([sys.executable, *cmd], scratch)
        if rc != 0:
            raise Refused(f"rehearsal: {' '.join(cmd)} fails after the pin: {out[-300:]}")
    must(scratch, "add", "-A")
    must(scratch, "commit", "-q", "--allow-empty", "-m", f"rehearsal: the pin after {tag}")
    return must(scratch, "diff", "--name-only", "HEAD~1", "HEAD").splitlines()


def ran(argv: list[str], cwd: str) -> tuple[int, str]:
    env = {**os.environ, "PYTHONPATH": "src", "PYTHONDONTWRITEBYTECODE": "1"}
    for k in [k for k in env if k.startswith("GIT_")]:
        del env[k]
    try:
        p = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=LIMIT_S)
    except subprocess.TimeoutExpired:
        return 124, f"not finished within {LIMIT_S} s"
    return p.returncode, p.stdout + p.stderr


def rehearse(root: str, version: str) -> tuple[list[str], int]:
    """The lines to print and how many reds count."""
    with tempfile.TemporaryDirectory() as tmp:
        scratch = os.path.join(os.path.realpath(tmp), "pin")
        changed = scratch_pin(root, version, scratch)
        modules, criteria = pin_modules(scratch), pin_criteria(scratch)
        jobs = {f"tests.{m}": [sys.executable, "-m", "unittest", f"tests.{m}"] for m in modules}
        jobs.update({i: ["bash", "-c", cmd] for i, cmd, _ in criteria})
        with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
            got = dict(zip(jobs, pool.map(lambda argv: ran(argv, scratch), jobs.values()), strict=True))
        open_ones = {i for i, _, claimed in criteria if not claimed and got[i][0] != 0}
        if open_ones:
            must(scratch, "checkout", "-q", "-f", "HEAD~1")
        before = {i for i in sorted(open_ones) if ran(jobs[i], scratch)[0] != 0}
    out = [f"the pin after v{version} changes {len(changed)} files: {', '.join(changed)}",
           f"it is read by {len(modules)} test modules and {len(criteria)} criteria: {', '.join(jobs)}"]
    reds = 0
    for name, (rc, text) in got.items():
        if rc == 0:
            continue
        if name in before:
            out.append(f"not counted: {name} is red before the pin too, and its task is not claimed")
            continue
        reds += 1
        failed = re.findall(r"^(?:FAIL|ERROR): (.+)$", text, re.M)
        why = f": {'; '.join(failed)}" if failed else f" (exit {rc}): {text.strip()[-300:]}"
        out.append(f"RED after the pin: {name}{why}")
    out.append(f"{reds} red" if reds else "green: nothing that reads the pin fails after it")
    return out, reds


def main(argv: list[str]) -> int:
    def val(flag: str) -> str | None:
        return argv[argv.index(flag) + 1] if flag in argv and argv.index(flag) + 1 < len(argv) else None

    known = {"--tag", "--check", "--require-pinned", "--root", "--today", "--rehearse"}
    flags = [a for a in argv if a.startswith("-")]
    if any(f not in known for f in flags) or any(argv.count(f) > 1 for f in known):
        print("pin_suite: unknown or repeated option", file=sys.stderr)
        return 2
    root = os.path.abspath(val("--root") or ROOT)
    today = val("--today")
    if "--today" in argv and (not today or not DAY.match(today)):
        print("pin_suite: --today takes a date YYYY-MM-DD", file=sys.stderr)
        return 2
    try:
        if "--rehearse" in argv:
            if {"--tag", "--check", "--require-pinned", "--today"} & set(argv) or not val("--rehearse"):
                print("pin_suite: --rehearse takes a version X.Y.Z, and --root alone beside it", file=sys.stderr)
                return 2
            lines, reds = rehearse(root, str(val("--rehearse")))
            print("\n".join(f"pin_suite: {x}" for x in lines))
            return 1 if reds else 0
        if "--tag" in argv and "--check" not in argv and val("--tag"):
            print(f"pin_suite: {write(root, str(val('--tag')), today)}")
            return 0
        if "--check" in argv and "--tag" not in argv:
            print(f"pin_suite: {check(root, '--require-pinned' in argv, today)}")
            return 0
    except Refused as e:
        print(f"pin_suite: {e}", file=sys.stderr)
        return 1
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
