#!/usr/bin/env python3
"""XC-377: read our entries in the registries and directories back: is each live one there, ours, and current?

    python3 tools/registry_live.py --check                     the states are whole (no request)
    python3 tools/registry_live.py [--today YYYY-MM-DD] [--out FILE] [--issue]     read every live entry

registry/live.json gives every entry of registry/directories.json, the MCP registry's record and the packages a state:
  not_submitted   nobody has sent it in: each submission is the owner's word
  submitted       sent in on `since`, and not live yet, or read by a person alone (`note` says why): never fails
  live            `read` says where: one https address on the directory's own `host`, and which `fields` must be ours

One GET for each live entry, to that host and no other, no redirect followed, nobody signed in, nothing sent. An entry
fails when it is gone (404 or 410), names another repository or another name, or shows a version older than the latest
release for more than seven days. An entry that gives no answer, or any other one, is asked once more after a minute; still
nothing is a failure of its own name, "could not be read". What a page of somebody else's shows is quoted, never as Markdown.
The latest release and its day are read from CHANGELOG.md. --issue (the workflow) keeps one GitHub issue, labelled
'registry': a failure opens it or comments on it, a recovery comments and closes it."""
from __future__ import annotations

import argparse
import datetime
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SOURCE, LIVE = "registry/directories.json", "registry/live.json"
ALWAYS = ("mcp-registry", "npm-mcp", "npm-svm", "pypi")   # the MCP registry's record and the package registries
STATES = ("not_submitted", "submitted", "live")
FIELDS = ("repository", "name", "version")
GRACE_DAYS = 7
MAX_BYTES = 4 << 20
LABEL, TITLE = "registry", "A directory entry of ours is gone, not ours or out of date"
Fetch = Callable[[str], tuple[int, bytes]]


class Refused(Exception):
    """A request that may not be sent."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a: Any, **k: Any) -> None:
        return None


def http_get(url: str) -> tuple[int, bytes]:
    req = urllib.request.Request(url, method="GET", headers={"User-Agent": "x402-conformance-registry-live",
                                                             "Accept": "application/json, text/html"})
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=20) as r:
            return int(r.status), r.read(MAX_BYTES)
    except urllib.error.HTTPError as e:
        return int(e.code), b""
    except (urllib.error.URLError, TimeoutError, OSError):
        return 0, b""


def load(root: Path, rel: str) -> dict[str, Any]:
    return dict(json.loads((root / rel).read_text(encoding="utf-8")))


def latest_release(root: Path) -> tuple[str, datetime.date]:
    m = re.search(r"^## (\d+\.\d+\.\d+) \((\d{4}-\d{2}-\d{2})\)", (root / "CHANGELOG.md").read_text(encoding="utf-8"), re.M)
    if not m:
        raise SystemExit("registry_live: CHANGELOG.md names no release")
    return m.group(1), datetime.date.fromisoformat(m.group(2))


def state_problems(root: Path) -> list[str]:
    entries = load(root, LIVE)["entries"]
    out = [f"{name}: no state in {LIVE}" for name in (*load(root, SOURCE)["entries"], *ALWAYS) if name not in entries]
    for name, e in entries.items():
        if e.get("state") not in STATES:
            out.append(f"{name}: its state is not one of {', '.join(STATES)}")
        if e.get("state") == "submitted" and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(e.get("since"))):
            out.append(f"{name}: submitted, and no day")
        if e.get("state") != "live":
            continue
        read = e.get("read") or {}
        try:
            allowed(read)
        except Refused as x:
            out.append(f"{name}: {x}")
        fields = read.get("fields") or {}
        if not {"repository", "name"} <= set(fields) or set(fields) - set(FIELDS):
            out.append(f"{name}: a live entry names where the repository and the name are read, and may name the version")
    return out


def allowed(read: dict[str, Any]) -> str:
    """The address of a live entry, when it is https on the directory's own host."""
    url, host = str(read.get("url") or ""), read.get("host")
    u = urllib.parse.urlsplit(url)
    if u.scheme != "https" or not host or u.netloc != host:
        raise Refused(f"{url or 'no address'} is not https on the directory's own host {host}: nothing is sent")
    return url


def field(kind: str, body: bytes, where: str) -> str | None:
    """A member of a JSON answer by its dotted path; for a page, `where` is a pattern whose first group is the value."""
    text = body.decode("utf-8", "replace")
    if kind == "page":
        m = re.search(where, html.unescape(text))
        return m.group(1) if m else None
    try:
        at: Any = json.loads(text)
        for part in where.split("."):
            at = at[part]
    except (ValueError, KeyError, TypeError):
        return None
    return at if isinstance(at, str) else None


def quoted(shown: str | None) -> str:
    """Somebody else's words in a public issue of ours: one line, at most 80 characters, in a code span, so that nothing in them
    notifies anybody or becomes a link."""
    if shown is None:
        return "nothing"
    line = " ".join(re.sub(r"[`\x00-\x1f\x7f-\x9f\u2028\u2029]", " ", shown).split())
    return f"`{line[:80]}`" if line else "nothing"


def plain(url: str) -> str:
    return re.sub(r"\.git$", "", re.sub(r"^git\+", "", url)).rstrip("/").lower()


def older(shown: str, latest: str) -> bool:
    def key(v: str) -> tuple[int, ...]:
        m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", v.strip())
        return tuple(int(x) for x in m.groups()) if m else (0,)
    return key(shown) < key(latest)


