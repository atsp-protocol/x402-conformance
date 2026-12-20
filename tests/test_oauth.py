"""XC-309: OAuth 2.1 sign-in on the hosted MCP surface, beside anonymous access (ts/mcp/src/oauth.ts).

The built hosted server (ts/mcp/dist/src/http.js) runs on loopback with sign-in configured against a loopback
identity-provider double that plays GitHub (authorize, token, user). The test is the client: it registers, signs in
with PKCE, exchanges the code and calls /mcp. A missing tool (node, a build) fails, never skips.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import shutil
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "ts" / "mcp" / "dist" / "src"
ALLOWED = "http://127.0.0.1:53682/callback"
SECRET = "gh-client-secret-" + "s" * 24
SIGNING = "signing-key-" + "k" * 40

SERVER = """
import { createServer } from "node:http";
const [dist, issuerPort, idp, allow, secret, signing, oauthOn] = process.argv.slice(2);
// behind the front Worker the caller's address is CF-Connecting-IP; each test sends its own, so the per-address
// limit of the server counts each test apart
process.env.TRUST_PROXY = "cloudflare";
const http = await import(dist + "/http.js");
const oauth = await import(dist + "/oauth.js");
const issuer = "http://127.0.0.1:" + issuerPort;
if (oauthOn === "on") http.setOAuth(oauth.oauthConfigFromEnv({
  OAUTH_ISSUER: issuer, OAUTH_GITHUB_CLIENT_ID: "gh-client-id", OAUTH_GITHUB_CLIENT_SECRET: secret,
  OAUTH_SIGNING_KEY: signing, OAUTH_REDIRECT_ALLOW: allow,
  OAUTH_GITHUB_AUTHORIZE_URL: idp + "/login/oauth/authorize", OAUTH_GITHUB_TOKEN_URL: idp + "/login/oauth/access_token",
  OAUTH_GITHUB_USER_URL: idp + "/user" }));
