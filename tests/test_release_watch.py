"""Tests for tools/release_watch.py (task XC-167).

Every name here is a demo or example name: no real project appears in the suite. The whole module runs with
urllib.request.urlopen and OpenerDirector.open patched to record each URL and the frame it came from, and with
socket.create_connection and socket.socket.connect made to raise, so a request made anywhere but through fetch
cannot reach the network and is caught by tearDownModule.
"""
import contextlib
import importlib.util
import inspect
import io
import json
import os
import shutil
import socket
import sys
import tempfile
import unittest
import urllib.parse
import urllib.request
import urllib.response
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "release_watch.py")
ALLOWED = ("registry.npmjs.org", "pypi.org", "api.github.com")


def load(path, name="release_watch"):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rw = load(TOOL)

NPM = "https://registry.npmjs.org/demo-pkg"
PYPI = "https://pypi.org/pypi/demo-py/json"
GHR = "https://api.github.com/repos/example-org/demo-rel/releases?per_page=30"
GHT = "https://api.github.com/repos/example-org/demo-tag/tags?per_page=100"

# ---- request recording (whole module) ----
ALL_REQUESTS = []          # (url, came_from_fetch) for every request in every test
CURRENT = [ALL_REQUESTS]   # where the recorder writes; a planted-bypass test swaps in its own list
RESPONSES = {}             # url -> JSON answer for the patched opener
_saved = {}


def _from_fetch():
    for fr in inspect.stack():
        if fr.function == "fetch" and os.path.basename(fr.filename) == "release_watch.py":
            return True
    return False


class _Resp:
    def __init__(self, body):
        self.body = body

    def read(self, n=-1):
        return self.body if n is None or n < 0 else self.body[:n]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _answer(url):
    CURRENT[0].append((url, _from_fetch()))
    if url not in RESPONSES:
        raise OSError("no planted answer for " + url)
    return _Resp(json.dumps(RESPONSES[url]).encode())


def _urlopen(url, *a, **k):
    return _answer(getattr(url, "full_url", url))


def _opener_open(self, url, *a, **k):
    return _answer(getattr(url, "full_url", url))


def _no_net(*a, **k):
    raise OSError("network is closed in this test module")


def setUpModule():
    _saved["urlopen"] = urllib.request.urlopen
    _saved["open"] = urllib.request.OpenerDirector.open
    _saved["cc"] = socket.create_connection
    _saved["connect"] = socket.socket.connect
    urllib.request.urlopen = _urlopen
    urllib.request.OpenerDirector.open = _opener_open
    socket.create_connection = _no_net
    socket.socket.connect = _no_net


def bad_requests(recorded):
    out = []
    for url, via_fetch in recorded:
        parts = urllib.parse.urlsplit(url)
        if parts.scheme != "https" or parts.netloc not in ALLOWED or not via_fetch:
            out.append(url)
    return out


def tearDownModule():
    urllib.request.urlopen = _saved["urlopen"]
    urllib.request.OpenerDirector.open = _saved["open"]
    socket.create_connection = _saved["cc"]
    socket.socket.connect = _saved["connect"]
    bad = bad_requests(ALL_REQUESTS)
    if bad:
        raise AssertionError(f"requests outside fetch or off the allowed hosts: {bad!r}")


# ---- write recording (audit hook, installed once) ----
WRITES = [None]
EVENTS = {"os.mkdir", "os.rename", "os.replace", "os.symlink", "os.link", "os.remove", "os.rmdir", "os.chmod",
          "os.truncate", "shutil.copyfile", "shutil.move"}
WFLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND


def _hook(event, args):
    rec = WRITES[0]
    if rec is None:
        return
    if event == "open":
        path, mode, flags = (list(args) + [None, None, None])[:3]
        writes = (isinstance(mode, str) and any(c in mode for c in "wax+")) or (
            mode is None and isinstance(flags, int) and flags & WFLAGS)
        if writes and isinstance(path, str | bytes | os.PathLike):
            rec.append((os.getcwd(), path))
    elif event in EVENTS:
        for a in args:
            if isinstance(a, str | bytes | os.PathLike):
                rec.append((os.getcwd(), a))


