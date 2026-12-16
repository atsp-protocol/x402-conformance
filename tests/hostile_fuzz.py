"""The body of tests/test_hostile_input.py's two child runs. It is run as a script in a child process with a hard time
limit, never imported by the test run itself: a hang or a crash of the interpreter then fails one test and nothing else.

    python tests/hostile_fuzz.py fuzz       every entry point that grades a server's answer, on answers a server controls,
                                            through the command line's own main() where there is one
    python tests/hostile_fuzz.py patterns   the schema validator on patterns that backtrack without end
    python tests/hostile_fuzz.py holds      schemas that need no slow pattern to take hours: fan-out, many fast matches
    python tests/hostile_fuzz.py invalid    a pattern that Python's re does not compile

Each prints one JSON object. No request leaves the process: every transport is a table in memory. The interpreter's
recursion limit is left as it is: the command line runs with the default, so the sweep does too.
"""
from __future__ import annotations

import base64
import contextlib
import copy
import email.message
import io
import json
import os
import sys
import time
import traceback
import urllib.error
from typing import Any

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "tools"))

URL = "https://api.example.com/v1/paid"
WK = "https://api.example.com/.well-known/x402"
FAC = "https://facilitator.example"
TID = "eip155:84532"
REPO = "Acme/paid-api"

ACCEPT: dict[str, Any] = {"scheme": "exact", "network": TID, "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
                          "payTo": "0x209693Bc6afc0C5328bA36FaF03C514EF312287C", "amount": "10000",
                          "maxTimeoutSeconds": 300, "extra": {"name": "USDC", "version": "2"}}
SCHEMA: dict[str, Any] = {"$schema": "https://json-schema.org/draft/2020-12/schema", "type": "object",
                          "properties": {"input": {"type": "object", "properties": {
                              "type": {"const": "http"}, "method": {"enum": ["GET"]},
                              "queryParams": {"type": "object", "properties": {"q": {"type": "string", "minLength": 1},
                                                                                "n": {"type": "integer", "minimum": 1}},
                                              "required": ["q"], "additionalProperties": False}},
                              "required": ["type", "method"]}},
                          "required": ["input"]}
PR: dict[str, Any] = {"x402Version": 2, "error": "Payment required",
                      "resource": {"url": URL, "description": "d", "mimeType": "application/json"},
                      "accepts": [ACCEPT],
                      "extensions": {"bazaar": {"info": {"input": {"type": "http", "method": "GET",
                                                                   "queryParams": {"q": "x", "n": 3}},
                                                         "output": {"type": "json", "example": {"a": 1}}},
                                                "schema": SCHEMA}}}
MANIFEST: dict[str, Any] = {"x402Version": 2, "repository": "github.com/acme/paid-api",
                            "resources": [{"url": URL, "post_body": {"q": "x"}}],
                            "items": [{"resource": URL, "accepts": [ACCEPT]}]}
SUPPORTED: dict[str, Any] = {"kinds": [{"x402Version": 2, "scheme": "exact", "network": TID, "extra": {}},
                                       {"x402Version": 2, "scheme": "exact",
                                        "network": "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1",
                                        "extra": {"feePayer": "DeXterR2kQm8AvRHnNPatWkE46TfAcMeBDjb6FySoAb8"}}],
                             "extensions": [], "signers": {"eip155:*": ["0x0000000000000000000000000000000000000001"],
                                                           "solana:*": ["DeXterR2kQm8AvRHnNPatWkE46TfAcMeBDjb6FySoAb8"]}}
VERIFY: dict[str, Any] = {"isValid": False, "invalidReason": "invalid_payload", "payer": None}
SETTLE: dict[str, Any] = {"success": False, "errorReason": "invalid_payload", "transaction": "", "network": TID}


def deep(n: int, kind: type = list) -> Any:
    v: Any = 1
    for _ in range(n):
        v = [v] if kind is list else {"a": v}
    return v


