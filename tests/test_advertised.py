"""XC-406 (P17): what a seller advertises is held against what its server answers, from a list the seller commits."""
from __future__ import annotations

import base64
import contextlib
import importlib.util
import io
import json
import os
import re
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from unittest import mock

from x402conf import advertised as AD
from x402conf import cli
from x402conf import pacing as PG
from x402conf import spec as S
from x402conf.discovery import Validator

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

EVM = {"network": "eip155:84532", "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
       "payTo": "0x209693Bc6afc0C5328bA36FaF03C514EF312287C", "amount": "10000"}
SVM = {"network": "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1", "asset": "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU",
       "payTo": "2wKupLR9q6wXYppw8Gr2NvWxKBUqm4PPJKkQfoxHDBg4", "amount": "10000"}


def answer(*offers: dict[str, str]) -> bytes:
    return base64.b64encode(json.dumps({"x402Version": 2, "resource": {"url": "x"}, "accepts": [
        {"scheme": "exact", "maxTimeoutSeconds": 60, **o} for o in offers]}).encode())


class Shop:
    """A server on loopback that keeps every request: path -> (status, headers)."""

    def __init__(self, routes: dict[str, tuple[int, dict[str, str]]]) -> None:
        self.seen: list[tuple[str, str, dict[str, str]]] = []
        shop = self

        class Handler(BaseHTTPRequestHandler):
            def handle_any(self) -> None:
                shop.seen.append((self.command, self.path, {k.lower(): v for k, v in self.headers.items()}))
                status, headers = routes.get(self.path, (404, {}))
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.send_header("content-length", "0")
                self.end_headers()

            do_GET = do_POST = do_HEAD = do_PUT = handle_any

            def log_message(self, *_a: Any) -> None:
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.at = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()


def paid(*offers: dict[str, str]) -> tuple[int, dict[str, str]]:
    return 402, {"PAYMENT-REQUIRED": answer(*offers).decode()}


class Base(unittest.TestCase):
    def shop(self, routes: dict[str, tuple[int, dict[str, str]]]) -> Shop:
        s = Shop(routes)
        self.addCleanup(s.close)
        return s

    def command(self, doc: Any, *flags: str) -> tuple[int, dict[str, Any] | None, list[str]]:
        """(exit code, the JSON on stdout, the lines on stderr) of `x402conf resource --advertised`."""
        with tempfile.TemporaryDirectory() as t:
            p = os.path.join(t, "advertised.json")
            with open(p, "w", encoding="utf-8") as f:
                f.write(doc if isinstance(doc, str) else json.dumps(doc))
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["resource", "--advertised", p, *flags])
        return code, json.loads(out.getvalue()) if out.getvalue() else None, err.getvalue().splitlines()

    @staticmethod
    def rows_of(run: dict[str, Any] | None) -> list[dict[str, Any]]:
        assert run is not None
        rows: list[dict[str, Any]] = run["results"][0]["checks"][0]["detail"]["rows"]
        return rows


def row(url: str, terms: dict[str, str] = EVM, source: str = "generated", **more: str) -> dict[str, str]:
    return {"url": url, **terms, "source": source, **more}


def listed(shop: Shop, *rows: dict[str, str]) -> dict[str, Any]:
    return {"schema": AD.SCHEMA, "origins": [shop.at], "rows": list(rows)}