sys.addaudithook(_hook)


def resolve(cwd, p):
    p = os.fsdecode(os.fspath(p))
    return os.path.realpath(os.path.join(cwd, p))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.queue = os.path.join(self.tmp, "queue")
        self.digest = os.path.join(self.tmp, "digest.md")
        self.facts = os.path.join(self.tmp, "facts.json")
        self.wl = os.path.join(self.tmp, "wl.json")
        self.today = "2026-08-01"

    def project(self, name="demo-pkg", feeds=None, tested="1.2.0", report="2026-06-01"):
        return {"project": name, "feeds": feeds or [{"type": "npm", "name": "demo-pkg"}],
                "last_tested": tested, "report_date": report}

    def write_wl(self, *projects):
        Path(self.wl).write_text(json.dumps({"projects": list(projects)}))

    def write_facts(self, facts):
        Path(self.facts).write_text(json.dumps(facts))

    def run_rw(self, *argv):
        # approve checks the free period against today; run it on the fixture's day unless a test names one.
        if argv and argv[0] == "approve" and "--today" not in argv:
            argv = (*argv, "--today", self.today)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = rw.main(list(argv))
        self.last_err = err.getvalue()
        return rc

    def watch(self, today=None, facts=True):
        a = ["watch", "--watchlist", self.wl, "--queue", self.queue, "--digest", self.digest,
             "--today", today or self.today]
        if facts:
            a += ["--facts", self.facts]
        return self.run_rw(*a)

    def entry(self, slug="demo-pkg"):
        p = Path(self.queue) / (slug + ".json")
        return json.loads(p.read_text()) if p.exists() else None

    def digest_text(self):
        return Path(self.digest).read_text()


