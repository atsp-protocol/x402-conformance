"""XC-421 (P17): a row of the advertised list can be asked with POST, PUT or PATCH, and each line says when it was asked."""
from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest import mock

from tests.test_advertised import EVM, ROOT, answer, listed, row

from x402conf import advertised as AD
from x402conf import cli
from x402conf import pacing as PG
from x402conf.discovery import Validator

CRUMB = "crumb-of-the-answer"


class Post:
    """A server on loopback that keeps every request with its body and answers each path with the status and the offer given."""

    def __init__(self, routes: dict[str, tuple[int, dict[str, str] | None]]) -> None:
        self.seen: list[tuple[str, str, str | None, bytes]] = []
        shop = self

        class Handler(BaseHTTPRequestHandler):
            def handle_any(self) -> None:
                body = self.rfile.read(int(self.headers.get("content-length") or 0))
                shop.seen.append((self.command, self.path, self.headers.get("content-type"), body))
                status, terms = routes.get(self.path, (404, None))
                out = json.dumps({"note": CRUMB}).encode()
                self.send_response(status)
                if terms:
                    self.send_header("PAYMENT-REQUIRED", answer(terms).decode())
                self.send_header("content-length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = handle_any

            def log_message(self, *_a: Any) -> None:
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.at = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()


class Case(unittest.TestCase):
    def setUp(self) -> None:
        self.shop = Post({"/a": (402, EVM), "/dear": (402, {**EVM, "amount": "20000"}), "/free": (200, None)})
        self.addCleanup(self.shop.close)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.outer = Path(tmp.name)
        self.folder = self.outer / "list"
        (self.folder / "bodies").mkdir(parents=True)
        (self.folder / "bodies" / "q.json").write_text('{"q": "body-that-was-sent"}', "utf-8")

    def run_list(self, doc: Any, *flags: str) -> tuple[int, dict[str, Any] | None, str]:
        path = self.folder / "advertised.json"
        path.write_text(json.dumps(doc), "utf-8")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["resource", "--advertised", str(path), *flags])
        return code, json.loads(out.getvalue()) if out.getvalue() else None, err.getvalue()

    def rows(self, doc: Any, *flags: str) -> list[dict[str, Any]]:
        run = self.run_list(doc, *flags)[1]
        assert run is not None
        found: list[dict[str, Any]] = run["results"][0]["checks"][0]["detail"]["rows"]
        return found

    def post(self, path: str = "/a", method: str = "POST", **more: str) -> dict[str, str]:
        return row(self.shop.at + path, method=method, **{"body_file": "bodies/q.json", **more})


