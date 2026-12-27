"""XC-325: tools/release_verify.py against registries of this test's own on 127.0.0.1: a small PyPI, a small npm and an image
registry that hold three packages made here. Nothing is published, and nothing leaves this machine."""
from __future__ import annotations

import base64
import contextlib
import hashlib
import importlib
import io
import json
import os
import shutil
import sys
import tarfile
import tempfile
import threading
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
V = importlib.import_module("release_verify")
IDS = ["P1", "R0", "R1"]
DIGEST = "sha256:" + "ab" * 32
SERVER = """#!/usr/bin/env node
if (process.argv[2] === "--version") { console.log("%s"); process.exit(0); }
let t = "";
process.stdin.on("data", (d) => {
  t += d;
  for (let i; (i = t.indexOf("\\n")) >= 0;) {
    const m = JSON.parse(t.slice(0, i));
    t = t.slice(i + 1);
    const say = (result) => console.log(JSON.stringify({ jsonrpc: "2.0", id: m.id, result }));
    if (m.id === 1) say({});
    if (m.id === 2) say({ contents: [{ text: JSON.stringify({ checks: %s }) }] });
  }
});
"""


def wheel(says: str) -> bytes:
    """x402-conformance 9.9.9 in a few lines, whose command says the version `says`."""
    info = "x402_conformance-9.9.9.dist-info/"
    files = {"x402conf_double.py": "import sys\ndef main():\n"
                                   f"    print('{says}' if '--version' in sys.argv else 'demo: pass')\n",
             info + "METADATA": "Metadata-Version: 2.1\nName: x402-conformance\nVersion: 9.9.9\n",
             info + "WHEEL": "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
             info + "entry_points.txt": "[console_scripts]\nx402conf = x402conf_double:main\n"}
    record = f"{info}RECORD,,\n"
    for n, t in files.items():
        digest = base64.urlsafe_b64encode(hashlib.sha256(t.encode()).digest()).rstrip(b"=").decode()
        record += f"{n},sha256={digest},{len(t)}\n"
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, t in {**files, info + "RECORD": record}.items():
            z.writestr(n, t)
    return b.getvalue()


def tarball(name: str, command: str, script: str) -> bytes:
    b = io.BytesIO()
    with tarfile.open(fileobj=b, mode="w:gz") as t:
        for n, text in (("package/package.json", json.dumps({"name": name, "version": "9.9.9", "bin": {command: "bin.js"}})),
                        ("package/bin.js", script)):
            i = tarfile.TarInfo(n)
            i.size, i.mode = len(text), 0o755
            t.addfile(i, io.BytesIO(text.encode()))
    return b.getvalue()


class Registries:
    """All three at one address. `seen` holds each request's method and path."""

    def __init__(self, ids: list[str], says: str) -> None:
        svm = "#!/usr/bin/env node\nconsole.log(process.argv[2] === '--version' ? '9.9.9' : 'demo: pass');\n"
        self.files = {"x402_conformance-9.9.9-py3-none-any.whl": wheel(says),
                      "x402-conformance-svm-9.9.9.tgz": tarball(V.SVM, "x402conf-svm", svm),
                      "x402-conformance-mcp-9.9.9.tgz": tarball(
                          V.MCP, V.MCP, SERVER % ("9.9.9", json.dumps([{"id": i} for i in ids])))}
        self.digest, self.no_token = DIGEST, False
        self.seen: list[str] = []
        own = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a: Any) -> None: ...

            def do_GET(self) -> None:
                own.seen.append(f"{self.command} {self.path}")
                body, more = own.answer(self.path)
                self.send_response(200 if body is not None else 404)
                for k, v in {"content-length": str(len(body or b"")), **more}.items():
                    self.send_header(k, v)
                self.end_headers()
                if self.command == "GET":
                    self.wfile.write(body or b"")

            do_HEAD = do_GET

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_port}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def answer(self, path: str) -> tuple[bytes | None, dict[str, str]]:
        whl = next(iter(self.files))
        if path.startswith("/files/"):
            return self.files.get(path[7:]), {"content-type": "application/octet-stream"}
        if path == f"/pypi/{V.PY}/9.9.9/json":
            return json.dumps({"urls": [{"filename": whl, "url": f"{self.url}/files/{whl}"}]}).encode(), {}
        if path == f"/simple/{V.PY}/":
            return f'<a href="{self.url}/files/{whl}">{whl}</a>'.encode(), {"content-type": "text/html"}
        for p in (V.SVM, V.MCP):
            name = f"{p}-9.9.9.tgz"
            one = {"name": p, "version": "9.9.9", "bin": {"x402conf-svm" if p == V.SVM else p: "bin.js"}, "dist": {
                "tarball": f"{self.url}/files/{name}",
                "integrity": "sha512-" + base64.b64encode(hashlib.sha512(self.files[name]).digest()).decode()}}
            if path == f"/{p}/9.9.9":
                return json.dumps(one).encode(), {}
            if path == f"/{p}":
                return json.dumps({"name": p, "dist-tags": {"latest": "9.9.9"}, "versions": {"9.9.9": one}}).encode(), {}
        if path.startswith("/token?") and not self.no_token:
            return b'{"token": "anybody"}', {}
        if path == "/v2/atsp-protocol/x402-conformance/manifests/9.9.9":
            return b"{}", {"docker-content-digest": self.digest}
        return None, {}