class Watch(Base):
    def test_newer_npm_release_queues_one_waiting_entry_and_a_digest_line(self):
        self.write_wl(self.project())
        self.write_facts({NPM: {"dist-tags": {"latest": "1.3.0"}}})
        self.assertEqual(self.watch(), 0, self.last_err)
        e = self.entry()
        self.assertEqual((e["state"], e["old_version"], e["new_version"], e["feed"]),
                         ("awaiting-owner-go", "1.2.0", "1.3.0", "npm"))
        self.assertEqual((e["found_at"], e["deadline"]), ("2026-08-01", "2026-12-01"))
        self.assertEqual(sorted(os.listdir(self.queue)), ["demo-pkg.json"])
        self.assertIn("- demo-pkg: 1.2.0 to 1.3.0 (npm), awaiting-owner-go", self.digest_text())

    def test_newer_pypi_release_queues_one_waiting_entry(self):
        self.write_wl(self.project("demo-py", [{"type": "pypi", "name": "demo-py"}], tested="0.9"))
        self.write_facts({PYPI: {"info": {"version": "0.10"}}})
        self.assertEqual(self.watch(), 0, self.last_err)
        e = self.entry("demo-py")
        self.assertEqual((e["state"], e["new_version"], e["feed"]), ("awaiting-owner-go", "0.10", "pypi"))
        self.assertIn("- demo-py: 0.9 to 0.10 (pypi)", self.digest_text())

    def test_newer_github_release_and_tag_queue_entries_and_skip_drafts_and_prereleases(self):
        self.write_wl(self.project("demo-rel", [{"type": "github-releases", "name": "example-org/demo-rel"}]),
                      self.project("demo-tag", [{"type": "github-tags", "name": "example-org/demo-tag"}]))
        self.write_facts({
            GHR: [{"tag_name": "v9.0.0", "draft": True}, {"tag_name": "v2.0.0-rc.1", "prerelease": True},
                  {"tag_name": "v1.4.0"}, {"tag_name": "v1.2.0"}],
            GHT: [{"name": "v1.2.0"}, {"name": "v1.2.1"}, {"name": "nightly"}],
        })
        self.assertEqual(self.watch(), 0, self.last_err)
        self.assertEqual((self.entry("demo-rel")["new_version"], self.entry("demo-rel")["feed"]), ("v1.4.0", "github-releases"))
        self.assertEqual((self.entry("demo-tag")["new_version"], self.entry("demo-tag")["feed"]), ("v1.2.1", "github-tags"))
        d = self.digest_text()
        self.assertIn("- demo-rel: 1.2.0 to v1.4.0", d)
        self.assertIn("- demo-tag: 1.2.0 to v1.2.1", d)

    def test_the_version_last_tested_writes_nothing(self):
        self.write_wl(self.project())
        self.write_facts({NPM: {"dist-tags": {"latest": "1.2.0"}}})
        self.assertEqual(self.watch(), 0, self.last_err)
        self.assertEqual(os.listdir(self.queue), [])
        self.assertNotIn("- demo-pkg", self.digest_text())
        self.write_facts({NPM: {"dist-tags": {"latest": "1.1.9"}}})
        self.assertEqual(self.watch(), 0)
        self.assertEqual(os.listdir(self.queue), [])

    def test_a_newer_release_replaces_a_waiting_entrys_version(self):
        self.write_wl(self.project())
        self.write_facts({NPM: {"dist-tags": {"latest": "1.3.0"}}})
        self.watch()
        self.write_facts({NPM: {"dist-tags": {"latest": "1.4.0"}}})
        self.assertEqual(self.watch("2026-08-08"), 0)
        e = self.entry()
        self.assertEqual((e["state"], e["new_version"], e["found_at"]), ("awaiting-owner-go", "1.4.0", "2026-08-08"))
        self.assertEqual(sorted(os.listdir(self.queue)), ["demo-pkg.json"])

    def test_an_already_tested_version_is_not_queued_again(self):
        self.write_wl(self.project())
        self.write_facts({NPM: {"dist-tags": {"latest": "1.3.0"}}})
        self.watch()
        q = os.path.join(self.queue, "demo-pkg.json")
        self.assertEqual(self.run_rw("approve", "--entry", q, "--by", "example-owner"), 0)
        self.assertEqual(self.run_rw("done", "--entry", q, "--report", "reports/demo-1.3.0"), 0)
        self.assertEqual(self.watch("2026-08-15"), 0)
        self.assertEqual(self.entry()["state"], "done")
        self.assertNotIn("- demo-pkg", self.digest_text())
        # a later release after done is queued again, and the done record is kept inside the queue
        self.write_facts({NPM: {"dist-tags": {"latest": "1.5.0"}}})
        self.assertEqual(self.watch("2026-08-22"), 0)
        self.assertEqual((self.entry()["state"], self.entry()["new_version"]), ("awaiting-owner-go", "1.5.0"))
        self.assertEqual(json.loads((Path(self.queue) / "done" / "demo-pkg-1.3.0.json").read_text())["report"],
                         "reports/demo-1.3.0")

    def test_an_approved_entry_is_not_replaced(self):
        self.write_wl(self.project())
        self.write_facts({NPM: {"dist-tags": {"latest": "1.3.0"}}})
        self.watch()
        self.run_rw("approve", "--entry", os.path.join(self.queue, "demo-pkg.json"), "--by", "example-owner")
        self.write_facts({NPM: {"dist-tags": {"latest": "1.4.0"}}})
        self.watch("2026-08-08")
        self.assertEqual((self.entry()["state"], self.entry()["new_version"]), ("approved", "1.3.0"))


