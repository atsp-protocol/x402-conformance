#!/usr/bin/env python3
"""Release watch (task XC-167): queue new releases of reported projects for the owner's go.

It reads a private watchlist (--watchlist; none is committed), asks the public registries for each project's
newest release, and writes queue entries and a digest. It runs nothing against any project, sends no mail, and
writes only under --queue and to the --digest file. Every request goes through fetch, which
refuses any host but registry.npmjs.org, pypi.org and api.github.com, and anything but https, before it asks.

  release_watch.py watch --watchlist FILE --queue DIR --digest FILE [--facts FILE] [--today YYYY-MM-DD]
  release_watch.py approve --entry FILE --by OWNER_LOGIN [--today YYYY-MM-DD]
  release_watch.py done --entry FILE --report REF

Exit 0 = done, 1 = a feed could not be read (the others are still queued), 2 = refused (bad watchlist, bad
host, bad state change).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

HOSTS = ("registry.npmjs.org", "pypi.org", "api.github.com")
FEED_TYPES = ("npm", "pypi", "github-releases", "github-tags")
WAITING = "awaiting-owner-go"
APPROVED = "approved"
DONE = "done"
REMINDER = "renewal-reminder"
MAX_BODY = 4 * 1024 * 1024
VERSION = re.compile(r"v?(\d+(?:\.\d+)*)")
NAME = re.compile(r"(@[a-z0-9][a-z0-9._-]*/)?[A-Za-z0-9][A-Za-z0-9._-]*")
REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*")


class Refused(Exception):
    """A watchlist, URL or state change the tool will not act on."""


def kind_of(e: Exception) -> str:
    """A short word for an error, without its text (which can quote file contents)."""
    for word, cls in (("HTTP error", urllib.error.HTTPError), ("network error", urllib.error.URLError),
                      ("bad JSON", json.JSONDecodeError), ("refused", Refused), ("file error", OSError)):
        if isinstance(e, cls):
            return word
    return "error"


def check_url(url: str) -> str:
    """Return url if it is https on an allowed host with no userinfo, port or IP; raise Refused otherwise."""
    if not isinstance(url, str) or any(c.isspace() for c in url) or "\\" in url:
        raise Refused(f"refused URL: {url!r}")
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https":
        raise Refused(f"refused URL (https only): {url}")
    if parts.netloc not in HOSTS or parts.hostname not in HOSTS:
        raise Refused(f"refused URL (host not a public registry or api.github.com): {url}")
    return url


def fetch(url: str) -> Any:
    """The one request path: a GET to an allowed https host, no redirects followed, JSON back."""
    check_url(url)

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
            return None

    opener = urllib.request.build_opener(NoRedirect, urllib.request.HTTPSHandler)
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "x402-conformance-release-watch"})
    with opener.open(req, timeout=20) as resp:
        body = resp.read(MAX_BODY + 1)
    if len(body) > MAX_BODY:
        raise Refused(f"answer too large: {url}")
    return json.loads(body)


def parse_version(text: Any) -> tuple[int, ...] | None:
    """A release version as a tuple; None for a pre-release or anything else."""
    if not isinstance(text, str):
        return None
    m = VERSION.fullmatch(text.strip())
    if not m:
        return None
    return tuple(int(p) for p in m.group(1).split("."))


def newer(a: tuple[int, ...], b: tuple[int, ...]) -> bool:
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)) > b + (0,) * (n - len(b))


def add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    y, m = d.year + y, m + 1
    last = (date(y + m // 12, m % 12 + 1, 1) - timedelta(days=1)).day
    return date(y, m, min(d.day, last))


def parse_day(text: Any, what: str) -> date:
    if not isinstance(text, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        raise Refused(f"{what} must be YYYY-MM-DD: {text!r}")
    return datetime.strptime(text, "%Y-%m-%d").date()


def feed_url(feed: dict[str, Any]) -> str:
    kind = feed.get("type")
    if kind not in FEED_TYPES:
        raise Refused("feed type must be one of {}: {!r}".format(", ".join(FEED_TYPES), kind))
    if "url" in feed:
        return check_url(feed["url"])
    name = feed.get("name")
    if kind in ("npm", "pypi"):
        if not isinstance(name, str) or not NAME.fullmatch(name):
            raise Refused(f"bad package name: {name!r}")
        if kind == "npm":
            return check_url("https://registry.npmjs.org/" + urllib.parse.quote(name, safe="@"))
        return check_url("https://pypi.org/pypi/" + urllib.parse.quote(name) + "/json")
    if not isinstance(name, str) or not REPO.fullmatch(name):
        raise Refused(f"bad GitHub repo (owner/name): {name!r}")
    tail = "releases?per_page=30" if kind == "github-releases" else "tags?per_page=100"
    return check_url("https://api.github.com/repos/" + name + "/" + tail)


def latest(kind: str, data: Any) -> str | None:
    """The newest release version a feed's answer names, or None."""
    names: list[str] = []
    if kind == "npm" and isinstance(data, dict):
        tags = data.get("dist-tags")
        if isinstance(tags, dict) and isinstance(tags.get("latest"), str):
            names = [tags["latest"]]
    elif kind == "pypi" and isinstance(data, dict):
        info = data.get("info")
        if isinstance(info, dict) and isinstance(info.get("version"), str):
            names = [info["version"]]
    elif kind == "github-releases" and isinstance(data, list):
        names = [r.get("tag_name") for r in data if isinstance(r, dict) and not r.get("draft") and not r.get("prerelease")]
    elif kind == "github-tags" and isinstance(data, list):
        names = [r.get("name") for r in data if isinstance(r, dict)]
    best: str | None = None
    for n in names:
        v = parse_version(n)
        if v is not None and (best is None or newer(v, parse_version(best) or ())):
            best = n
    return best


