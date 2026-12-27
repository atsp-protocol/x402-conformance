"""resource --openapi: where a seller's own lists of paid routes differ is a note. No text of x402 gives an OpenAPI file payment
terms, so it fails nothing. Loopback servers of our own."""
from __future__ import annotations

import base64
import contextlib
import http.server
import io
import json
import threading
import time
import unittest
from collections.abc import Iterator
from typing import Any

from x402conf import cli
from x402conf.openapi_note import FAR, Templates, compare, paid_paths

OFFER = {"scheme": "exact", "network": "eip155:84532", "amount": "1000", "maxTimeoutSeconds": 60,
         "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e", "payTo": "0x209693Bc6afc0C5328bA36FaF03C514EF312287C",
         "extra": {"name": "USDC", "version": "2"}}
PAID, FREE = {"get": {"responses": {"200": {}, "402": {}}}}, {"get": {"responses": {"200": {}}}}


@contextlib.contextmanager
def seller(openapi: bytes | None, listed: list[str]) -> Iterator[tuple[str, list[str]]]:
    seen: list[str] = []

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a: object) -> None: ...

        def do_GET(self) -> None:
            seen.append(self.path)
            url, code, out, head = f"http://127.0.0.1:{self.server.server_address[1]}", 200, b"{}", {}
            if self.path == "/openapi.json":
                code, out = (404, b"no") if openapi is None else (200, openapi)
            elif self.path == "/.well-known/x402":
                out = json.dumps({"x402Version": 2, "resources": [url + p for p in listed]}).encode()
            else:
                code, out = 402, json.dumps({"x402Version": 2, "error": "payment required", "accepts": [OFFER],
                                             "resource": {"url": url + self.path, "description": "d",
                                                          "mimeType": "text/plain"}}).encode()
                head["PAYMENT-REQUIRED"] = base64.b64encode(out).decode()
            self.send_response(code)
            for k, v in {**head, "content-type": "application/json", "content-length": str(len(out))}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(out)

    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{s.server_address[1]}", seen
    finally:
        s.shutdown()
        s.server_close()