class Rows(Case):
    def test_a_post_row_is_asked_once_with_its_body_and_graded(self) -> None:
        doc = listed(self.shop, self.post(), self.post(method="put"),
                     self.post(method="PATCH", content_type="text/plain; charset=utf-8"),
                     self.post("/dear"), self.post("/free"), self.post("/gone"))
        got = self.rows(doc)
        sent = b'{"q": "body-that-was-sent"}'
        self.assertEqual(self.shop.seen, [
            ("POST", "/a", "application/json", sent), ("PUT", "/a", "application/json", sent),
            ("PATCH", "/a", "text/plain; charset=utf-8", sent), ("POST", "/dear", "application/json", sent),
            ("POST", "/free", "application/json", sent), ("POST", "/gone", "application/json", sent)])
        self.assertEqual([r["result"] for r in got], ["pass", "pass", "pass", "fail", "fail", "fail"])
        self.assertEqual(got[3]["differs"], ["amount"])
        self.assertEqual([r["why"] for r in got[4:]], ["answered 200 without asking for payment", "answered 404, not 402"])
        # what may not be sent is not: a method without a body, and one the list can't ask with
        self.shop.seen.clear()
        here = self.shop.at + "/a"
        got = self.rows(listed(self.shop, row(here, method="POST"), row(here, method="DELETE")))
        self.assertEqual(([r["result"] for r in got], self.shop.seen), (["not_checked", "not_checked"], []))

    def test_without_the_permission_a_post_row_off_loopback_is_not_checked_and_no_pass(self) -> None:
        doc = listed(self.shop, self.post())
        with mock.patch.object(PG, "is_loopback", lambda _url: False), mock.patch.object(PG.Pacer, "_sleep", None, create=True):
            doc["origins"] = ["https://shop.example"]
            doc["rows"][0]["url"] = "https://shop.example/a"
            for flags in ((), ("--operator-permission", "  ")):
                code, run, err = self.run_list(doc, "--fail-on-error", *flags)
                assert run is not None
                check = run["results"][0]["checks"][0]
                (line,) = check["detail"]["rows"]
                self.assertEqual((code, check["pass"], line["result"]), (1, False, "not_checked"))
                self.assertIn("--operator-permission", line["why"])
                self.assertNotIn("asked_at", line)
                self.assertIn("No row was graded, and that is no pass", err)
            asked: list[Any] = []

            def opener(req: Any, **_k: Any) -> Any:
                asked.append((req.get_method(), req.full_url, req.data))
                raise TimeoutError

            with mock.patch.object(PG, "urlopen_no_redirect", opener):
                self.rows(doc, "--operator-permission", "our own server")
            self.assertEqual(asked, [("POST", "https://shop.example/a", b'{"q": "body-that-was-sent"}')])

    def test_a_body_file_outside_the_folder_missing_or_too_large_is_refused_before_anything_is_sent(self) -> None:
        (self.outer / "secret.json").write_text("{}", "utf-8")
        os.symlink(self.outer / "secret.json", self.folder / "link.json")
        os.symlink(self.outer, self.folder / "out")
        (self.folder / "big").write_bytes(b"x" * (AD.BODY_MAX + 1))
        (self.folder / "just").write_bytes(b"x" * AD.BODY_MAX)
        good = row(self.shop.at + "/a")
        for name, says in (("../secret.json", "not in the folder"),
                           (str(self.outer / "secret.json"), "not in the folder"),
                           (str(self.folder / "bodies" / "q.json"), "not in the folder"), ("link.json", "not in the folder"),
                           ("out/secret.json", "not in the folder"), ("nothing.json", "not there"), ("bodies", "not there"),
                           ("big", "larger than 65536 bytes"), ("a\0b", "body_file"), ("", "body_file is a string")):
            with self.subTest(name=name):
                code, run, err = self.run_list(listed(self.shop, good, self.post(body_file=name)))
                self.assertEqual((code, run, self.shop.seen), (2, None, []))
                self.assertIn("row 2", err)
                self.assertIn(says, err)
                self.assertIn("nothing was sent", err)
        for bad, says in (({"method": "GET"}, "body_file goes with"), ({"method": "DELETE"}, "body_file goes with"),
                          ({"content_type": "text/plain\r\nX-Evil: 1"}, "media type"),
                          ({"content_type": "json"}, "media type")):
            with self.subTest(bad=bad):
                code, _run, err = self.run_list(listed(self.shop, {**self.post(), **bad}))
                self.assertEqual((code, self.shop.seen), (2, []))
                self.assertIn(says, err)
        code, _run, err = self.run_list(listed(self.shop, {**good, "content_type": "text/plain"}))
        self.assertEqual((code, self.shop.seen), (2, []), err)
        self.assertEqual(self.rows(listed(self.shop, self.post(body_file="just")))[0]["result"], "pass")

    def test_the_cap_and_the_pause_hold_for_every_method(self) -> None:
        three = listed(self.shop, self.post(), row(self.shop.at + "/a"), self.post(method="PUT"))
        got = self.rows(three, "--max-requests", "2")
        self.assertEqual([r["result"] for r in got], ["pass", "pass", "not_reached"])
        self.assertEqual([x[0] for x in self.shop.seen], ["POST", "GET"])
        # the pause, off loopback, on a clock of our own; a row is asked when its request leaves, not when its turn begins
        now = [1_000_000.0]

        def sleep(s: float) -> None:
            now[0] += s

        def opener(_req: Any, **_k: Any) -> Any:
            raise TimeoutError

        origins, rows = AD.read(json.dumps({"schema": AD.SCHEMA, "origins": ["https://shop.example"], "rows": [
            row("https://shop.example/a", method=m, body_file="b") if m != "GET" else row("https://shop.example/a")
            for m in ("POST", "GET", "PATCH")]}))
        pacer = PG.Pacer(5, log=io.StringIO(), clock=lambda: now[0], sleep=sleep, wall=lambda: now[0])
        run = AD.run(origins, rows, opener=pacer.wrap(opener), sent={1: b"{}", 3: b"{}"}, operator_permission="ours",
                     requests=pacer.requests)
        self.assertEqual([r["waited_s"] for r in pacer.requests], [0.0, 5.0, 5.0])
        lines = run["checks"][0]["detail"]["rows"]
        self.assertEqual([x["asked_at"] for x in lines], [f"1970-01-12T13:46:{s}Z" for s in (40, 45, 50)])

    def test_a_list_without_the_new_members_grades_as_before(self) -> None:
        doc = listed(self.shop, row(self.shop.at + "/a"), row(self.shop.at + "/dear"), row(self.shop.at + "/free"),
                     row(self.shop.at + "/gone"), row(self.shop.at + "/a", method="POST"))
        code, run, err = self.run_list(doc, "--fail-on-error")
        assert run is not None
        got = run["results"][0]["checks"][0]["detail"]["rows"]
        self.assertEqual([r["result"] for r in got], ["pass", "fail", "fail", "fail", "not_checked"])
        self.assertEqual({m for m, *_ in self.shop.seen}, {"GET"})
        self.assertEqual((code, err.splitlines()[-1]),
                         (1, "P17: 1 of 5 rows passed, 3 failed, 1 not checked (another method than GET)"))

    def test_the_schema_holds_the_new_members_as_optional(self) -> None:
        schema = json.loads(Path(ROOT, "agent/schemas/advertised.schema.json").read_text("utf-8"))
        old, new = listed(self.shop, row(self.shop.at + "/a")), listed(self.shop, self.post(content_type="text/plain"))
        for doc in (old, new):
            self.assertEqual(Validator(schema).validate(doc), [])
        item = schema["properties"]["rows"]["items"]
        self.assertLessEqual({"method", "body_file", "content_type"}, set(item["properties"]))
        self.assertFalse({"method", "body_file", "content_type"} & set(item["required"]))
        new["rows"][0]["body_file"] = 7
        self.assertTrue(Validator(schema).validate(new))