def check(root: Path, fetch: Fetch = http_get, today: datetime.date | None = None,
          wait: Callable[[float], None] = time.sleep) -> dict[str, Any]:
    day = today or datetime.datetime.now(datetime.timezone.utc).date()
    latest, released = latest_release(root)
    ours = load(root, "registry/metadata.json")
    rows: list[dict[str, Any]] = []
    for name, e in load(root, LIVE)["entries"].items():
        if e["state"] != "live":
            rows.append({"entry": name, "result": "waiting" if e["state"] == "submitted" else "not submitted",
                         **{k: e[k] for k in ("since", "note") if k in e}})
            continue
        read = e["read"]
        status, body = fetch(allowed(read))
        if status not in (200, 404, 410):
            wait(60)
            status, body = fetch(allowed(read))
        found = {f: field(read["kind"], body, where) for f, where in read["fields"].items()} if status == 200 else {}
        bad, late = [], None
        if status in (404, 410):
            bad.append(f"gone: {read['url']} answered {status}")
        elif status != 200:
            bad.append(f"could not be read: {read['url']} answered {status or 'nothing'}, twice, a minute apart")
        else:
            if plain(found["repository"] or "") != plain(ours["repository"]):
                bad.append(f"it names the repository {quoted(found['repository'])}, not ours")
            if found["name"] != read.get("ours", ours["name"]):
                bad.append(f"it shows the name {quoted(found['name'])}, not {read.get('ours', ours['name'])}")
            if "version" in found and (not found["version"] or older(found["version"], latest)):
                late = f"it shows version {quoted(found['version'])}; {latest} was released on {released}"
                if (day - released).days > GRACE_DAYS:
                    bad.append(late)
        rows.append({"entry": name, "result": "fail" if bad else "ok", "url": read["url"], **found,
                     **({"problems": bad} if bad else {}), **({"late": late} if late and not bad else {})})
    return {"latest": latest, "released": str(released), "day": str(day), "ok": all(r["result"] != "fail" for r in rows),
            "entries": rows}


def report(run: dict[str, Any]) -> str:
    lines = [f"Read on {run['day']}; the latest release is {run['latest']} of {run['released']}.", ""]
    for r in run["entries"]:
        said = (r.get("late"), r.get("since") and f"since {r['since']}", r.get("note"))
        more = "; ".join(r.get("problems") or [x for x in said if x])
        lines.append(f"- {r['entry']}: {r['result']}" + (f": {more}" if more else ""))
    return "\n".join(lines)


class Issues:
    """The one issue with the label, through GitHub's REST API. The workflow's token writes issues and nothing else."""

    def __init__(self, repo: str, token: str, api: str = "https://api.github.com") -> None:
        self.base, self.token = f"{api}/repos/{repo}", token

    def call(self, method: str, path: str, body: Any = None) -> Any:
        data = None if body is None else json.dumps(body).encode()
        headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json",
                   "Content-Type": "application/json", "User-Agent": "x402-conformance-registry-live"}
        req = urllib.request.Request(self.base + path, method=method, data=data, headers=headers)
        with urllib.request.urlopen(req, timeout=20) as r:   # noqa: S310 - the GitHub API's own address
            return json.loads(r.read() or b"null")

    def record(self, run: dict[str, Any]) -> str:
        found = self.call("GET", f"/issues?state=open&labels={LABEL}&per_page=10") or []
        now = next((i for i in found if "pull_request" not in i), None)
        if not run["ok"]:
            if now:
                self.call("POST", f"/issues/{now['number']}/comments", {"body": report(run)})
                return "commented"
            self.call("POST", "/issues", {"title": TITLE, "labels": [LABEL], "body": report(run)})
            return "opened"
        if now:
            text = "Every live entry is there, ours and current again.\n\n" + report(run)
            self.call("POST", f"/issues/{now['number']}/comments", {"body": text})
            self.call("PATCH", f"/issues/{now['number']}", {"state": "closed"})
            return "closed"
        return "nothing to do"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="our registry and directory entries, read back")
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--check", action="store_true", help="the states are whole; no request is sent")
    ap.add_argument("--today", type=datetime.date.fromisoformat)
    ap.add_argument("--out")
    ap.add_argument("--issue", action="store_true", help="open, comment on or close the one issue")
    a = ap.parse_args(argv)
    bad = state_problems(Path(a.root))
    if bad:
        print("registry_live: " + "; ".join(bad), file=sys.stderr)
        return 1
    if a.check:
        print(f"registry_live: {len(load(Path(a.root), LIVE)['entries'])} entries, each with a state")
        return 0
    run = check(Path(a.root), today=a.today)
    print(report(run))
    if a.issue:
        repo, token = os.environ.get("GITHUB_REPOSITORY", ""), os.environ.get("GITHUB_TOKEN", "")
        if not repo or not token:
            print("registry_live: --issue needs GITHUB_REPOSITORY and GITHUB_TOKEN", file=sys.stderr)
            return 2
        api = os.environ.get("GITHUB_API_URL", "https://api.github.com")
        run["issue"] = Issues(repo, token, api).record(run)
        print(f"issue: {run['issue']}")
    if a.out:
        Path(a.out).write_text(json.dumps(run, indent=1) + "\n", encoding="utf-8")
    return 0 if run["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