class Grade(Base):
    def test_a_row_whose_live_offer_has_the_advertised_terms_passes(self) -> None:
        s = self.shop({"/a": paid(SVM, EVM)})
        code, run, err = self.command(listed(s, row(s.at + "/a"), row(s.at + "/a", SVM)), "--fail-on-error")
        self.assertEqual(code, 0, err)
        self.assertEqual([r["result"] for r in self.rows_of(run)], ["pass", "pass"], "one offer of several is enough")
        assert run is not None
        self.assertEqual(run["results"][0]["checks"][0]["check"].split()[0], "P17")

    def test_an_advertised_address_that_answers_404_or_redirects_fails(self) -> None:
        s = self.shop({"/moved": (301, {"Location": "/a"}), "/a": paid(EVM), "/free": (200, {})})
        code, run, _ = self.command(listed(s, *[row(s.at + p) for p in ("/short", "/moved", "/free", "/a")]), "--fail-on-error")
        rows = self.rows_of(run)
        self.assertEqual((code, [r["result"] for r in rows]), (1, ["fail", "fail", "fail", "pass"]))
        self.assertEqual([r["why"] for r in rows[:3]], [
            "answered 404, not 402", "answered 301, not 402 (a redirect, not followed)",
            "answered 200 without asking for payment"])
        s.close()
        code, run, _ = self.command(listed(s, row(s.at + "/a")), "--fail-on-error")
        self.assertEqual((code, self.rows_of(run)[0]["result"]), (1, "fail"), "no answer at all")

    def test_an_advertised_price_that_no_live_offer_has_fails_and_the_field_is_named(self) -> None:
        for field, value in (("amount", "20000"), ("asset", "0x" + "1" * 40), ("payTo", "0x" + "2" * 40),
                             ("network", "eip155:8453")):
            s = self.shop({"/a": paid(SVM, EVM)})
            code, run, _ = self.command(listed(s, row(s.at + "/a", {**EVM, field: value})), "--fail-on-error")
            r = self.rows_of(run)[0]
            self.assertEqual((code, r["result"], r["differs"]), (1, "fail", [field]), "the nearest offer is the one compared")
            self.assertEqual((r["advertised"], r["live"]), ({field: value}, {field: EVM[field]}))
            self.assertIn(field, r["why"])
        # an amount is a text: the same number written another way is another amount
        s = self.shop({"/a": paid(EVM)})
        _, run, _ = self.command(listed(s, row(s.at + "/a", {**EVM, "amount": "010000"})))
        self.assertEqual(self.rows_of(run)[0]["result"], "fail")

    def test_a_solana_address_is_compared_exactly_and_an_evm_one_without_case(self) -> None:
        s = self.shop({"/evm": paid(EVM), "/svm": paid(SVM)})
        lower = {**EVM, "asset": EVM["asset"].lower(), "payTo": EVM["payTo"].lower()}
        other = {**SVM, "payTo": SVM["payTo"].swapcase()}
        _, run, _ = self.command(listed(s, row(s.at + "/evm", lower), row(s.at + "/svm", SVM), row(s.at + "/svm", other)))
        rows = self.rows_of(run)
        self.assertEqual([r["result"] for r in rows], ["pass", "pass", "fail"])
        self.assertEqual(rows[2]["differs"], ["payTo"])

    def test_hand_written_rows_are_shown_apart(self) -> None:
        s = self.shop({"/a": paid(EVM), "/b": paid(EVM)})
        _, run, err = self.command(listed(s, row(s.at + "/old", source="hand-written"), row(s.at + "/a"),
                                          row(s.at + "/b", source="hand-written")))
        self.assertEqual([r["source"] for r in self.rows_of(run)], ["hand-written", "generated", "hand-written"])
        text = [x for x in err if "row" in x and not x.startswith("x402conf: request")]
        plain = [re.sub(r" at \d{4}-\d\d-\d\dT[\d:]+Z", "", re.sub(r"http\S+/", "/", x)) for x in text]
        self.assertEqual(plain, [
            "generated rows (1):", "  pass: row 2, GET /a: answered 402 with the advertised terms",
            "hand-written rows (2):", "  fail: row 1, GET /old: answered 404, not 402",
            "  pass: row 3, GET /b: answered 402 with the advertised terms", "P17: 2 of 3 rows passed, 1 failed"])

    def test_a_row_with_another_method_is_not_checked_and_never_passed(self) -> None:
        s = self.shop({"/a": paid(EVM)})
        code, run, err = self.command(listed(s, row(s.at + "/a", method="POST"), row(s.at + "/a", method="get")),
                                      "--fail-on-error")
        rows = self.rows_of(run)
        self.assertEqual([r["result"] for r in rows], ["not_checked", "pass"])
        self.assertIn("POST", rows[0]["why"])
        self.assertNotIn("status", rows[0])
        self.assertEqual([(m, p) for m, p, _ in s.seen], [("GET", "/a")], "it is not asked for")
        self.assertEqual(code, 0, err)

    def test_a_run_cut_short_by_the_cap_names_the_rows_it_did_not_reach_and_is_no_pass(self) -> None:
        s = self.shop({f"/{n}": paid(EVM) for n in range(4)})
        _, run, err = self.command(listed(s, *[row(f"{s.at}/{n}") for n in range(4)]), "--max-requests", "2")
        self.assertEqual([r["result"] for r in self.rows_of(run)], ["pass", "pass", "not_reached", "not_reached"])
        assert run is not None
        check = run["results"][0]["checks"][0]
        self.assertEqual((check["pass"], check["status"]), (False, "not_run"))
        self.assertEqual(len(s.seen), 2)
        self.assertEqual(sum("not reached: row" in x for x in err), 2)
        self.assertEqual(err[-1], "P17: 2 of 4 rows passed, 0 failed, 2 not reached (the request cap)")

    def test_a_failing_row_ends_above_zero_with_fail_on_error(self) -> None:
        s = self.shop({"/a": paid(EVM)})
        doc = listed(s, row(s.at + "/a"), row(s.at + "/gone"))
        self.assertEqual(self.command(doc)[0], 0, "as every resource run without the option")
        self.assertEqual(self.command(doc, "--fail-on-error")[0], 1)

    def test_a_run_that_graded_no_row_or_was_cut_short_ends_above_zero_with_fail_on_error(self) -> None:
        s = self.shop({"/a": paid(EVM)})
        code, run, err = self.command(listed(s, row(s.at + "/a", method="POST")), "--fail-on-error")
        assert run is not None
        self.assertEqual((code, s.seen, run["results"][0]["checks"][0]["pass"]), (1, [], False))
        self.assertIn("No row was graded, and that is no pass", err[-1])
        two = listed(s, row(s.at + "/a"), row(s.at + "/a"))
        self.assertEqual(self.command(two, "--fail-on-error", "--max-requests", "1")[0], 1)

    def test_a_run_with_some_rows_not_checked_says_their_number_in_its_last_line(self) -> None:
        s = self.shop({"/a": paid(EVM)})
        code, _, err = self.command(listed(s, row(s.at + "/a"), row(s.at + "/a", method="POST"),
                                           row(s.at + "/b", method="PUT")), "--fail-on-error")
        self.assertEqual((code, err[-1]), (0, "P17: 1 of 3 rows passed, 0 failed, 2 not checked (another method than GET)"))


