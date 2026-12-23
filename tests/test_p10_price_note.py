"""XC-404: P10 says when it compared no price, on manifests of our own and a loopback server."""
from __future__ import annotations

import base64
import contextlib
import copy
import http.server
import io
import json
import threading
import unittest
from typing import Any

from x402conf import cli
from x402conf import discovery as D

URL = "https://shop.example/api/report"
OFFER: dict[str, Any] = {
    "scheme": "exact", "network": "eip155:84532", "amount": "1000", "maxTimeoutSeconds": 60,
    "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e", "payTo": "0x209693Bc6afc0C5328bA36FaF03C514EF312287C",
    "extra": {"name": "USDC", "version": "2"}}
TERMS = {k: OFFER[k] for k in ("scheme", "network", "asset", "payTo")}
VALUE = "secret-value-77"


def p10(resources: list[Any], live: list[Any] | None = None, **top: Any) -> dict[str, Any]:
    doc = {"x402Version": 2, "resources": resources, **top}
    wk = {"url": "https://shop.example/.well-known/x402", "status": 200, "doc": doc}
    out = D.check_well_known(wk, URL, [OFFER] if live is None else live)
    assert len(out) == 1
    return dict(out[0])


def entry(accepts: Any = None, **more: Any) -> dict[str, Any]:
    return {"url": URL, **({} if accepts is None else {"accepts": accepts}), **more}


class Shop:
    """A paid route and a root manifest whose only price is a dollar figure."""

    def __init__(self, manifest: dict[str, Any]) -> None:
        shop = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a: object) -> None:
                pass

            def do_GET(self) -> None:
                if self.path == "/paid":
                    pr = {"x402Version": 2, "error": "payment required", "accepts": [OFFER],
                          "resource": {"url": shop.url + "/paid", "description": "d", "mimeType": "text/plain"}}
                    body, status = json.dumps(pr).encode(), 402
                else:
                    body, status = json.dumps(shop.manifest).encode(), 200
                self.send_response(status)
                if status == 402:
                    self.send_header("PAYMENT-REQUIRED", base64.b64encode(body).decode())
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.manifest = manifest
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()


class PriceNote(unittest.TestCase):
    def test_a_manifest_with_an_atomic_amount_gives_no_note(self) -> None:
        right = p10([entry([{**TERMS, "amount": "1000"}])])
        self.assertTrue(right["pass"], right["detail"])
        self.assertNotIn("note", right["detail"])
        # a wrong amount was compared too, and so was one that stands beside a dollar figure
        self.assertNotIn("note", p10([entry([{**TERMS, "amount": "1"}])])["detail"])
        self.assertNotIn("note", p10([entry([{**TERMS, "amount": "1000", "priceUsd": "0.001"}])])["detail"])
        # no live terms were read: there was nothing to compare with, and the 402's own checks say so
        self.assertNotIn("note", p10([URL], live=[])["detail"])

    def test_a_price_in_a_form_that_is_not_compared_is_named_in_a_note(self) -> None:
        for name in ("priceUsd", "priceUsdc", "price", "usd", "amountAtomic", "maxAmountRequired"):
            for where, r in (("entry", p10([entry(**{name: "0.01"})])), ("terms", p10([entry([{**TERMS, name: "1000"}])])),
                             ("top", p10([URL], **{name: 1}))):
                with self.subTest(name=name, where=where):
                    self.assertIn(f"in a form that is not compared ({name});", r["detail"]["note"])
        for bad in (1000, "0.01", "$1", "1000 ", None, ["1000"]):
            with self.subTest(amount=bad):
                self.assertIn("(amount);", p10([entry([{**TERMS, "amount": bad}])])["detail"]["note"])
        # an amount that could be compared, in terms no live offer matches: the note does not blame its form
        other = p10([entry([{**TERMS, "network": "eip155:1", "amount": "1000"}])])
        self.assertFalse(other["pass"])
        self.assertIn("match no live offer", other["detail"]["note"])
        # one set of terms matches and one does not: the reason is looked for in the one that matches
        stale = {**TERMS, "network": "eip155:1", "amount": "1000", "price": "1"}
        both = p10([entry([stale, {**TERMS, "priceUsd": "0.001"}])])["detail"]
        self.assertEqual([t["matches_live_offer"] for t in both["terms_compared"]], [False, True])
        self.assertIn("in a form that is not compared (priceUsd);", both["note"])
        self.assertIn("(amount);", p10([entry([stale, {**TERMS, "amount": 1000}])])["detail"]["note"])
        self.assertIn("that match a live offer state none", p10([entry([stale, TERMS])])["detail"]["note"])

    def test_a_paid_url_listed_as_a_bare_string_gives_the_note_that_no_price_is_stated(self) -> None:
        for r in (p10([URL]), p10([entry()]), p10([entry([TERMS])]),
                  p10([URL, {"url": "https://shop.example/other", "priceUsd": "1"}])):
            self.assertIn("the manifest states none for this URL", r["detail"]["note"])

    def test_the_note_changes_neither_the_verdict_nor_the_exit_code(self) -> None:
        for r in (p10([URL]), p10([entry(priceUsd="9999")]), p10([entry([{**TERMS, "amount": 5}])])):
            self.assertEqual((r["pass"], r["severity"], r["detail"]["problems"]), (True, "warning", []))
        bad = p10(["https://shop.example/other"])
        self.assertEqual((bad["pass"], bad["severity"], len(bad["detail"]["problems"])), (False, "warning", 1))
        self.assertIn("note", bad["detail"])
        rcs = [self.run_shop(m)[0] for m in ({"priceUsd": "0.001"}, {"accepts": [{**TERMS, "amount": "1000"}]})]
        self.assertEqual(rcs, [0, 0])

    def test_the_note_repeats_no_text_of_the_manifest_but_the_names_of_known_fields(self) -> None:
        r = p10([entry([{**TERMS, "amount": VALUE, "price": {VALUE: VALUE}, "cost_" + VALUE: "1"}], usd=VALUE,
                       **{VALUE: "1"})], priceUsd=VALUE, **{"fee_" + VALUE: 1})
        self.assertIn("(priceUsd, price, usd, amount);", r["detail"]["note"])
        self.assertNotIn(VALUE, r["detail"]["note"])

    def test_the_note_is_in_the_command_line_s_text_and_in_the_report(self) -> None:
        rc, out, err = self.run_shop({"priceUsd": "0.001"})
        run = json.loads(out)["results"][0]
        row = next(c for c in run["checks"] if c["check"].split()[0] == "P10")
        self.assertIn("(priceUsd);", row["detail"]["note"])
        self.assertIn(row["detail"]["note"], err)
        self.assertRegex(err, r"(?m)^P10 \((pass|fail)\), note: no price was compared")
        rep = cli.make_report("resource-402", run["target"], run["checks"])
        self.assertEqual([r["detail"]["note"] for r in rep["results"] if r["check"].startswith("P10 ")],
                         [row["detail"]["note"]])
        self.assertNotIn("note:", self.run_shop({"accepts": [{**TERMS, "amount": "1000"}]})[2])

    def run_shop(self, terms: dict[str, Any]) -> tuple[int, str, str]:
        shop = Shop({})
        self.addCleanup(shop.close)
        shop.manifest = {"x402Version": 2, "resources": [{"url": shop.url + "/paid", **copy.deepcopy(terms)}]}
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main(["resource", shop.url + "/paid", "--well-known", "--min-interval", "0"])
        return rc, out.getvalue(), err.getvalue()


if __name__ == "__main__":
    unittest.main()