class ReleaseVerify(unittest.TestCase):
    def verify(self, *, says: str = "9.9.9", ids: list[str] = IDS, other: str = "") -> tuple[int, str, Registries]:
        d = tempfile.mkdtemp(prefix="x402-release-")
        self.addCleanup(shutil.rmtree, d, True)
        r = Registries(ids, says)
        self.addCleanup(r.httpd.server_close)
        self.addCleanup(r.httpd.shutdown)
        files = [{"name": n, "sha256": hashlib.sha256(b).hexdigest(), "where": "pypi" if n.endswith(".whl") else "npm"}
                 for n, b in r.files.items()]
        if other == "image":
            r.digest = "sha256:" + "cd" * 32
        for f in files:
            if f["name"].startswith(other or "none"):
                f["sha256"] = "0" * 64
        image = {"ref": "ghcr.io/atsp-protocol/x402-conformance", "digest": DIGEST}
        sums = {"release": "v9.9.9", "files": files, "images": [] if other == "no image" else [image]}
        r.no_token = other == "no token"
        if other == "another tree":   # a package of the same name on PYTHONPATH, as `PYTHONPATH=src` gives it
            Path(d, "tree").mkdir()
            Path(d, "tree", "x402conf_double.py").write_text("def main():\n    print('1.2.3')\n", encoding="utf-8")
        for name, doc in (("sums.json", sums), ("ids.json", {"ids": [{"id": i} for i in IDS]})):
            Path(d, name).write_text(json.dumps(doc), encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        clean = {"PIP_CONFIG_FILE": os.devnull, "npm_config_userconfig": os.devnull, "npm_config_update_notifier": "false"}
        if other == "another tree":
            clean["PYTHONPATH"] = os.path.join(d, "tree")
        with mock.patch.dict(os.environ, clean), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = V.main(["v9.9.9", "--sums", os.path.join(d, "sums.json"), "--ids", os.path.join(d, "ids.json"),
                         "--pypi", r.url, "--npm", r.url, "--image", r.url])
        return rc, out.getvalue() + err.getvalue(), r

    def failed(self, said: str) -> list[str]:
        return [x for x in said.split("\n") if x.startswith("FAIL")]

    def test_a_published_version_other_than_the_tag_fails(self) -> None:
        rc, said, _ = self.verify(says="9.9.8")
        self.assertEqual((rc, self.failed(said)), (1, ["FAIL x402conf --version says '9.9.8', the tag 9.9.9"]), said)

    def test_a_published_catalogue_other_than_the_tags_fails(self) -> None:
        rc, said, _ = self.verify(ids=["P1", "R0", "R99"])
        self.assertEqual(rc, 1, said)
        self.assertEqual(self.failed(said), [f"FAIL the catalogue that {V.MCP} serves lacks ['R1'] and has ['R99'] beside the "
                                             "tag's checks"])

    def test_an_artifact_whose_hash_differs_from_the_manifest_fails(self) -> None:
        for other in ("x402_conformance", V.SVM, V.MCP, "image"):
            with self.subTest(other):
                rc, said, r = self.verify(other=other)
                self.assertEqual((rc, len(self.failed(said))), (1, 1), said)
                self.assertIn("the manifest says", self.failed(said)[0])
                if other in (V.SVM, V.MCP):
                    self.assertNotIn(f"npm installs {other}@", said, "what differs is not installed, nor started")

    def test_a_matching_release_passes_every_check(self) -> None:
        rc, said, _ = self.verify()
        self.assertEqual((rc, self.failed(said)), (0, []), said)
        self.assertIn("release_verify: v9.9.9 is complete", said)
        self.assertEqual(said.count("ok   "), 16, said)

    def test_a_manifest_that_lists_no_image_is_not_complete(self) -> None:
        rc, said, _ = self.verify(other="no image")
        self.assertEqual((rc, self.failed(said)), (1, ["FAIL the manifest lists no image"]), said)

    def test_a_registry_that_gives_no_token_is_no_verdict(self) -> None:
        rc, said, _ = self.verify(other="no token")
        self.assertEqual(rc, 2, said)
        self.assertIn("NOT RUN", said)

    def test_what_is_started_is_the_installed_package_and_no_other_on_the_path(self) -> None:
        rc, said, _ = self.verify(other="another tree")
        self.assertEqual((rc, self.failed(said)), (0, []), said)

    def test_a_server_that_never_answers_ends_the_question(self) -> None:
        with tempfile.TemporaryDirectory() as d, mock.patch.object(V, "ANSWER_S", 1):
            self.assertEqual(V.catalogue_of([sys.executable, "-c", "import time; time.sleep(60)"], d), set())

    def test_the_test_uses_local_registry_doubles_and_publishes_nothing(self) -> None:
        asked: list[str] = []
        real = V.urllib.request.urlopen

        def watched(q: Any, *a: Any, **k: Any) -> Any:
            asked.append(q.full_url)
            return real(q, *a, **k)

        with mock.patch.object(V.urllib.request, "urlopen", watched):
            rc, said, r = self.verify()
        self.assertEqual(rc, 0, said)
        self.assertTrue(asked and all(u.startswith("http://127.0.0.1:") for u in asked), asked)
        self.assertEqual({x.split()[0] for x in r.seen}, {"GET", "HEAD"}, "no request that changes anything")
        text = (ROOT / "tools" / "release_verify.py").read_text(encoding="utf-8")
        self.assertNotRegex(text, r"npm\W+publish|twine|docker\W+(push|pull|run)|method=\"(POST|PUT|DELETE)\"")

    def test_a_registry_that_is_down_or_another_manifest_is_no_verdict(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            sums = os.path.join(d, "s.json")
            Path(sums).write_text(json.dumps({"release": "v9.9.8", "files": []}), encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(V.main(["v9.9.9", "--sums", sums]), 2)
            self.assertIn("NOT RUN", err.getvalue())
        with mock.patch.object(V.time, "sleep"), self.assertRaises(V.NotRun):
            V.get("http://127.0.0.1:1/")


if __name__ == "__main__":
    unittest.main()