const srv = createServer(http.handler);
srv.listen(Number(issuerPort), "127.0.0.1", () => console.log("ready " + issuer));
"""


def free_port() -> int:
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class IdP(BaseHTTPRequestHandler):
    """GitHub, as the server sees it: authorize redirects back with a code; the code buys a token; the token a user."""
    codes: dict = {}
    tokens: set = set()

    def _json(self, code: int, doc) -> None:
        raw = json.dumps(doc).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        u = urllib.parse.urlparse(self.path)
        q = dict(urllib.parse.parse_qsl(u.query))
        if u.path == "/login/oauth/authorize":
            code = "ghcode-" + secrets.token_hex(8)
            IdP.codes[code] = q["redirect_uri"]
            self.send_response(302)
            self.send_header("Location", q["redirect_uri"] + "?" + urllib.parse.urlencode({"code": code, "state": q["state"]}))
            self.end_headers()
        elif u.path == "/user":
            tok = self.headers.get("Authorization", "").removeprefix("Bearer ")
            self._json(200 if tok in IdP.tokens else 401, {"login": "octo-tester", "id": 4242} if tok in IdP.tokens else {})
        else:
            self._json(404, {})

    def do_POST(self) -> None:
        n = int(self.headers.get("Content-Length", "0"))
        doc = json.loads(self.rfile.read(n) or b"{}")
        if self.path == "/login/oauth/access_token" and doc.get("client_secret") == SECRET and doc.get("code") in IdP.codes:
            IdP.codes.pop(doc["code"])
            tok = "ghtoken-" + secrets.token_hex(8)
            IdP.tokens.add(tok)
            self._json(200, {"access_token": tok, "token_type": "bearer"})
        else:
            self._json(400, {"error": "bad_verification_code"})

    def log_message(self, *a) -> None:
        pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):  # every redirect is read, never followed
        return None


OPENER = urllib.request.build_opener(NoRedirect)
CLIENT = {"ip": "10.0.0.1"}


def call(method: str, url: str, body=None, headers=None, form=False):
    data = None
    h = {"CF-Connecting-IP": CLIENT["ip"], **(headers or {})}
    if body is not None:
        data = urllib.parse.urlencode(body).encode() if form else json.dumps(body).encode()
        h["Content-Type"] = "application/x-www-form-urlencoded" if form else "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=h)
    try:
        r = OPENER.open(req, timeout=30)
        return r.status, r.headers, r.read()  # header names are case-insensitive here
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


def verifier_and_challenge() -> tuple[str, str]:
    v = base64.urlsafe_b64encode(os.urandom(40)).rstrip(b"=").decode()
    return v, base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()


class Server:
    def __init__(self, oauth: bool, idp: str):
        if not shutil.which("node"):
            raise AssertionError("node is required")
        if not (DIST / "http.js").exists() or not (DIST / "oauth.js").exists():
            raise AssertionError("build ts/mcp first (cd ts/mcp && npm ci && npm run build)")
        self.dir = tempfile.mkdtemp()
        script = os.path.join(self.dir, "server.mjs")
        with open(script, "w", encoding="utf-8") as f:
            f.write(SERVER)
        self.port = free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        self.out = open(os.path.join(self.dir, "log.txt"), "w+", encoding="utf-8")
        self.proc = subprocess.Popen(["node", script, "file://" + str(DIST), str(self.port), idp, ALLOWED, SECRET,
                                      SIGNING, "on" if oauth else "off"],
                                     stdout=self.out, stderr=subprocess.STDOUT, text=True,
                                     env={**os.environ, "NODE_DEBUG": "", "DEBUG": ""})
        import time
        for _ in range(200):
            self.out.flush()
            if "ready" in Path(self.out.name).read_text("utf-8"):
                return
            if self.proc.poll() is not None:
                break
            time.sleep(0.05)
        raise AssertionError("the server did not start: " + Path(self.out.name).read_text("utf-8"))

    def log(self) -> str:
        self.out.flush()
        return Path(self.out.name).read_text("utf-8")

    def stop(self) -> None:
        self.proc.terminate()
        self.proc.wait(timeout=10)
        self.out.close()


class OAuth(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.idp_srv = ThreadingHTTPServer(("127.0.0.1", 0), IdP)
        threading.Thread(target=cls.idp_srv.serve_forever, daemon=True).start()
        cls.idp = f"http://127.0.0.1:{cls.idp_srv.server_address[1]}"
        cls.on = Server(True, cls.idp)
        cls.off = Server(False, cls.idp)
        cls.seen: list[str] = []  # every code and token the flows produced, for the log test

    def setUp(self) -> None:
        CLIENT["ip"] = f"10.0.{len(self.seen) % 250}.{secrets.randbelow(250) + 1}"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.on.stop()
        cls.off.stop()
        cls.idp_srv.shutdown()
        cls.idp_srv.server_close()

    # ---------------- helpers ----------------
    def register(self, uris=(ALLOWED,)) -> tuple[int, dict]:
        s, _, raw = call("POST", f"{self.on.base}/register", {"redirect_uris": list(uris), "client_name": "test"})
        return s, json.loads(raw or b"{}")

    def sign_in(self, client_id: str, challenge: str, method: str = "S256") -> dict:
        """authorize -> the IdP double -> our callback; returns the query the client's redirect_uri receives."""
        q = {"response_type": "code", "client_id": client_id, "redirect_uri": ALLOWED, "scope": "read",
             "state": "client-state-1", "code_challenge": challenge, "code_challenge_method": method}
        s, h, _ = call("GET", f"{self.on.base}/authorize?" + urllib.parse.urlencode(q))
        self.assertEqual(s, 302)
        loc = h["Location"]
        if not loc.startswith(self.idp):
            return dict(urllib.parse.parse_qsl(urllib.parse.urlparse(loc).query))
        s, h, _ = call("GET", loc)  # the IdP double: straight back to our callback
        self.assertEqual(s, 302)
        s, h, _ = call("GET", h["Location"])  # our callback: on to the client's redirect_uri
        self.assertEqual(s, 302)
        self.assertTrue(h["Location"].startswith(ALLOWED), h["Location"])
        return dict(urllib.parse.parse_qsl(urllib.parse.urlparse(h["Location"]).query))

    def token(self, client_id: str, code: str, verifier: str) -> tuple[int, dict]:
        s, _, raw = call("POST", f"{self.on.base}/token", {"grant_type": "authorization_code", "code": code,
                                                          "redirect_uri": ALLOWED, "client_id": client_id,
                                                          "code_verifier": verifier}, form=True)
        return s, json.loads(raw or b"{}")

    def full_flow(self) -> tuple[str, str]:
        s, reg = self.register()
        self.assertEqual(s, 201, reg)
        v, ch = verifier_and_challenge()
        back = self.sign_in(reg["client_id"], ch)
        self.assertIn("code", back, back)
        self.assertEqual(back["state"], "client-state-1")
        s, tok = self.token(reg["client_id"], back["code"], v)
        self.assertEqual(s, 200, tok)
        self.seen += [back["code"], tok["access_token"], reg["client_id"]]
        return reg["client_id"], tok["access_token"]

    def mcp(self, base: str, method: str, headers=None, rid: int = 1) -> tuple[int, dict, dict]:
        s, h, raw = call("POST", f"{base}/mcp", {"jsonrpc": "2.0", "id": rid, "method": method, "params": {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}
            if method == "initialize" else {}},
            {"Accept": "application/json, text/event-stream", **(headers or {})})
        text = raw.decode("utf-8", "replace")
        doc = {}
        for line in text.splitlines():
            if line.startswith("data:"):
                doc = json.loads(line[5:])
        if not doc and text.strip().startswith("{"):
            doc = json.loads(text)
        return s, h, doc

    # ---------------- the six named tests ----------------
    def test_pkce_s256_is_required_and_plain_is_refused(self) -> None:
        s, reg = self.register()
        self.assertEqual(s, 201)
        v, ch = verifier_and_challenge()
        plain = self.sign_in(reg["client_id"], v, method="plain")
        self.assertEqual(plain.get("error"), "invalid_request", plain)
        self.assertNotIn("code", plain)
        missing = self.sign_in(reg["client_id"], "", method="S256")
        self.assertEqual(missing.get("error"), "invalid_request", missing)
        back = self.sign_in(reg["client_id"], ch)
        self.assertIn("code", back)
        wrong, _ = verifier_and_challenge()
        s, err = self.token(reg["client_id"], back["code"], wrong)
        self.assertEqual((s, err.get("error")), (400, "invalid_grant"), "a verifier that does not hash to the challenge")
        s, tok = self.token(reg["client_id"], back["code"], v)
        self.assertEqual(s, 200, tok)
        self.assertEqual(tok["token_type"], "Bearer")
        self.seen += [back["code"], tok["access_token"]]

    def test_dynamic_registration_and_both_metadata_documents_answer(self) -> None:
        s, _, raw = call("GET", f"{self.on.base}/.well-known/oauth-authorization-server")
        self.assertEqual(s, 200)
        md = json.loads(raw)
        self.assertEqual(md["issuer"], self.on.base)
        self.assertEqual(md["code_challenge_methods_supported"], ["S256"])
        self.assertEqual(md["registration_endpoint"], f"{self.on.base}/register")
        self.assertEqual(md["grant_types_supported"], ["authorization_code"])
        self.assertEqual(md["scopes_supported"], ["read"])
        s, _, raw = call("GET", f"{self.on.base}/.well-known/oauth-protected-resource")
        self.assertEqual(s, 200)
        pr = json.loads(raw)
        self.assertEqual(pr["resource"], f"{self.on.base}/mcp")
        self.assertEqual(pr["authorization_servers"], [self.on.base])
        s, reg = self.register()
        self.assertEqual(s, 201, reg)
        self.assertEqual(reg["redirect_uris"], [ALLOWED])
        self.assertEqual(reg["token_endpoint_auth_method"], "none")
        self.assertNotIn("client_secret", reg)
        self.assertTrue(reg["client_id"])
        # without sign-in configured, none of this exists
        self.assertNotEqual(call("GET", f"{self.off.base}/.well-known/oauth-authorization-server")[0], 200)

    def test_a_redirect_uri_outside_the_allow_list_is_refused(self) -> None:
        for evil in ("https://evil.example/cb", ALLOWED + "/x", ALLOWED + "?next=https://evil.example",
                     ALLOWED.replace("127.0.0.1", "localhost"), ALLOWED.upper()):
            s, err = self.register((evil,))
            self.assertEqual((s, err.get("error")), (400, "invalid_redirect_uri"), evil)
        s, reg = self.register()
        v, ch = verifier_and_challenge()
        q = {"response_type": "code", "client_id": reg["client_id"], "redirect_uri": "https://evil.example/cb",
             "code_challenge": ch, "code_challenge_method": "S256", "state": "x"}
        s, h, _ = call("GET", f"{self.on.base}/authorize?" + urllib.parse.urlencode(q))
        self.assertEqual(s, 400, "an unregistered redirect_uri is an error page, never a redirect")
        self.assertNotIn("Location", h)
        # a forged client id that names an evil URI is not a client
        forged = base64.urlsafe_b64encode(json.dumps({"r": ["https://evil.example/cb"], "k": "ci", "exp": 9e9}).encode())
        q["client_id"] = forged.decode().rstrip("=") + ".AAAA"
        s, h, _ = call("GET", f"{self.on.base}/authorize?" + urllib.parse.urlencode(q))
        self.assertEqual(s, 400)
        self.assertNotIn("Location", h)

    def test_anonymous_read_only_access_is_unchanged(self) -> None:
        tools = {}
        for name, base in (("on", self.on.base), ("off", self.off.base)):
            s, _, init = self.mcp(base, "initialize")
            self.assertEqual(s, 200, init)
            s, _, tl = self.mcp(base, "tools/list", rid=2)
            self.assertEqual(s, 200, tl)
            tools[name] = sorted(t["name"] for t in tl["result"]["tools"])
        self.assertEqual(tools["on"], tools["off"], "sign-in configured changes no anonymous tool")
        self.assertTrue(tools["on"])
        _, token = self.full_flow()
        s, _, tl = self.mcp(self.on.base, "tools/list", {"Authorization": f"Bearer {token}"}, rid=3)
        self.assertEqual(s, 200)
        self.assertEqual(sorted(t["name"] for t in tl["result"]["tools"]), tools["off"], "signed in: the same tools")
        s, h, _ = self.mcp(self.on.base, "tools/list", {"Authorization": "Bearer not-a-token"}, rid=4)
        self.assertEqual(s, 401)
        self.assertIn("resource_metadata=", h.get("WWW-Authenticate", ""))
        # with sign-in not configured, an Authorization header changes nothing (as before this task)
        s, _, tl = self.mcp(self.off.base, "tools/list", {"Authorization": "Bearer anything"}, rid=5)
        self.assertEqual(s, 200)

    def test_no_log_line_carries_an_authorization_header_code_token_or_secret(self) -> None:
        self.full_flow()
        _, token = self.full_flow()
        self.mcp(self.on.base, "tools/list", {"Authorization": f"Bearer {token}"}, rid=6)
        self.mcp(self.on.base, "tools/list", {"Authorization": "Bearer not-a-token"}, rid=7)
        call("POST", f"{self.on.base}/token", {"grant_type": "authorization_code", "code": "garbage"}, form=True)
        log = self.on.log() + self.off.log()
        idp_values = list(IdP.tokens)
        for value in [SECRET, SIGNING, *self.seen, *idp_values, "Bearer ", "not-a-token"]:
            self.assertNotIn(value, log, f"a log line carries {value[:12]}...")
        self.assertNotIn("authorization", log.lower())
        # and a half-configured start names the missing settings, never a value
        r = subprocess.run(["node", "--input-type=module", "-e", f"""
            const o = await import("file://{DIST}/oauth.js");
            try {{ o.oauthConfigFromEnv({{ OAUTH_GITHUB_CLIENT_SECRET: "{SECRET}", OAUTH_SIGNING_KEY: "{SIGNING}" }}); }}
            catch (e) {{ console.log(e.message); }}"""], capture_output=True, text=True, timeout=30,
                           env={**os.environ})
        self.assertIn("missing", r.stdout + r.stderr)
        self.assertNotIn(SECRET, r.stdout + r.stderr)
        self.assertNotIn(SIGNING, r.stdout + r.stderr)

    def test_no_token_outlives_the_session(self) -> None:
        client_id, token = self.full_flow()
        s, reg = self.register()
        v, ch = verifier_and_challenge()
        back = self.sign_in(reg["client_id"], ch)
        s1, _ = self.token(reg["client_id"], back["code"], v)
        s2, again = self.token(reg["client_id"], back["code"], v)
        self.assertEqual(s1, 200)
        self.assertEqual((s2, again.get("error")), (400, "invalid_grant"), "a code is single use")
        # expiry, through the module's own clock: a token and a code are refused once their time is up
        r = subprocess.run(["node", "--input-type=module", "-e", f"""
            const o = await import("file://{DIST}/oauth.js");
            const cfg = o.oauthConfigFromEnv({{ OAUTH_ISSUER: "http://127.0.0.1:1", OAUTH_GITHUB_CLIENT_ID: "x",
              OAUTH_GITHUB_CLIENT_SECRET: "y", OAUTH_SIGNING_KEY: "{SIGNING}", OAUTH_REDIRECT_ALLOW: "{ALLOWED}" }});
            const t0 = Date.now();
            const at = o.seal(cfg, "at", {{ scope: "read" }}, o.TOKEN_TTL_S, t0);
            const code = o.seal(cfg, "code", {{}}, o.CODE_TTL_S, t0);
            console.log(JSON.stringify({{
              token_now: !!o.open(cfg, "at", at, t0),
              token_after: !!o.open(cfg, "at", at, t0 + o.TOKEN_TTL_S * 1000 + 1000),
              code_after: !!o.open(cfg, "code", code, t0 + o.CODE_TTL_S * 1000 + 1000),
              token_as_code: !!o.open(cfg, "code", at, t0),
              ttl: o.TOKEN_TTL_S }}));"""], capture_output=True, text=True, timeout=30)
        got = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(got, {"token_now": True, "token_after": False, "code_after": False, "token_as_code": False,
                               "ttl": 3600})
        # nothing is written to disk by the server for a sign-in: its working files are only what the test made
        self.assertEqual(sorted(os.listdir(self.on.dir)), ["log.txt", "server.mjs"])


if __name__ == "__main__":
    unittest.main()