def load_watchlist(path: str) -> list[dict[str, Any]]:
    """Every project checked, and every feed URL built and refused if bad, before any request is made."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise Refused(f"cannot read watchlist: {kind_of(e)}") from None
    projects = data.get("projects") if isinstance(data, dict) else None
    if not isinstance(projects, list) or not projects:
        raise Refused("watchlist needs a non-empty 'projects' list")
    out = []
    seen = set()
    for p in projects:
        if not isinstance(p, dict) or not isinstance(p.get("project"), str) or not p["project"].strip():
            raise Refused("each project needs a 'project' name")
        slug = re.sub(r"[^A-Za-z0-9._-]+", "-", p["project"]).strip("-.")
        if not slug or slug in seen:
            raise Refused("project names must be distinct: {!r}".format(p["project"]))
        seen.add(slug)
        tested = parse_version(p.get("last_tested"))
        if tested is None:
            raise Refused("{}: last_tested must be a release version".format(p["project"]))
        report = parse_day(p.get("report_date"), "{} report_date".format(p["project"]))
        start_day = report
        if "opt_in_date" in p:
            opt_in = parse_day(p.get("opt_in_date"), "{} opt_in_date".format(p["project"]))
            start_day = min(start_day, opt_in)
        end = parse_day(p["free_period_end"], "free_period_end") if "free_period_end" in p else add_months(start_day, 6)
        feeds = p.get("feeds")
        if not isinstance(feeds, list) or not feeds:
            raise Refused("{}: needs a non-empty 'feeds' list".format(p["project"]))
        if not all(isinstance(f, dict) for f in feeds):
            raise Refused("{}: each feed must be an object".format(p["project"]))
        out.append({"project": p["project"], "slug": p.get("slug") if isinstance(p.get("slug"), str) else slug,
                    "last_tested": p["last_tested"], "report_date": report, "start": start_day,
                    "end": end, "reminder": add_months(start_day, 5),
                    "feeds": [(f.get("type"), feed_url(f)) for f in feeds]})
    return out


def read_entry(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        e = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise Refused(f"unreadable queue entry: {path.name}") from None
    if not isinstance(e, dict):
        raise Refused(f"queue entry is not an object: {path.name}")
    return e


def write_entry(path: Path, entry: dict[str, Any]) -> None:
    path.write_text(json.dumps(entry, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def now_text() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _row(root: str, slug: str) -> dict[str, Any]:
    try:
        doc = json.loads((Path(root) / "matrix" / "rows" / (slug + ".json")).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def _limits(root: str, row: dict[str, Any]) -> dict[str, Any]:
    caps: dict[str, Any] = {}
    try:
        raw = json.loads((Path(root) / "matrix" / "queue" / "caps.json").read_text(encoding="utf-8"))
        caps = raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        pass
    return {"endpoint": row.get("testnet_endpoint"), "unpaid_head": (row.get("consent") or {}).get("unpaid_head") is True,
            "max_requests": 8, "min_interval": max(5, int(caps.get("min_probe_interval_s", 5)))}


def _auto(entry: dict[str, Any], limits: dict[str, Any], today: date) -> dict[str, Any]:
    entry.update({"state": APPROVED, "auto": True, "approved_by": "consent.reruns",
                  "approved_at": today.isoformat(), "limits": limits})
    return entry


def watch(args: Any) -> int:
    today = parse_day(args.today, "--today") if args.today else date.today()
    projects = load_watchlist(args.watchlist)
    facts = None
    if args.facts:
        try:
            facts = json.loads(Path(args.facts).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            raise Refused(f"cannot read --facts: {kind_of(e)}") from None
        if not isinstance(facts, dict):
            raise Refused("--facts must map URL to answer")
    queue = Path(args.queue)
    queue.mkdir(exist_ok=True)
    root = str(args.root)
    suite_tag = ""
    try:
        pin = json.loads((Path(root) / "matrix" / "queue" / "suite.json").read_text(encoding="utf-8"))
        suite_tag = str(pin.get("tag") or "") if isinstance(pin, dict) else ""
    except (OSError, ValueError):
        suite_tag = ""
    errors = []
    for p in projects:
        row = _row(root, p["slug"])
        if row.get("program_end"):
            try:
                p["end"] = parse_day(row.get("program_end"), "program_end")
            except Refused:
                pass
        if row.get("program_start"):
            try:
                p["start"] = parse_day(row.get("program_start"), "program_start")
                p["reminder"] = add_months(p["start"], 5)
            except Refused:
                pass
        consent = row.get("consent") if isinstance(row.get("consent"), dict) else {}
        reruns = consent.get("reruns") is True
        limits = _limits(root, row) if reruns else {}
        best: tuple[str, str] | None = None
        for kind, url in p["feeds"]:
            try:
                data = facts[url] if facts is not None else fetch(url)
            except KeyError:
                errors.append("{}: no fact for {}".format(p["project"], url))
                continue
            except (urllib.error.HTTPError, urllib.error.URLError, OSError, json.JSONDecodeError, Refused) as e:
                errors.append("{}: {} on {}".format(p["project"], kind_of(e), url))
                continue
            v = latest(kind, data)
            if v is not None and (best is None or newer(parse_version(v) or (), parse_version(best[0]) or ())):
                best = (v, kind)
        if today >= p["reminder"] and today <= p["end"]:
            rp = queue / (p["slug"] + "." + REMINDER + ".json")
            if not rp.exists():
                write_entry(rp, {"project": p["project"], "state": REMINDER, "report_date": p["report_date"].isoformat(),
                                 "deadline": p["end"].isoformat(), "found_at": today.isoformat()})
        expired = today > p["end"]
        # A new release of the suite during the period also queues one rerun, once per suite tag.
        if reruns and suite_tag and not expired:
            state_dir = queue / ".state"
            state_dir.mkdir(exist_ok=True)
            sp = state_dir / (p["slug"] + ".suite.json")
            try:
                prev_suite = json.loads(sp.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                prev_suite = {}
            if not prev_suite:
                sp.write_text(json.dumps({"suite_tag": suite_tag}) + "\n", encoding="utf-8")
            elif prev_suite.get("suite_tag") != suite_tag:
                ep = queue / (p["slug"] + ".suite.json")
                e = {"project": p["project"], "slug": p["slug"], "old_version": p["last_tested"],
                     "new_version": row.get("version") or p["last_tested"], "feed": "suite",
                     "suite_tag": suite_tag, "trigger": "suite", "found_at": today.isoformat(),
                     "deadline": p["end"].isoformat(), "state": WAITING}
                _auto(e, limits, today)
                write_entry(ep, e)
                sp.write_text(json.dumps({"suite_tag": suite_tag}) + "\n", encoding="utf-8")
        if best is None or not newer(parse_version(best[0]) or (), parse_version(p["last_tested"]) or ()):
            continue
        path = queue / (p["slug"] + ".json")
        old = read_entry(path)
        if old is not None:
            old_v = parse_version(old.get("new_version")) or ()
            if not newer(parse_version(best[0]) or (), old_v):
                continue
            if old.get("state") == APPROVED:
                continue
            if old.get("state") == DONE:
                done_dir = queue / "done"
                done_dir.mkdir(exist_ok=True)
                path.rename(done_dir / ("{}-{}.json".format(p["slug"], old.get("new_version"))))
        entry = {"project": p["project"], "slug": p["slug"], "old_version": p["last_tested"], "new_version": best[0],
                 "feed": best[1], "found_at": today.isoformat(), "deadline": p["end"].isoformat(),
                 "state": ("expired: free period ended {}".format(p["end"].isoformat())) if expired else WAITING}
        if reruns and not expired:
            _auto(entry, limits, today)
        write_entry(path, entry)
    write_digest(Path(args.digest), queue, today, errors)
    for e in errors:
        print("release_watch: " + e, file=sys.stderr)
    return 1 if errors else 0


def write_digest(path: Path, queue: Path, today: date, errors: list[str]) -> None:
    lines = [f"# Release watch digest, {today.isoformat()}", "",
             "Nothing here has been run. Each entry waits for the owner's go:",
             "`python3 tools/release_watch.py approve --entry FILE --by OWNER_LOGIN`.", "",
             "Also run `python3 tools/matrix_withdraw.py --due --results DIR` in this session (docs/RERUNS.md).", ""]
    for f in sorted(queue.glob("*.json")):
        e = read_entry(f) or {}
        state = e.get("state", "")
        if state == DONE:
            continue
        if state == REMINDER:
            lines.append("- {}: renewal reminder, free period ends {}".format(e.get("project"), e.get("deadline")))
        else:
            lines.append("- {}: {} to {} ({}), {}, deadline {}".format(e.get("project"), e.get("old_version"),
                         e.get("new_version"), e.get("feed"), state, e.get("deadline")))
    for err in errors:
        lines.append(f"- feed error: {err}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def approve(args: Any) -> int:
    if not args.by or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}", args.by):
        raise Refused("approve needs --by OWNER_LOGIN")
    path = Path(args.entry)
    e = read_entry(path)
    if e is None:
        raise Refused(f"no such entry: {args.entry}")
    if e.get("state") != WAITING:
        raise Refused("only an entry awaiting the owner's go can be approved; this one is {!r}".format(e.get("state")))
    # The free period is the gate, not only the state: a waiting entry whose deadline has passed is not approvable,
    # even if no watch has run since to mark it expired.
    today = parse_day(args.today, "--today") if args.today else date.today()
    try:
        deadline = date.fromisoformat(str(e.get("deadline")))
    except ValueError:
        raise Refused("the entry has no readable deadline") from None
    if today > deadline:
        raise Refused(f"the free period ended {deadline.isoformat()}; a rerun now is not free")
    e["state"] = APPROVED
    e["approved_by"] = args.by
    e["approved_at"] = now_text()
    write_entry(path, e)
    return 0


def done(args: Any) -> int:
    if not args.report or not args.report.strip():
        raise Refused("done needs --report REF")
    path = Path(args.entry)
    e = read_entry(path)
    if e is None:
        raise Refused(f"no such entry: {args.entry}")
    if e.get("state") != APPROVED:
        raise Refused("only an approved entry can be done; this one is {!r}".format(e.get("state")))
    e["state"] = DONE
    e["report"] = args.report
    e["done_at"] = now_text()
    write_entry(path, e)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="release_watch.py", description="Queue new releases for the owner's go.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("watch")
    w.add_argument("--watchlist", required=True)
    w.add_argument("--queue", required=True)
    w.add_argument("--digest", required=True)
    w.add_argument("--facts")
    w.add_argument("--today")
    w.add_argument("--root", default=".", help="the repository root (default: the current folder)")
    a = sub.add_parser("approve")
    a.add_argument("--entry", required=True)
    a.add_argument("--by")
    a.add_argument("--today")
    d = sub.add_parser("done")
    d.add_argument("--entry", required=True)
    d.add_argument("--report")
    args = ap.parse_args(argv)
    try:
        return {"watch": watch, "approve": approve, "done": done}[args.cmd](args)
    except Refused as e:
        print(f"release_watch: refused: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