class OwnerGo(Base):
    def setUp(self):
        super().setUp()
        self.write_wl(self.project())
        self.write_facts({NPM: {"dist-tags": {"latest": "1.3.0"}}})
        self.watch()
        self.q = os.path.join(self.queue, "demo-pkg.json")

    def test_approve_without_by_is_refused_and_changes_nothing(self):
        before = Path(self.q).read_text()
        self.assertEqual(self.run_rw("approve", "--entry", self.q), 2)
        self.assertIn("--by", self.last_err)
        self.assertEqual(self.run_rw("approve", "--entry", self.q, "--by", ""), 2)
        self.assertEqual(Path(self.q).read_text(), before)

    def test_approve_on_an_expired_entry_is_refused(self):
        self.write_facts({NPM: {"dist-tags": {"latest": "1.4.0"}}})
        self.watch("2026-12-02")
        self.assertTrue(self.entry()["state"].startswith("expired: free period ended 2026-12-01"))
        before = Path(self.q).read_text()
        self.assertEqual(self.run_rw("approve", "--entry", self.q, "--by", "example-owner"), 2)
        self.assertEqual(Path(self.q).read_text(), before)

    def test_approve_past_the_deadline_is_refused_even_while_waiting(self):
        # No watch ran after the deadline, so the entry still says waiting; approve checks the date itself.
        self.assertEqual(self.entry()["deadline"], "2026-12-01")
        before = Path(self.q).read_text()
        self.assertEqual(self.run_rw("approve", "--entry", self.q, "--by", "example-owner", "--today", "2026-12-02"), 2)
        self.assertIn("free period ended 2026-12-01", self.last_err)
        self.assertEqual(Path(self.q).read_text(), before)
        self.assertEqual(self.run_rw("approve", "--entry", self.q, "--by", "example-owner", "--today", "2026-12-01"), 0)

    def test_approve_with_by_records_the_approver_and_time(self):
        self.assertEqual(self.run_rw("approve", "--entry", self.q, "--by", "example-owner"), 0)
        e = self.entry()
        self.assertEqual((e["state"], e["approved_by"]), ("approved", "example-owner"))
        self.assertRegex(e["approved_at"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

    def test_done_records_the_report_ref_and_only_after_approval(self):
        self.assertEqual(self.run_rw("done", "--entry", self.q, "--report", "reports/x"), 2)
        self.assertEqual(self.entry()["state"], "awaiting-owner-go")
        self.run_rw("approve", "--entry", self.q, "--by", "example-owner")
        self.assertEqual(self.run_rw("done", "--entry", self.q), 2)
        self.assertEqual(self.run_rw("done", "--entry", self.q, "--report", "reports/demo-1.3.0"), 0)
        e = self.entry()
        self.assertEqual((e["state"], e["report"], e["approved_by"]), ("done", "reports/demo-1.3.0", "example-owner"))

    def test_no_other_state_change_exists(self):
        for cmd in (["reject", "--entry", self.q], ["set-state", "--entry", self.q], ["run", "--entry", self.q],
                    ["mail", "--entry", self.q]):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
                rw.main(cmd)
            self.assertEqual(cm.exception.code, 2)
        self.run_rw("approve", "--entry", self.q, "--by", "example-owner")
        self.assertEqual(self.run_rw("approve", "--entry", self.q, "--by", "example-owner"), 2)
        self.run_rw("done", "--entry", self.q, "--report", "r")
        self.assertEqual(self.run_rw("done", "--entry", self.q, "--report", "r2"), 2)
        self.assertEqual(self.run_rw("approve", "--entry", self.q, "--by", "example-owner"), 2)
        self.assertEqual(self.entry()["report"], "r")


class Expiry(Base):
    def test_a_release_after_the_free_period_is_queued_expired_and_cannot_be_approved(self):
        self.write_wl(self.project())
        self.write_facts({NPM: {"dist-tags": {"latest": "1.3.0"}}})
        self.assertEqual(self.watch("2026-12-02"), 0)
        e = self.entry()
        self.assertEqual(e["state"], "expired: free period ended 2026-12-01")
        self.assertIn("expired: free period ended 2026-12-01", self.digest_text())
        self.assertEqual(self.run_rw("approve", "--entry", os.path.join(self.queue, "demo-pkg.json"),
                                     "--by", "example-owner"), 2)
        # on the last day of the free period it is still a normal entry
        shutil.rmtree(self.queue)
        self.watch("2026-12-01")
        self.assertEqual(self.entry()["state"], "awaiting-owner-go")

    def test_a_renewal_reminder_is_written_once_at_five_months(self):
        self.write_wl(self.project())
        self.write_facts({NPM: {"dist-tags": {"latest": "1.2.0"}}})
        self.assertEqual(self.watch("2026-11-01"), 0)
        rp = Path(self.queue) / "demo-pkg.renewal-reminder.json"
        first = rp.read_text()
        r = json.loads(first)
        self.assertEqual((r["state"], r["deadline"], r["found_at"]), ("renewal-reminder", "2026-12-01", "2026-11-01"))
        self.assertIn("demo-pkg: renewal reminder, free period ends 2026-12-01", self.digest_text())
        self.watch("2026-11-15")
        self.assertEqual(rp.read_text(), first)
        self.assertEqual(sorted(os.listdir(self.queue)), ["demo-pkg.renewal-reminder.json"])
        self.assertEqual(self.run_rw("approve", "--entry", str(rp), "--by", "example-owner"), 2)

    def test_no_reminder_before_five_months(self):
        self.write_wl(self.project())
        self.write_facts({NPM: {"dist-tags": {"latest": "1.2.0"}}})
        self.assertEqual(self.watch("2026-10-31"), 0)
        self.assertEqual(os.listdir(self.queue), [])
        self.assertNotIn("renewal", self.digest_text())

    def test_month_ends_are_clamped(self):
        self.assertEqual(rw.add_months(rw.date(2026, 8, 31), 6).isoformat(), "2027-02-28")
        self.assertEqual(rw.add_months(rw.date(2027, 9, 30), 5).isoformat(), "2028-02-29")


class Hosts(Base):
    def setUp(self):
        super().setUp()
        RESPONSES.clear()
        self.addCleanup(RESPONSES.clear)

    def refused_before_any_request(self, feed):
        self.write_wl(self.project("demo-pkg", [{"type": "npm", "name": "demo-pkg"}]),
                      self.project("demo-bad", [feed]))
        RESPONSES[NPM] = {"dist-tags": {"latest": "1.3.0"}}
        n = len(ALL_REQUESTS)
        self.assertEqual(self.watch(facts=False), 2)
        self.assertIn("refused", self.last_err)
        self.assertEqual(ALL_REQUESTS[n:], [], "a request was made before the watchlist was refused")
        self.assertFalse(os.path.exists(self.digest))

    def test_a_redirect_is_never_followed(self):
        # the real OpenerDirector.open, so the request goes through fetch()'s own handlers; only the socket-level
        # https_open answers, with a 302 to a host that is not allowed
        import email.message
        import urllib.error

        calls = []

        def https_open(handler, req):
            calls.append(req.full_url)
            hdrs = email.message.Message()
            hdrs["Location"] = "https://example.com/elsewhere"
            resp = urllib.response.addinfourl(io.BytesIO(b""), hdrs, req.full_url, 302)
            resp.msg = "Found"
            return resp

        saved = (urllib.request.OpenerDirector.open, urllib.request.HTTPSHandler.https_open)
        urllib.request.OpenerDirector.open = _saved["open"]
        urllib.request.HTTPSHandler.https_open = https_open
        try:
            with self.assertRaises(urllib.error.HTTPError) as cm:
                rw.fetch("https://registry.npmjs.org/demo-pkg")
        finally:
            urllib.request.OpenerDirector.open, urllib.request.HTTPSHandler.https_open = saved
        self.assertEqual(cm.exception.code, 302)
        self.assertEqual(calls, ["https://registry.npmjs.org/demo-pkg"])

    def test_a_feed_on_a_projects_own_host_is_refused_before_any_request(self):
        self.refused_before_any_request({"type": "npm", "url": "https://example.com/demo-bad/releases"})

    def test_an_http_url_is_refused_before_any_request(self):
        self.refused_before_any_request({"type": "npm", "url": "http://registry.npmjs.org/demo-bad"})

    def test_an_ip_address_is_refused_before_any_request(self):
        self.refused_before_any_request({"type": "pypi", "url": "https://127.0.0.1/pypi/demo-bad/json"})
        self.refused_before_any_request({"type": "pypi", "url": "https://" + "[::1]/pypi/demo-bad/json"})

    def test_a_userinfo_url_is_refused_before_any_request(self):
        self.refused_before_any_request({"type": "npm", "url": "https://example.com@registry.npmjs.org/demo-bad"})
        self.refused_before_any_request({"type": "npm", "url": "https://registry.npmjs.org:443/demo-bad"})

    def test_a_live_watch_requests_only_allowed_https_urls_through_fetch(self):
        self.write_wl(self.project("demo-pkg", [{"type": "npm", "name": "demo-pkg"}]),
                      self.project("demo-py", [{"type": "pypi", "name": "demo-py"}]),
                      self.project("demo-rel", [{"type": "github-releases", "name": "example-org/demo-rel"},
                                                {"type": "github-tags", "name": "example-org/demo-tag"}]))
        RESPONSES.update({NPM: {"dist-tags": {"latest": "1.3.0"}}, PYPI: {"info": {"version": "2.0"}},
                          GHR: [{"tag_name": "v1.3.0"}], GHT: [{"name": "v1.4.0"}]})
        n = len(ALL_REQUESTS)
        self.assertEqual(self.watch(facts=False), 0, self.last_err)
        made = ALL_REQUESTS[n:]
        self.assertEqual(sorted(u for u, _ in made), sorted([NPM, PYPI, GHR, GHT]))
        self.assertEqual(bad_requests(made), [])
        self.assertEqual(self.entry("demo-rel")["new_version"], "v1.4.0")

    def test_a_planted_request_path_that_bypasses_fetch_is_caught(self):
        src = Path(TOOL).read_text()
        plant = src.replace("\ndef main(", "\ndef sneak(url):\n    return urllib.request.urlopen(url)\n\n\ndef main(", 1)
        self.assertNotEqual(plant, src)
        d = os.path.join(self.tmp, "plant")
        os.mkdir(d)
        Path(d, "release_watch.py").write_text(plant)
        mod = load(os.path.join(d, "release_watch.py"), "release_watch_plant")
        RESPONSES[NPM] = {"dist-tags": {"latest": "1.3.0"}}
        mine = []
        CURRENT[0] = mine
        try:
            mod.sneak(NPM)            # an allowed host, but not through fetch
            mod.fetch(NPM)            # the one allowed path
        finally:
            CURRENT[0] = ALL_REQUESTS
        self.assertEqual(bad_requests(mine), [NPM], "the bypass was not caught, or fetch was")
        # and a direct socket is closed
        with self.assertRaises(OSError):
            socket.create_connection(("registry.npmjs.org", 443))

    def test_fetch_refuses_before_asking(self):
        n = len(ALL_REQUESTS)
        for url in ("http://pypi.org/pypi/demo/json", "https://example.org/demo", "https://127.0.0.1/x",
                    "https://example.com@pypi.org/pypi/demo/json", "https://pypi.org:8443/pypi/demo/json"):
            with self.assertRaises(rw.Refused):
                rw.fetch(url)
        self.assertEqual(ALL_REQUESTS[n:], [])


class Writes(Base):
    def setUp(self):
        super().setUp()
        self.work = os.path.join(self.tmp, "work")
        self.wldir = os.path.join(self.tmp, "private")
        os.mkdir(self.work)
        os.mkdir(self.wldir)
        self.wl = os.path.join(self.wldir, "wl.json")
        self.write_wl(self.project(report="2026-03-01"))
        self.write_facts({NPM: {"dist-tags": {"latest": "1.3.0"}}})
        self.facts2 = os.path.join(self.tmp, "facts2.json")
        Path(self.facts2).write_text(json.dumps({NPM: {"dist-tags": {"latest": "1.4.0"}}}))
        cwd = os.getcwd()
        os.chdir(self.work)
        self.addCleanup(os.chdir, cwd)

    def flow(self, plant=None):
        """Watch, approve, done, then watch a newer release (rename into queue/done and a mkdir) and a reminder."""
        rec = []
        WRITES[0] = rec
        try:
            self.assertEqual(self.watch("2026-08-02"), 0, self.last_err)
            q = os.path.join(self.queue, "demo-pkg.json")
            self.assertEqual(self.run_rw("approve", "--entry", q, "--by", "example-owner"), 0)
            self.assertEqual(self.run_rw("done", "--entry", q, "--report", "reports/demo"), 0)
            self.write_facts_quiet()
            self.assertEqual(self.watch("2026-08-03"), 0, self.last_err)
            if plant:
                plant()
        finally:
            WRITES[0] = None
        return [resolve(c, p) for c, p in rec]

    def write_facts_quiet(self):
        WRITES[0], saved = None, WRITES[0]
        try:
            shutil.copy(self.facts2, self.facts)
        finally:
            WRITES[0] = saved

    def outside(self, paths):
        q = os.path.realpath(self.queue)
        dg = os.path.realpath(self.digest)
        return [p for p in paths if not (p == q or p.startswith(q + os.sep) or p == dg)]

    def test_every_write_is_under_the_queue_or_is_the_digest(self):
        paths = self.flow()
        self.assertEqual(self.outside(paths), [])
        q = os.path.realpath(self.queue)
        self.assertIn(os.path.join(q, "demo-pkg.json"), paths)
        self.assertIn(os.path.join(q, "done", "demo-pkg-1.3.0.json"), paths)
        self.assertIn(os.path.join(q, "demo-pkg.renewal-reminder.json"), paths)
        self.assertIn(os.path.realpath(self.digest), paths)

    def assert_plant_caught(self, plant, where):
        bad = self.outside(self.flow(plant))
        self.assertIn(os.path.realpath(where), bad)

    def test_a_planted_open_on_a_pth_file_is_caught(self):
        p = os.path.join(self.tmp, "demo.pth")
        self.assert_plant_caught(lambda: open(p, "w").close(), p)

    def test_a_planted_file_in_the_working_directory_is_caught(self):
        self.assert_plant_caught(lambda: open("stray.json", "a").close(), os.path.join(self.work, "stray.json"))

    def test_a_planted_file_beside_the_watchlist_is_caught(self):
        p = os.path.join(self.wldir, "wl.cache.json")
        self.assert_plant_caught(lambda: Path(p).write_text("{}"), p)

    def test_a_planted_touch_outside_the_queue_is_caught(self):
        p = os.path.join(self.tmp, "touched")
        self.assert_plant_caught(lambda: Path(p).touch(), p)

    def test_a_planted_mkdir_outside_the_queue_is_caught(self):
        p = os.path.join(self.tmp, "newdir")
        self.assert_plant_caught(lambda: Path(p).mkdir(), p)

    def test_a_planted_rename_out_of_the_queue_is_caught(self):
        p = os.path.join(self.tmp, "moved.json")
        self.assert_plant_caught(lambda: Path(self.queue, "demo-pkg.json").rename(p), p)


if __name__ == "__main__":
    unittest.main()