class Limits(Base):
    def refused(self, doc: Any, says: str) -> None:
        sent: list[Any] = []
        with mock.patch.object(PG, "urlopen_no_redirect", lambda *a, **k: sent.append(a)):
            code, run, err = self.command(doc)
        self.assertEqual((code, run, sent), (2, None, []), err)
        self.assertRegex(err[-1], says)
        self.assertIn("nothing was sent", err[-1])

    def test_one_unpaid_get_is_sent_for_each_row_with_the_pause_between_them(self) -> None:
        asked: list[tuple[str, str]] = []
        slept: list[float] = []

        def opener(req: Any, **_k: Any) -> Any:
            asked.append((req.get_method(), req.full_url))
            raise OSError("no network in a test")

        doc = {"schema": AD.SCHEMA, "origins": ["https://shop.example"],
               "rows": [row(f"https://shop.example/{n}") for n in range(3)]}
        real = PG.Pacer.__init__

        def still(self: PG.Pacer, *a: Any, **k: Any) -> None:
            real(self, *a, **k, clock=lambda: 0.0, sleep=slept.append)

        with mock.patch.object(PG, "urlopen_no_redirect", opener), mock.patch.object(PG.Pacer, "__init__", still):
            self.command(doc)
            self.command(doc, "--min-interval", "9")
        self.assertEqual(asked, [("GET", f"https://shop.example/{n}") for n in range(3)] * 2)
        self.assertEqual(slept, [PG.DEFAULT_MIN_INTERVAL] * 2 + [9.0] * 2)

    def test_a_file_of_more_than_fifty_rows_is_refused_before_anything_is_sent(self) -> None:
        s = self.shop({"/a": paid(EVM)})
        self.refused(listed(s, *[row(s.at + "/a")] * 51), "51 rows and at most 50")
        self.assertEqual(self.command(listed(s, *[row(s.at + "/a")] * 50), "--fail-on-error")[0], 0)
        self.assertEqual(len(s.seen), 50)

    def test_an_address_off_the_named_origins_or_not_https_is_refused_before_anything_is_sent(self) -> None:
        good = "https://shop.example/a"
        base = {"schema": AD.SCHEMA, "origins": ["https://shop.example"]}
        for url, says in (("https://other.example/a", "not one of the origins"), ("http://shop.example/a", "not https"),
                          ("https://shop.example:8443/a", "not one of the origins"),
                          ("https://shop.example.evil.example/a", "not one of the origins"),
                          ("https://shop.example@other.example/a", "user part"),
                          ("https://user:pw@shop.example/a", "user part"),
                          ("https://shop.example\\@other.example/a", "no http"), ("file:///etc/passwd", "no http"),
                          ("https://shop.example/a b", "no http"), ("ftp://shop.example/a", "no http")):
            with self.subTest(url=url):
                self.refused({**base, "rows": [row(good), row(url)]}, "row 2: .*" + says)
        self.refused({**base, "origins": ["https://shop.example/path"], "rows": [row(good)]}, "is not an origin")
        self.refused({**base, "origins": [], "rows": [row(good)]}, "names no origins")
        for bad, says in (({"amount": 5}, "has no amount"), ({"source": "guess"}, "source is"),
                          ({"method": "GET /x"}, "method is")):
            self.refused({**base, "rows": [{**row(good), **bad}]}, "row 1.*" + says)
        self.refused({**base, "schema": "x402-conformance.advertised/2", "rows": [row(good)]}, "schema")
        self.refused("not json", "not JSON")
        self.refused('{"rows":' + "[" * 100_000, "not JSON")
        # one Python gives up on this while reading, another reads it and finds no list: refused by both
        self.refused("[" * 100_000 + "]" * 100_000, "not JSON|the list must say")
        self.assertEqual(AD.read(json.dumps({**base, "origins": ["HTTPS://Shop.Example:443/"], "rows": [row(good)]}))[0],
                         ["https://shop.example"], "the same origin written another way")
        self.assertIsNone(AD.origin("https://shop.example\\a"), "readers of an address do not agree on a backslash")

    def test_no_listing_no_docs_page_and_no_redirect_target_is_fetched(self) -> None:
        s = self.shop({"/a": paid(EVM), "/moved": (302, {"Location": "/a"})})
        self.command(listed(s, row(s.at + "/a"), row(s.at + "/moved")))
        self.assertEqual([(m, p) for m, p, _ in s.seen], [("GET", "/a"), ("GET", "/moved")])

    def test_no_request_carries_a_payment_or_a_signature(self) -> None:
        s = self.shop({"/a": paid(EVM)})
        self.command(listed(s, row(s.at + "/a")))
        for _, _, headers in s.seen:
            self.assertFalse([h for h in headers if re.search("payment|signature|authorization|cookie", h)], headers)

    def test_a_file_without_rows_is_refused_before_anything_is_sent(self) -> None:
        s = self.shop({"/a": paid(EVM)})
        self.refused(listed(s), "no rows")
        self.refused({"schema": AD.SCHEMA, "origins": [s.at]}, "no rows")
        for flags in (["https://shop.example/a"], ["--method", "POST"], ["--well-known"], ["--unpaid-head"]):
            code, run, err = self.command(listed(s, row(s.at + "/a")), *flags)
            self.assertEqual((code, run), (2, None), f"{flags}: {err}")
        self.assertEqual(s.seen, [])