# Values a server can put anywhere in a JSON answer. Each one has ended a run of some tool before.
HOSTILE: dict[str, Any] = {
    "an integer of 401 digits": 10 ** 400, "a negative integer of 401 digits": -(10 ** 400), "Infinity": float("inf"),
    "NaN": float("nan"), "a string of 5000 digits": "9" * 5000, "an empty string": "", "null": None, "true": True,
    "an empty list": [], "an empty object": {}, "a list 500 deep": deep(500), "an object 500 deep": deep(500, dict),
    "a list 190 deep": deep(190), "an object 190 deep": deep(190, dict),
    "a lone surrogate": "\ud800", "a URL with a broken IPv6 literal": "http://[::1",
    "a URL with port 99999999": "http://h:99999999/", "a string of 100000 letters": "a" * 100_000, "zero": 0,
    "minus one": -1, "one and a half": 1.5, "a hex string of 5000 digits": "0x" + "f" * 5000, "a NUL": "\x00",
    "2 to the 63": 2 ** 63, "a list holding null": [None], "the string 1e400": "1e400", "a list of lists": [[], [[]]],
}
# Bodies and header values a server can send in place of JSON.
RAW: dict[str, bytes] = {
    "not JSON": b"<html>", "bytes that are not UTF-8": b"\xff\xfe{", "an empty body": b"", "null": b"null",
    "a number literal of 5000 digits": b'{"x402Version": 2, "accepts": [{"maxTimeoutSeconds": ' + b"9" * 5000 + b"}]}",
    "100000 open brackets": b"[" * 100_000, "2000 brackets, closed": b"[" * 2000 + b"]" * 2000,
    "900 brackets, closed": b"[" * 900 + b"]" * 900, "900 objects, closed": b'{"a":' * 900 + b"1" + b"}" * 900,
    "199 brackets, closed": b"[" * 199 + b"]" * 199, "an x402 body 900 deep": b'{"x402Version": 2, "accepts": [], "error": '
    + b"[" * 900 + b"]" * 900 + b"}",
    "100000 open braces": b'{"a":' * 100_000, "a bare string": b'"x"',
    "NaN and Infinity literals": b'{"x402Version": NaN, "accepts": [{"amount": Infinity, "maxTimeoutSeconds": -Infinity}]}',
    "a key twice": b'{"accepts": 1, "accepts": []}', "an escaped lone surrogate": b'{"x402Version": 2, "error": "\\ud800"}',
}


def paths(v: Any, at: tuple[Any, ...] = ()) -> Any:
    yield at
    if isinstance(v, dict):
        for k in v:
            yield from paths(v[k], (*at, k))
    elif isinstance(v, list):
        for i, x in enumerate(v):
            yield from paths(x, (*at, i))


def put(root: Any, at: tuple[Any, ...], val: Any) -> Any:
    if not at:
        return val
    root = copy.deepcopy(root)
    cur = root
    for k in at[:-1]:
        cur = cur[k]
    cur[at[-1]] = val
    return root


def variants(good: Any) -> Any:
    """(label, document) for every place in good and every hostile value."""
    for at in paths(good):
        where = "/".join(map(str, at)) or "(the whole document)"
        for name, val in HOSTILE.items():
            yield f"{where} = {name}", put(good, at, val)


def encode(doc: Any) -> bytes | None:
    """The bytes a server would send for doc, or None when no JSON text can carry it."""
    try:
        return json.dumps(doc).encode()
    except (ValueError, RecursionError, UnicodeEncodeError):
        return None


NOT_AN_ANSWER = object()


def as_parsed(doc: Any) -> Any:
    """doc as the suite would hold it after parsing a server's bytes, for the functions that are handed a parsed value:
    a value the suite's own parser refuses never reaches them, and is NOT_AN_ANSWER here."""
    raw = encode(doc)
    if raw is None:
        return NOT_AN_ANSWER
    try:
        from x402conf import untrusted
        parse = untrusted.loads
    except ImportError:  # before that module existed the suite parsed with json.loads
        parse = json.loads
    try:
        return parse(raw)
    except (ValueError, RecursionError):
        return NOT_AN_ANSWER


class Response:
    def __init__(self, status: int, headers: dict[str, str], body: bytes) -> None:
        self.status = status
        self.headers = email.message.Message()
        for k, v in headers.items():
            self.headers[k] = v
        self._body = io.BytesIO(body)

    def read(self, n: int = -1) -> bytes:
        return self._body.read(n)

    def getcode(self) -> int:
        return self.status

    def __enter__(self) -> Response:
        return self

    def __exit__(self, *a: object) -> None:
        pass