def run(*argv: str) -> tuple[int, dict[str, Any], str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = cli.main(["resource", *argv, "--fail-on-error"])
    return rc, json.loads(out.getvalue()), err.getvalue()


class Note(unittest.TestCase):
    def entry(self, doc: Any, listed: list[str], *more: str,
              path: str = "/items/7") -> tuple[dict[str, Any], int, list[str], str]:
        with seller(doc if doc is None or isinstance(doc, bytes) else json.dumps(doc).encode(), listed) as (url, seen):
            rc, d, err = run(url + path, "--openapi", *more)
        self.assertEqual(len(d["openapi"]), 1)
        return d["openapi"][0], rc, seen, err

    def test_lists_that_agree_and_lists_that_differ(self) -> None:
        paths = {"/items/{id}": PAID, "/free": FREE}
        e, rc, seen, _ = self.entry({"paths": paths}, ["/items/7"], "--well-known")
        self.assertEqual((e["read"], e["paid_operations"]), (True, 1))
        self.assertEqual(e["note"], "the file, /.well-known/x402 and the live answer name the same paid routes")
        self.assertEqual((rc, seen.count("/openapi.json")), (0, 1))
        e, rc, _, err = self.entry({"paths": {**paths, "/report": PAID}}, ["/items/7", "/old"], "--well-known")
        self.assertEqual(e["only_in_openapi"], {"count": 1, "paths": ["/report"]})
        self.assertEqual(e["only_in_the_manifest"], {"count": 1, "paths": ["/old"]})
        self.assertTrue(e["note"].startswith("the file, /.well-known/x402 and the live answer differ: "), e)
        self.assertEqual(rc, 0, "a note fails nothing, with --fail-on-error too")
        self.assertIn("x402conf resource: note, ", err)

    def test_the_live_answer_against_the_file(self) -> None:
        for paths, said in (({"/other": PAID}, "the paid address is not in the file"),
                            ({"/items/{id}": FREE}, "the paid address is in the file, and no 402 is declared for it")):
            e, rc, seen, _ = self.entry({"paths": paths}, [])
            self.assertEqual((e["paid_address"], rc), (said, 0))
            self.assertIn(said, e["note"])
            self.assertNotIn("only_in_openapi", e, "the manifest was not asked for, so nothing is said of it")
            self.assertNotIn("/.well-known/x402", seen)

    def test_no_file_is_owed_and_nothing_a_seller_serves_breaks_the_run(self) -> None:
        for doc, why in ((None, "the address answered 404"), (b"<!doctype html><p>", "an HTML page came"),
                         (b"[1]", "what came is no JSON object")):
            e, rc, _, _ = self.entry(doc, [])
            self.assertEqual((e["read"], e["reason"], rc), (False, why + "; no such file is owed", 0))
        for odd in ({}, {"paths": []}, {"paths": {"x": 1, "/a": 2, "/items/{id}": {"get": {"responses": [402]}}}},
                    {"paths": {"/a": {"get": 1}}, "servers": [1, {"url": 5}, {"url": "http://[::1"}]}):
            e, rc, _, _ = self.entry(odd, ["/items/7"], "--well-known")
            self.assertEqual((e["read"], e["paid_operations"], rc), (True, 0, 0), odd)

    def test_without_the_option_the_file_is_not_asked(self) -> None:
        with seller(b"{}", []) as (url, seen):
            _, d, _ = run(url + "/paid", "--well-known")
        self.assertNotIn("openapi", d)
        self.assertNotIn("/openapi.json", seen)

    def test_a_base_path_and_a_name_in_the_path(self) -> None:
        o = "https://a.example"
        self.assertEqual(paid_paths({"servers": [{"url": "/v1"}], "paths": {"/r": PAID}}, o), ({"/v1/r": {"GET"}}, False))
        elsewhere = {"servers": [{"url": "https://b.example/v1"}], "paths": {"/r": PAID}}
        self.assertEqual(paid_paths(elsewhere, o)[0], {"/r": {"GET"}})
        t = Templates(["/items/{id}", "/items/new"])
        self.assertEqual((t.matching("/items/7"), t.matching("/items/new")), (["/items/{id}"], ["/items/new"]))
        for no in ("/items", "/items/", "/items/7/8", "/item/7"):
            self.assertEqual(t.matching(no), [], no)

    def test_it_says_what_was_compared_and_no_more(self) -> None:
        at, both = "https://a.example/items/7", {"paths": {"/items/{id}": PAID, "/x": PAID, "/y": PAID}}
        e = compare({"paths": {"/items/{id}": PAID}}, at, "GET", 200, None)
        self.assertIn("declares a 402 for the paid address, and it answered 200", e["note"])
        e = compare(both, at, "GET", 402, None)
        self.assertEqual(e["note"], "the file and the live answer say the same of this one address; "
                                    "no other route was compared")
        # the one that declares the 402 counts, whichever stands first; and an encoded path is one path in all three
        e = compare({"paths": {"/{kind}/7": FREE, "/items/{id}": PAID}}, at, "GET", 402, None)
        self.assertEqual(e["paid_address"], "the file declares a 402 for the paid address")
        e = compare({"paths": {"/a%20b": PAID}}, "https://a.example/a%20b", "GET", 402, {"resources": ["https://a.example/a%20b"]})
        self.assertNotIn("differ", e["note"])

    def test_long_lists_are_read_in_part_say_so_and_take_no_time(self) -> None:
        at = "https://a.example/z/9"
        doc = {"paths": {**{f"/p{i}/{{id}}": PAID for i in range(FAR)}, "/z/{id}": PAID}}
        e = compare(doc, at, "GET", 402, None)
        self.assertEqual(e["paid_address"], "the paid address was not found in what was read of the file")
        self.assertIn("read in part", e["note"])
        shapes = {"/" + "/".join(f"{{a{k}}}" if i >> k & 1 else f"s{i}" for k in range(11)): PAID for i in range(1, FAR)}
        manifest = {"resources": [f"https://a.example/{'/'.join('x' * 11)}{i}" for i in range(20_000)]}
        started = time.monotonic()
        e = compare({"paths": shapes}, at, "GET", 402, manifest)
        self.assertLess(time.monotonic() - started, 5)
        self.assertIn("read_in_part", e)


if __name__ == "__main__":
    unittest.main()