def page(rel: str) -> str:
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def flat(text: str) -> str:
    return " ".join(text.replace("*", "").split())


class Page(Base):
    def test_the_page_says_why_a_list_made_live_from_the_same_configuration_proves_nothing(self) -> None:
        text = flat(page("docs/ADVERTISED.md"))
        for part in ("A list made anew from the same configuration at the moment of the check proves nothing.",
                     "agrees with the server by construction", "can never fail", "as a step of your release",
                     "Commit the file."):
            self.assertIn(part, text)

    def test_the_page_says_that_a_stale_copy_on_another_site_is_not_seen(self) -> None:
        text = flat(page("docs/ADVERTISED.md").split("## What it does not see")[1])
        self.assertIn("A copy of your list on somebody else's site.", text)
        self.assertIn("still shows last month's price and your own list is right, this check passes", text)

    def test_the_example_file_fits_the_schema_and_passes_against_the_example_server(self) -> None:
        schema, text = json.loads(page("agent/schemas/advertised.schema.json")), page("examples/advertised/advertised.json")
        check = Validator(schema)
        shown = json.loads(re.findall(r"```json\n(.*?)```", page("docs/ADVERTISED.md"), re.S)[0])
        for doc in (json.loads(text), shown):
            self.assertEqual(check.validate(doc), [])
            AD.read(json.dumps(doc))
        self.assertEqual(len(json.loads(text)["rows"]), 3)
        self.assertEqual({r["source"] for r in json.loads(text)["rows"]}, set(AD.SOURCES))
        # what the schema can say and the command refuses is refused by both
        for change in ({"rows": []}, {"rows": shown["rows"] * 51}, {"origins": []}, {"schema": "x"},
                       {"rows": [{**shown["rows"][0], "source": "x"}]}, {"rows": [{**shown["rows"][0], "amount": 5}]}):
            self.assertTrue(check.validate({**shown, **change}), change)
            self.assertRaises(AD.ListRefused, AD.read, json.dumps({**shown, **change}))
        spec = importlib.util.spec_from_file_location("advertised_example", os.path.join(ROOT, "examples/advertised/server.py"))
        assert spec is not None and spec.loader is not None
        seller = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(seller)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), seller.Seller)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        here = text.replace("127.0.0.1:4021", f"127.0.0.1:{srv.server_address[1]}")
        code, run, err = self.command(here, "--fail-on-error")
        self.assertEqual((code, [r["result"] for r in self.rows_of(run)]), (0, ["pass"] * 3), err)
        self.assertEqual(self.command(here.replace('"2000"', '"1000"'), "--fail-on-error")[0], 1, "an old price")

    def test_the_catalogue_the_register_the_fixes_and_the_proposal_hold_p17(self) -> None:
        entry = {c["id"]: c for c in json.loads(page("agent/catalog.json"))["checks"]}["P17"]
        self.assertEqual((entry["profile"], entry["listing"]), ("resilience", False))
        self.assertIn("P17", [c["id"] for c in json.loads(page("docs/check-ids.json"))["ids"]])
        self.assertIn("\n## P17\n", page("docs/FIXES.md"))
        self.assertIn("| P17 |", page("docs/SPEC.md"))
        proposal = page("docs/proposals/checks/P17.md")
        for part in ("## Reading of the specification", "## The reproduced failure", "## Where to object"):
            self.assertIn(part, proposal)

    def test_p17_decides_no_listing_and_is_in_no_hosted_or_external_run(self) -> None:
        self.assertIs(S.CATALOG["P17"]["listing"], False)
        entry = {c["id"]: c for c in json.loads(page("agent/catalog.json"))["checks"]}["P17"]
        self.assertEqual(entry["route"]["hosted"], [])
        for folder, ends in (("ts/mcp/src", ".ts"), ("deploy/cloudflare/mcp-container/src", "js")):
            for name in os.listdir(os.path.join(ROOT, folder)):
                if name.endswith(ends):
                    self.assertNotRegex(page(f"{folder}/{name}"), r"\bP17\b|--advertised", name)
        for rel in ("tools/url_run.py", "tools/maintainer_run.py", "tools/run_queue.py", "tools/merchant_rows.py",
                    "action.yml"):
            self.assertNotRegex(page(rel), r"\bP17\b|--advertised|x402conf\.advertised", rel)

    def test_the_ci_step_on_the_page_carries_fail_on_error_and_the_page_says_why(self) -> None:
        text = page("docs/ADVERTISED.md")
        blocks = re.findall(r"```yaml\n(.*?)```", text, re.S)
        steps = [x for b in blocks for x in b.splitlines() if "x402conf resource" in x]
        self.assertEqual(len(steps), 1)
        self.assertIn("--advertised", steps[0])
        self.assertIn("--fail-on-error", steps[0])
        self.assertIn("Without it the command ends with 0 even when a row fails", flat(text))


if __name__ == "__main__":
    unittest.main()