class Site:
    """Answers (method, url) from a table, as urllib does: a status of 300 or more is raised as HTTPError."""

    def __init__(self, table: dict[tuple[str, str], tuple[int, dict[str, str], bytes]],
                 default: tuple[int, dict[str, str], bytes] = (404, {}, b"not found")) -> None:
        self.table, self.default = table, default

    def __call__(self, req: Any, *a: Any, **kw: Any) -> Response:
        status, headers, body = self.table.get((req.get_method(), req.full_url), self.default)
        if status >= 300:
            hdrs = email.message.Message()
            for k, v in headers.items():
                hdrs[k] = v
            raise urllib.error.HTTPError(req.full_url, status, "x", hdrs, io.BytesIO(body))
        return Response(status, headers, body)


def header_of(body: bytes) -> str:
    return base64.b64encode(body).decode()


def answer_402(body: bytes, header: str | None = None) -> tuple[int, dict[str, str], bytes]:
    h = {"content-type": "application/json"}
    if header is None:
        header = header_of(body)
    # an HTTP header line cannot hold a line break; 60000 characters is more than any server we have met sends
    if header and "\n" not in header and len(header) <= 60_000:
        h["payment-required"] = header
    return 402, h, body


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def now(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += s


RAISED: dict[tuple[str, str, str], list[str]] = {}
CASES = 0


def case(entry: str, label: str, fn: Any) -> None:
    global CASES
    CASES += 1
    try:
        fn()
    except BaseException as e:  # noqa: BLE001  an exception of any kind is the finding
        if isinstance(e, KeyboardInterrupt | SystemExit):
            raise
        frames = [f for f in traceback.extract_tb(e.__traceback__)
                  if f"{os.sep}src{os.sep}x402conf{os.sep}" in f.filename or f"{os.sep}tools{os.sep}" in f.filename]
        f = frames[-1] if frames else None
        site = f"{os.path.basename(f.filename)}:{f.lineno} {f.name}" if f else "outside the suite's code"
        RAISED.setdefault((entry, type(e).__name__, site), []).append(label)


def fuzz() -> None:
    import url_run
    from x402conf import cli as C
    from x402conf import discovery as D
    from x402conf import external as X
    from x402conf import harness as H
    from x402conf import pacing
    from x402conf import unpaid_facilitator as U
    from x402conf.pacing import Pacer

    good_wk = (200, {"content-type": "application/json"}, json.dumps(MANIFEST).encode())
    good_402 = answer_402(json.dumps(PR).encode())
    real_open = pacing.urlopen_no_redirect

    def main(argv: list[str], site: Site) -> None:
        """The command line's own main() with the network replaced by a table: what a user's run does with the answer,
        to the last line it prints. Its output is thrown away; an exception, or an exit that is not 0 or 1, is the finding."""
        pacing.urlopen_no_redirect = site
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                rc = C.main(argv)
        finally:
            pacing.urlopen_no_redirect = real_open
        if rc not in (0, 1):
            raise RuntimeError(f"x402conf {argv[0]} ended with exit code {rc}")

    def resource(get: tuple[int, dict[str, str], bytes], wk: tuple[int, dict[str, str], bytes] = good_wk) -> None:
        site = Site({("GET", URL): get, ("GET", WK): wk, ("HEAD", URL): (get[0], get[1], b""), ("POST", URL): get})
        main(["resource", URL, "--well-known", "--unpaid-head", "--malformed-header", "--operator-permission",
              "a test, nothing leaves the process", "--min-interval", "0"], site)

    def url_mode(get: tuple[int, dict[str, str], bytes], wk: tuple[int, dict[str, str], bytes] = good_wk) -> None:
        c = Clock()
        site = Site({("GET", URL): get, ("GET", WK): wk, ("HEAD", URL): (get[0], get[1], b""), ("POST", URL): get})
        pacer = Pacer(5, 8, log=io.StringIO(), clock=c.now, sleep=c.sleep, wall=lambda: 0.0)
        doc = url_run.run(URL, consent={"unpaid_head", "unpaid_post"}, repository=REPO, opener=site,
                          resolve=lambda host: ["93.184.215.14"], pacer=pacer)
        json.dumps(doc, indent=1, sort_keys=True, default=str)   # what url_run.main writes to run.json

    def live(body: bytes, status: int = 200) -> None:
        main(["live", FAC, "--min-interval", "0"], Site({("GET", FAC + "/supported"): (status, {}, body)}))

    def unpaid(sup: bytes, verify: bytes, settle: bytes, status: int = 200) -> None:
        c = Clock()

        def transport(method: str, url: str, body: bytes | None, headers: dict[str, str]) -> tuple[int, dict[str, str], bytes]:
            raw = sup if url.endswith("/supported") else verify if url.endswith("/verify") else settle
            return status, {}, raw
        doc = U.run(FAC, TID, [TID, "eip155:11155111", "eip155:80002"], transport=transport, clock=c.now, sleep=c.sleep)
        json.dumps(doc, indent=1, sort_keys=True)   # what tools/maintainer_run.py writes to facilitator.json

    # 1. the 402: every place in a sound PaymentRequired, every hostile value, in the header and the body
    for label, pr in variants(PR):
        body = encode(pr)
        if body is None:
            continue
        get = answer_402(body)
        case("x402conf resource", f"402: {label}", lambda get=get: resource(get))
        case("url mode", f"402: {label}", lambda get=get: url_mode(get))
        held = as_parsed(pr)
        if held is not NOT_AN_ANSWER:
            case("check_bazaar", f"402: {label}", lambda held=held: D.check_bazaar(held))
            case("bazaar_mismatch", f"402: {label}", lambda held=held: X.bazaar_mismatch(held, PR))
            case("check_402", f"402: {label}", lambda body=body: H.check_402(
                {"status": 402, "headers": {"payment-required": header_of(body)}, "body": body, "ms": 1, "url": URL}))
    # 2. answers that are not the JSON a client expects, with every way of carrying the header
    for name, raw in RAW.items():
        for how, header in (("its own base64", None), ("no header", ""), ("a header that is not base64", "!!not base64!!"),
                            ("the raw bytes as the header", raw[:200].decode("latin-1").replace("\n", " "))):
            for status in (402, 200, 400, 500):
                get = answer_402(raw, header) if status == 402 else (status, {"content-type": "application/json"}, raw)
                case("x402conf resource", f"{status} with {name}, {how}", lambda get=get: resource(get))
                case("url mode", f"{status} with {name}, {how}", lambda get=get: url_mode(get))
    # 3. the manifest at /.well-known/x402
    for label, doc in variants(MANIFEST):
        body = encode(doc)
        if body is None:
            continue
        wk = (200, {"content-type": "application/json"}, body)
        case("x402conf resource", f"manifest: {label}", lambda wk=wk: resource(good_402, wk))
        case("url mode", f"manifest: {label}", lambda wk=wk: url_mode(good_402, wk))
    for name, raw in RAW.items():
        for status in (200, 404, 500):
            wk = (status, {"content-type": "application/json"}, raw)
            case("x402conf resource", f"manifest answered {status} with {name}", lambda wk=wk: resource(good_402, wk))
            case("url mode", f"manifest answered {status} with {name}", lambda wk=wk: url_mode(good_402, wk))
    # 4. a facilitator's /supported, /verify and /settle
    good = {k: json.dumps(v).encode() for k, v in (("sup", SUPPORTED), ("verify", VERIFY), ("settle", SETTLE))}
    for label, doc in variants(SUPPORTED):
        body = encode(doc)
        if body is None:
            continue
        case("x402conf live", f"/supported: {label}", lambda body=body: live(body))
        case("unpaid facilitator run", f"/supported: {label}", lambda body=body: unpaid(body, good["verify"], good["settle"]))
    for what, sound in (("verify", VERIFY), ("settle", SETTLE)):
        for label, doc in variants(sound):
            body = encode(doc)
            if body is None:
                continue
            kw = {"verify": good["verify"], "settle": good["settle"], what: body}
            case("unpaid facilitator run", f"/{what}: {label}", lambda kw=kw: unpaid(good["sup"], kw["verify"], kw["settle"]))
    for name, raw in RAW.items():
        for status in (200, 400, 500):
            case("x402conf live", f"/supported answered {status} with {name}", lambda raw=raw, status=status: live(raw, status))
            case("unpaid facilitator run", f"every answer {status} with {name}",
                 lambda raw=raw, status=status: unpaid(raw if status != 200 else good["sup"], raw, raw, status))
            case("unpaid facilitator run", f"/supported answered {status} with {name}",
                 lambda raw=raw, status=status: unpaid(raw, good["verify"], good["settle"], status))
    # 5. the schema a server declares: every keyword of the validator with every hostile value, on five instances
    keywords = ("type", "enum", "const", "properties", "required", "additionalProperties", "patternProperties", "items",
                "prefixItems", "minItems", "maxItems", "uniqueItems", "minLength", "maxLength", "minimum", "maximum",
                "exclusiveMinimum", "exclusiveMaximum", "multipleOf", "allOf", "anyOf", "oneOf", "not", "$ref",
                "minProperties", "maxProperties", "propertyNames", "$defs")
    instances: dict[str, Any] = {"an object": {"q": "x", "n": 10 ** 400, "f": 1.5},
                                 "a list": [1, "a", [2], {"b": None}, 10 ** 400],
                                 "a number": 10 ** 400, "a float": 1e308, "a string": "x" * 300}
    for kw_name in keywords:
        for name, val in HOSTILE.items():
            for shape in ({kw_name: val}, {"properties": {"q": {kw_name: val}}, "items": {kw_name: val}}):
                schema = as_parsed(shape)
                if schema is NOT_AN_ANSWER:
                    continue
                for iname, inst in instances.items():
                    case("schema validator", f"{kw_name} = {name}, on {iname}",
                         lambda schema=schema, inst=inst: D.Validator(schema).validate(inst))
    for name, m in (("a tiny multipleOf", 5e-324), ("multipleOf 3", 3), ("multipleOf 0.1", 0.1),
                    ("multipleOf NaN", float("nan"))):
        for iname, inst in instances.items():
            case("schema validator", f"{name}, on {iname}",
                 lambda m=m, inst=inst: D.Validator({"multipleOf": m}).validate(inst))
    for ref in ("#", "#/a", "#/" + "9" * 5000, "#/%zz", "http://x", "#/properties/q", 5, None, "#/$defs/a"):
        s = {"$defs": {"a": {"$ref": "#/$defs/a"}}, "properties": {"q": {"$ref": ref}}, "$ref": ref}
        case("schema validator", f"$ref {str(ref)[:20]!r}", lambda s=s: D.Validator(s).validate({"q": 1}))


def holds() -> None:
    """Schemas that take hours with no slow pattern in them, each with the time it took and what the validator said."""
    from x402conf import discovery as D

    def chain(word: str, leaf: dict[str, Any]) -> dict[str, Any]:
        defs: dict[str, Any] = {f"d{i}": {word: [{"$ref": f"#/$defs/d{i + 1}"}, {"$ref": f"#/$defs/d{i + 1}"}]}
                                for i in range(30)}
        defs["d30"] = leaf
        return {"$defs": defs, "$ref": "#/$defs/d0"}
    cases: dict[str, tuple[Any, Any]] = {
        "thirty definitions, each an allOf of two references to the next": (chain("allOf", {"type": "integer"}), 1),
        "the same with anyOf": (chain("anyOf", {"type": "string"}), 1),
        "the same with oneOf, under not": ({"$defs": chain("oneOf", {"type": "string"})["$defs"],
                                            "not": {"$ref": "#/$defs/d0"}}, 1),
        "3000 patternProperties against 3000 keys": (
            {"type": "object", "patternProperties": {f"^k{i}z$": {"type": "integer"} for i in range(3000)}},
            {f"q{i}": 1 for i in range(3000)}),
        "one pattern on 200000 list items": ({"type": "array", "items": {"type": "string", "pattern": "^a+$"}},
                                             ["a"] * 200_000),
        "an enum of 3000 against 3000 items": ({"type": "array", "items": {"enum": list(range(3000, 6000))}},
                                              list(range(3000))),
        "50000 consts against one large value": ({"allOf": [{"const": 1}] * 50_000}, [["x" * 50] * 4000]),
    }
    out = []
    for name, (schema, inst) in cases.items():
        v = D.Validator(schema)
        t = time.monotonic()
        problems = v.validate(inst)
        out.append({"case": name, "seconds": round(time.monotonic() - t, 2), "problems": len(problems),
                    "not_graded": sorted(v.not_graded)})
    # and what stays graded: a wide, honest value under the limit keeps its verdicts
    v = D.Validator({"type": "array", "items": {"type": "integer", "minimum": 0}})
    wide = {"problems": len(v.validate([1] * 100_000 + [-1])), "not_graded": sorted(v.not_graded)}
    print(json.dumps({"cases": out, "wide": wide}))


def invalid() -> None:
    """A pattern that Python's re does not compile: as pattern, and as a patternProperties key next to
    additionalProperties false, where the property it might have named must not be called an additional one."""
    from x402conf import discovery as D

    v = D.Validator({"type": "string", "pattern": "("})
    one = {"problems": v.validate("x"), "not_graded": sorted(v.not_graded)}
    v = D.Validator({"type": "object", "patternProperties": {"(": {"type": "integer"}}, "additionalProperties": False})
    key = {"problems": v.validate({"k": "x"}), "not_graded": sorted(v.not_graded)}
    print(json.dumps({"invalid": one, "invalid_key": key}))


def patterns() -> None:
    """Patterns whose match on the value beside them takes minutes to days in a backtracking engine, as a server's own
    schema: pattern (on a value) and patternProperties (on a key). Then three honest ones, whose verdicts must stand."""
    from x402conf import discovery as D

    limit = None
    try:  # a short limit keeps this run short; where there is no limit at all, the caller's hard limit ends the run
        from x402conf import untrusted
        limit, untrusted.DEFAULT.limit_s = untrusted.DEFAULT.limit_s, 0.5
    except ImportError:
        untrusted = None  # type: ignore[assignment]
    out: list[dict[str, Any]] = []
    bad = [("(a+)+$", "a" * 40 + "!"), ("((a+))+$", "a" * 40 + "!"), ("(a?){40}a{40}", "a" * 40),
           ("a?" * 40 + "a" * 40, "a" * 40), (".*" * 12 + "!", "a" * 200), ("(a*)*b", "a" * 40),
           ("(a|aa)+$", "a" * 60 + "!")]
    for pat, val in bad:
        for how in ("pattern", "patternProperties"):
            schema = {"type": "string", "pattern": pat} if how == "pattern" else \
                {"type": "object", "patternProperties": {pat: {"type": "integer"}}, "additionalProperties": False}
            inst: Any = val if how == "pattern" else {val: "not an integer"}
            v = D.Validator(schema)
            t = time.monotonic()
            problems = v.validate(inst)
            out.append({"pattern": pat[:30], "how": how, "seconds": round(time.monotonic() - t, 2), "problems": problems,
                        "not_graded": sorted(v.not_graded)})
    if untrusted is not None and limit is not None:
        untrusted.DEFAULT.limit_s = limit  # the honest patterns get the real limit
    honest = []
    for pat, val, want in (("^[a-z0-9-]+$", "abc-123", []), ("^[a-z0-9-]+$", "ABC", ["no match"]),
                           ("^(foo|bar)+$", "foobar", [])):
        v = D.Validator({"type": "string", "pattern": pat})
        got = v.validate(val)
        honest.append({"pattern": pat, "value": val, "problems": len(got), "want_problems": len(want),
                       "not_graded": sorted(v.not_graded)})
    print(json.dumps({"hostile": out, "honest": honest}))


if __name__ == "__main__":
    if sys.argv[1:] == ["patterns"]:
        patterns()
    elif sys.argv[1:] == ["holds"]:
        holds()
    elif sys.argv[1:] == ["invalid"]:
        invalid()
    elif sys.argv[1:] == ["fuzz"]:
        fuzz()
        print(json.dumps({"cases": CASES, "raised": [{"entry": k[0], "exception": k[1], "site": k[2], "times": len(v),
                                                      "example": v[0][:120]} for k, v in RAISED.items()]}))
    else:
        sys.exit("usage: hostile_fuzz.py fuzz|patterns|holds|invalid")
