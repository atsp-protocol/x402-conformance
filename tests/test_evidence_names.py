"""Evidence file names of 'x402conf live --evidence'.

The name of a facilitator's saved /supported body came from its URL with '/' turned into '_': 'https://h/a/b' and
'https://h/a_b' wrote the same file, and a backslash in the URL went into the name. A name is now the host's safe
characters plus a hash of the full URL, and supported-index.json maps each name to its URL."""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from x402conf import cli as C  # noqa: E402


class Names(unittest.TestCase):
    def test_urls_that_collided_get_two_names(self) -> None:
        a, b = C.supported_evidence_name("https://h.example/a/b"), C.supported_evidence_name("https://h.example/a_b")
        self.assertNotEqual(a, b)

    def test_a_name_holds_only_safe_characters(self) -> None:
        for url in ("https://h.example/a\\b", "https://h.example/../../x", "https://user:pw@h.example:8443/p?q=1#f"):
            with self.subTest(url=url):
                n = C.supported_evidence_name(url)
                self.assertRegex(n, r"^supported-[a-z0-9.-]{1,64}-[0-9a-f]{16}\.json$")
                self.assertNotIn("pw", n)

    def test_the_same_url_gets_the_same_name(self) -> None:
        self.assertEqual(C.supported_evidence_name("https://h.example/x"), C.supported_evidence_name("https://h.example/x"))


class Run(unittest.TestCase):
    def test_a_live_run_writes_one_body_per_url_and_an_index(self) -> None:
        body = json.dumps({"kinds": [{"x402Version": 2, "scheme": "exact", "network": "eip155:84532"}], "extensions": [],
                           "signers": {"eip155:*": ["0x1111111111111111111111111111111111111111"]}}).encode()

        class R:
            status = 200
            headers = {"content-type": "application/json"}

            def read(self, n: int = -1) -> bytes:
                return body

            def __enter__(self) -> "R":
                return self

            def __exit__(self, *a: object) -> None:
                return None

        targets = ["https://h.example/a/b", "https://h.example/a_b"]
        with tempfile.TemporaryDirectory() as d:
            ev = os.path.join(d, "ev")
            runs = [C.H.run_live(t, opener=lambda req, timeout: R()) for t in targets]
            names = C.write_supported_evidence(ev, runs)
            self.assertEqual(len(set(names.values())), 2)
            index = json.load(open(os.path.join(ev, "supported-index.json")))
            self.assertEqual(sorted(index.values()), sorted(targets))
            for name in index:
                self.assertTrue(os.path.isfile(os.path.join(ev, name)))


    def test_no_password_or_query_value_reaches_the_evidence_folder(self) -> None:
        # the index maps names back to URLs; it must not carry a URL's userinfo or query values (the name hashes the
        # full URL, so two URLs still never share a file)
        target = "https://user:secretpw@fac.example/supported?api_key=SECRETKEY#frag"
        with tempfile.TemporaryDirectory() as d:
            names = C.write_supported_evidence(d, [{"target": target, "raw": b"{}"}])
            files = os.listdir(d)
            for fn in files:
                self.assertNotIn("secretpw", fn)
                self.assertNotIn("SECRETKEY", fn)
                with open(os.path.join(d, fn), encoding="utf-8", errors="replace") as f:
                    body = f.read()
                self.assertNotIn("secretpw", body, fn)
                self.assertNotIn("SECRETKEY", body, fn)
            with open(os.path.join(d, C.SUPPORTED_INDEX), encoding="utf-8") as f:
                index = json.load(f)
        self.assertEqual(list(index.values()), ["https://fac.example/supported?<query elided>"])
        self.assertEqual(names[target], C.supported_evidence_name(target))
        self.assertNotEqual(C.supported_evidence_name(target), C.supported_evidence_name("https://fac.example/supported"))


if __name__ == "__main__":
    unittest.main()