class Lines(Case):
    def test_each_line_has_the_time_the_method_and_the_status(self) -> None:
        got = self.rows(listed(self.shop, row(self.shop.at + "/a"), self.post("/free"), self.post("/gone", method="put"),
                               row(self.shop.at + "/a", method="POST")))
        self.assertEqual([(r["method"], r.get("status")) for r in got],
                         [("GET", 402), ("POST", 200), ("PUT", 404), ("POST", None)])
        for r in got[:3]:
            self.assertRegex(r["asked_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertNotIn("asked_at", got[3], "a row that was not asked has no time")
        with mock.patch.object(PG, "urlopen_no_redirect", side_effect=TimeoutError):
            (line,) = self.rows(listed(self.shop, self.post()))
        self.assertEqual((line["result"], line["status"]), ("fail", None))
        self.assertIn("asked_at", line)
        err = self.run_list(listed(self.shop, self.post()))[2]
        self.assertRegex(err, r"pass: row 1, POST http\S+/a at \d{4}-\S+Z: answered 402")

    def test_no_body_of_an_answer_is_repeated(self) -> None:
        doc = listed(self.shop, row(self.shop.at + "/a"), self.post(), self.post("/free"), self.post("/gone"))
        _code, run, err = self.run_list(doc)
        self.assertEqual(len(self.shop.seen), 4)
        for text in (json.dumps(run), err):
            self.assertNotIn(CRUMB, text)
            self.assertNotIn("body-that-was-sent", text)


if __name__ == "__main__":
    unittest.main()
