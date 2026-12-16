"""Discovery metadata a resource server publishes about itself, graded against its own declarations.

    P9   the bazaar extension in a 402 (extensions.bazaar) carries `info` that validates against the `schema` next to
         it (bazaar extension, "Schema Validation": facilitators MUST validate info against schema before cataloging,
         so an example that fails its own schema can keep the listing out of a catalog)
    P10  the host's /.well-known/x402 manifest, when it serves one, lists the paid URL on its own origin and declares
         payment terms the live 402 actually offers (runtime 402 behaviour is authoritative; a stale manifest
         misleads crawlers and agents)

Nothing here sends a request except fetch_well_known, which is one GET to the target's origin. The JSON Schema
validator is a small, dependency-free subset of Draft 2020-12: the assertion keywords discovery schemas use, and only
same-document $ref. Keywords it does not implement are listed as not graded rather than guessed at."""

from __future__ import annotations

import json
import math
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from . import untrusted
from .types import CheckResult, Json

P9 = "P9 the bazaar discovery info (info.input and its examples) validates against the schema the endpoint declares"
P10 = "P10 the /.well-known/x402 manifest lists the paid URL on its own origin and its terms match the live offer"
# One schema's budget of work. A schema is the endpoint's, so its size and shape are too: thirty definitions that each
# refer twice to the next are a few kilobytes and a thousand million steps, and twenty thousand patterns against twenty
# thousand keys need no slow pattern at all. A step is one visit of a value with a subschema or one comparison with an
# enum member; a pattern match, which crosses to a child process, costs MATCH_COST steps. Past the limit the schema is
# not graded at all. A count, not a clock: the same schema gets the same verdict on a slow machine.
WORK_LIMIT = 250_000
MATCH_COST = 40
OVER_WORK = "the whole schema (over the work limit)"
DRAFT_2020_12 = "https://json-schema.org/draft/2020-12/schema"
ANNOTATIONS = frozenset({"$schema", "$id", "$comment", "$defs", "definitions", "title", "description", "default",
                         "examples", "example", "deprecated", "readOnly", "writeOnly", "format", "contentMediaType",
                         "contentEncoding", "$anchor"})
_ASSERTIONS = frozenset({"type", "enum", "const", "properties", "required", "additionalProperties", "patternProperties",
                         "items", "prefixItems", "minItems", "maxItems", "uniqueItems", "minLength", "maxLength",
                         "pattern", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf",
                         "allOf", "anyOf", "oneOf", "not", "$ref", "minProperties", "maxProperties", "propertyNames"})


def _type_ok(v: Any, t: str) -> bool:
    if t == "null":
        return v is None
    if t == "boolean":
        return isinstance(v, bool)
    if t == "object":
        return isinstance(v, dict)
    if t == "array":
        return isinstance(v, list)
    if t == "string":
        return isinstance(v, str)
    if t == "number":
        return isinstance(v, int | float) and not isinstance(v, bool)
    if t == "integer":  # JSON has one number type: 3 and 3.0 are both integers, "3" is a string
        if isinstance(v, bool):
            return False
        if isinstance(v, int):  # an integer of any size; float() and math.isfinite() raise on one past a double
            return True
        return isinstance(v, float) and math.isfinite(v) and v.is_integer()
    return False


def _pointer(root: Any, ref: str) -> Any:
    node = root
    for part in ref[1:].split("/")[1:] if ref.startswith("#/") else []:
        part = urllib.parse.unquote(part).replace("~1", "/").replace("~0", "~")
        node = node[int(part)] if isinstance(node, list) else node[part]
    return node


class Validator:
    """validate(instance) returns a list of problems ("at /input/queryParams/limit: '3' is not of type integer").

    The schema and the instance both come from the endpoint. A regular expression in the schema is therefore run by a
    Matcher (untrusted.DEFAULT unless one is given): in a child process with a time limit, never in this one. When it
    gives no answer (the match ran past the limit, or Python's re does not compile the pattern), the keyword is
    recorded in not_graded and nothing is concluded from it; why_not says which of the two it was, or that no child
    process could be started here. After untrusted.MAX_KILLS matches lost to the limit, this schema's other patterns
    are not run at all: a schema full of such patterns costs a few seconds, not its count times the limit. The next
    schema starts with a budget of its own. The schema's steps are counted too (WORK_LIMIT above): past the limit
    validate() stops and reports the whole schema not graded."""

    def __init__(self, schema: Any, matcher: untrusted.Matcher | None = None) -> None:
        self.root = schema
        self.not_graded: set[str] = set()
        self.why_not: set[str] = set()   # why a pattern of this schema got no answer, in the Matcher's words
        self._matcher = matcher or untrusted.DEFAULT
        self._lost = 0
        self._work = 0
        self._canon: dict[int, str] = {}     # by id(): the schema and the instance live as long as this object
        self._excerpt: dict[tuple[int, int], str] = {}

    def _spend(self, steps: int) -> None:
        self._work += steps
        if self._work > WORK_LIMIT:
            raise _OverWork

    def _search(self, pattern: str, text: str) -> bool | None:
        if self._lost >= untrusted.MAX_KILLS:
            self.why_not.add(f"the schema had already lost {untrusted.MAX_KILLS} matches to the time limit")
            return None
        self._spend(MATCH_COST)
        before = self._matcher.kills
        hit, why = self._matcher.search_why(pattern, text)
        self._lost += self._matcher.kills - before
        if hit is None:
            self.why_not.add(why)
        return hit

    def _c(self, v: Any) -> str:
        """_canon(v), worked out once for a list or an object: a schema can hold one value against thousands."""
        if not isinstance(v, dict | list):
            return _canon(v)
        got = self._canon.get(id(v))
        if got is None:
            got = self._canon[id(v)] = _canon(v)
        return got

    def _same(self, a: Any, b: Any) -> bool:
        if _type_ok(a, "number") and _type_ok(b, "number"):
            return bool(a == b)
        if isinstance(a, bool) != isinstance(b, bool):
            return False
        return self._c(a) == self._c(b)

    def _show(self, v: Any, n: int = 60) -> str:
        """The first n characters of v as JSON, for a message; worked out once for a list or an object."""
        if not isinstance(v, dict | list):
            return json.dumps(v)[:n]
        got = self._excerpt.get((id(v), n))
        if got is None:
            got = self._excerpt[(id(v), n)] = json.dumps(v)[:n]
        return got

    def validate(self, inst: Any) -> list[str]:
        try:
            return self._v(inst, self.root, "", 0)
        except _OverWork:
            # Nothing is concluded from a schema that was not walked to its end: a problem found on the way may have
            # been one branch of an anyOf, and what was not reached is not known to hold.
            self.not_graded.add(OVER_WORK)
            return []

    def _v(self, inst: Any, s: Any, at: str, depth: int) -> list[str]:  # noqa: C901
        where = at or "/"
        self._spend(1)
        if depth > 64:
            return [f"at {where}: schema nests more than 64 levels (a $ref cycle?)"]
        if s is True or s == {}:
            return []
        if s is False:
            return [f"at {where}: the schema allows nothing here"]
        if not isinstance(s, dict):
            return [f"at {where}: the schema is not an object or a boolean"]
        p: list[str] = []
        for k in s:
            if k not in _ASSERTIONS and k not in ANNOTATIONS:
                self.not_graded.add(k)
        if "$ref" in s:
            ref = s["$ref"]
            if not (isinstance(ref, str) and ref.startswith("#")):
                return [f"at {where}: $ref {ref!r} is not a same-document reference"]
            try:
                p += self._v(inst, _pointer(self.root, ref), at, depth + 1)
            except (KeyError, IndexError, ValueError, TypeError):
                return [f"at {where}: $ref {ref!r} does not resolve"]
        if "type" in s:
            ts = s["type"] if isinstance(s["type"], list) else [s["type"]]
            if not any(_type_ok(inst, str(t)) for t in ts):
                p.append(f"at {where}: {self._show(inst)} is not of type {' or '.join(map(str, ts))}")
                return p  # the other keywords would only repeat the type mismatch
        if "enum" in s and isinstance(s["enum"], list):
            self._spend(len(s["enum"]))
            if not any(self._same(inst, e) for e in s["enum"]):
                p.append(f"at {where}: {self._show(inst)} is not one of {self._show(s['enum'], 80)}")
        if "const" in s and not self._same(inst, s["const"]):
            p.append(f"at {where}: {self._show(inst)} is not {self._show(s['const'])}")
        if isinstance(inst, dict):
            props: dict[str, Any] = s["properties"] if isinstance(s.get("properties"), dict) else {}
            pats: dict[str, Any] = s["patternProperties"] if isinstance(s.get("patternProperties"), dict) else {}
            for r in s.get("required", []) if isinstance(s.get("required"), list) else []:
                try:
                    missing = r not in inst
                except TypeError:  # a name that cannot be looked up (a list, an object) names no property
                    continue
                if missing:
                    p.append(f"at {where}: required property {r!r} is missing")
            for k, v in inst.items():
                sub = f"{at}/{k}"
                matched = False
                if k in props:
                    matched = True
                    p += self._v(v, props[k], sub, depth + 1)
                for pat, ps in pats.items():
                    hit = self._search(pat, k)
                    if hit is None:
                        # Not known whether this property is one the pattern names: it is not held against the
                        # pattern's schema, and not called an additional property either.
                        self.not_graded.add("patternProperties")
                        matched = True
                    elif hit:
                        matched = True
                        p += self._v(v, ps, sub, depth + 1)
                if not matched and "additionalProperties" in s:
                    ap = s["additionalProperties"]
                    if ap is False:
                        p.append(f"at {where}: property {k!r} is not allowed (additionalProperties: false)")
                    else:
                        p += self._v(v, ap, sub, depth + 1)
                if "propertyNames" in s:
                    p += self._v(k, s["propertyNames"], sub, depth + 1)
            if isinstance(s.get("minProperties"), int) and len(inst) < s["minProperties"]:
                p.append(f"at {where}: fewer than {s['minProperties']} properties")
            if isinstance(s.get("maxProperties"), int) and len(inst) > s["maxProperties"]:
                p.append(f"at {where}: more than {s['maxProperties']} properties")
        if isinstance(inst, list):
            pre: list[Any] = s["prefixItems"] if isinstance(s.get("prefixItems"), list) else []
            for i, v in enumerate(inst):
                if i < len(pre):
                    p += self._v(v, pre[i], f"{at}/{i}", depth + 1)
                elif "items" in s:
                    p += self._v(v, s["items"], f"{at}/{i}", depth + 1)
            if isinstance(s.get("minItems"), int) and len(inst) < s["minItems"]:
                p.append(f"at {where}: fewer than {s['minItems']} items")
            if isinstance(s.get("maxItems"), int) and len(inst) > s["maxItems"]:
                p.append(f"at {where}: more than {s['maxItems']} items")
            if s.get("uniqueItems") is True and len({self._c(x) for x in inst}) < len(inst):
                p.append(f"at {where}: items are not unique")
        if isinstance(inst, str):
            if isinstance(s.get("minLength"), int) and len(inst) < s["minLength"]:
                p.append(f"at {where}: shorter than {s['minLength']} characters")
            if isinstance(s.get("maxLength"), int) and len(inst) > s["maxLength"]:
                p.append(f"at {where}: longer than {s['maxLength']} characters")
            if isinstance(s.get("pattern"), str):
                hit = self._search(s["pattern"], inst)
                if hit is None:
                    self.not_graded.add("pattern")
                elif not hit:
                    p.append(f"at {where}: {inst[:60]!r} does not match {s['pattern']!r}")
        if _type_ok(inst, "number"):
            for k in ("minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum"):
                b = s.get(k)
                if not _type_ok(b, "number"):
                    continue
                bad = {"minimum": inst < b, "maximum": inst > b, "exclusiveMinimum": inst <= b,
                       "exclusiveMaximum": inst >= b}[k]
                if bad:
                    p.append(f"at {where}: {inst} violates {k} {b}")
            m: Any = s.get("multipleOf")
            if _type_ok(m, "number") and m > 0:
                try:
                    multiple = float(inst / m).is_integer()
                except OverflowError:  # a number past a double on either side: the division cannot be made here
                    self.not_graded.add("multipleOf")
                else:
                    if not multiple:
                        p.append(f"at {where}: {inst} is not a multiple of {m}")
        for k in ("allOf", "anyOf", "oneOf"):
            subs = s.get(k)
            if not isinstance(subs, list):
                continue
            res = [self._v(inst, x, at, depth + 1) for x in subs]
            ok = sum(1 for r in res if not r)
            if k == "allOf":
                for r in res:
                    p += r
            elif k == "anyOf" and ok == 0:
                p.append(f"at {where}: matches none of anyOf ({'; '.join(r[0] for r in res if r)[:160]})")
            elif k == "oneOf" and ok != 1:
                p.append(f"at {where}: matches {ok} of oneOf, not exactly 1")
        if "not" in s and not self._v(inst, s["not"], at, depth + 1):
            p.append(f"at {where}: matches a schema under not")
        return p


class _OverWork(Exception):
    """A schema spent its WORK_LIMIT: Validator.validate stops and reports it not graded."""


def _canon(v: Any) -> str:
    return json.dumps(v, sort_keys=True, separators=(",", ":"))


def _external_refs(s: Any, at: str = "") -> list[str]:
    out: list[str] = []
    if isinstance(s, dict):
        for k, v in s.items():
            if k in ("$ref", "$id") and isinstance(v, str) and not v.startswith("#"):
                out.append(f"{at or '/'}: {k} {v!r} is not a same-document fragment")
            elif k not in ("enum", "const", "examples", "default"):
                out += _external_refs(v, f"{at}/{k}")
    elif isinstance(s, list):
        for i, v in enumerate(s):
            out += _external_refs(v, f"{at}/{i}")
    return out


def check_bazaar(pr: Any) -> list[CheckResult]:
    """P9 on a decoded PaymentRequired. Emitted only when the 402 carries extensions.bazaar; nothing to grade otherwise."""
    from .harness import result

    ext = pr.get("extensions") if isinstance(pr, dict) else None
    bz = ext.get("bazaar") if isinstance(ext, dict) else None
    if bz is None:
        return []
    probs: list[str] = []
    if not isinstance(bz, dict):
        return [result(P9, False, {"problems": ["extensions.bazaar is not an object"]})]
    info, schema = bz.get("info"), bz.get("schema")
    if not isinstance(info, dict):
        probs.append("extensions.bazaar.info is missing or not an object")
    if not isinstance(schema, dict):
        probs.append("extensions.bazaar.schema is missing or not an object")
    if probs:
        return [result(P9, False, {"problems": probs})]
    assert isinstance(info, dict) and isinstance(schema, dict)
    declared = schema.get("$schema")
    if declared is not None and str(declared).rstrip("#") != DRAFT_2020_12:
        probs.append(f"schema declares $schema {declared!r}; the bazaar extension requires Draft 2020-12")
    probs += _external_refs(schema)
    v = Validator(schema)
    probs += v.validate(info)
    inp = info.get("input")
    if isinstance(inp, dict) and inp.get("type") not in ("http", "mcp"):
        probs.append(f"info.input.type is {inp.get('type')!r}, not \"http\" or \"mcp\"")
    detail: Json = {"problems": probs[:20], "input_type": inp.get("type") if isinstance(inp, dict) else None}
    if v.not_graded:
        detail["keywords_not_graded"] = sorted(v.not_graded)
    if v.why_not:  # a pattern that got no answer is not an ordinary pass: the result says why it got none
        detail["patterns_not_graded_because"] = sorted(v.why_not)
    if probs:
        detail["fix"] = ("make the example in info match the schema, or the schema match what the endpoint accepts; "
                         "a facilitator validates info against schema before cataloging")
    return [result(P9, not probs, detail)]


# ---------------- /.well-known/x402 ----------------
def well_known_url(url: str) -> str:
    u = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit((u.scheme, u.netloc, "/.well-known/x402", "", ""))


def fetch_well_known(url: str, timeout: float = 15, opener: Any = None) -> Json:
    from .harness import MAX_BYTES, user_agent

    req = urllib.request.Request(well_known_url(url), method="GET",
                                 headers={"accept": "application/json", "user-agent": user_agent()})
    try:
        from . import pacing

        with (opener or pacing.urlopen_no_redirect)(req, timeout=timeout) as r:   # XC-142: no redirect followed
            status, body = int(r.status), r.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as e:
        status, body = int(e.code), e.read(MAX_BYTES + 1)
    doc: Any = None
    try:
        doc = untrusted.loads(body) if status == 200 else None
    except ValueError:
        doc = ValueError
    return {"url": req.full_url, "status": status, "doc": doc}


def _same_site(url: str, host: str) -> bool:
    try:
        u = urllib.parse.urlsplit(url)
        h = (u.hostname or "").lower()
    except ValueError:  # a URL in the manifest that does not parse (a broken IPv6 literal) is on no site
        return False
    base = host.lower()
    return u.scheme == "https" and (h == base or h.endswith("." + base))


def _strip(url: str) -> str:
    """scheme://host[:port]/path, with no query, fragment or trailing slash; "" for a URL that does not parse (a port
    out of range, a broken IPv6 literal), which then equals no other URL's."""
    try:
        u = urllib.parse.urlsplit(url)
        port = u.port
    except ValueError:
        return ""
    return urllib.parse.urlunsplit((u.scheme, (u.hostname or "").lower() + (f":{port}" if port else ""),
                                    u.path.rstrip("/") or "/", "", ""))


def _list(v: Any) -> list[Any]:
    """v when it is a list, else nothing to walk: a manifest member that should be a list may be anything."""
    return v if isinstance(v, list) else []


def _resource_urls(doc: Json) -> list[str]:
    out: list[str] = []
    for r in _list(doc.get("resources")):
        if isinstance(r, str):
            out.append(r)
        elif isinstance(r, dict):
            for k in ("url", "resource"):
                if isinstance(r.get(k), str):
                    out.append(r[k])
                    break
    for r in _list(doc.get("remotes")):  # MCP servers listed as remotes (the MCP registry's server.json shape)
        if isinstance(r, dict) and isinstance(r.get("url"), str):
            out.append(r["url"])
    return out


def _declared_terms(doc: Json, target: str) -> list[Json]:
    terms: list[Json] = []

    def add(a: Any) -> None:
        for x in a if isinstance(a, list) else [a]:
            if isinstance(x, dict):
                terms.append(x)

    add(doc.get("accepts"))
    for r in _list(doc.get("resources")):
        if isinstance(r, dict) and _strip(str(r.get("url") or r.get("resource") or "")) == _strip(target):
            add(r.get("accepts"))
    return terms


def check_well_known(wk: Json, target: str, offers: list[Any]) -> list[CheckResult]:
    """P10. `wk` is fetch_well_known's answer; `offers` the live accepts[]. A host with no manifest (404) has nothing
    to grade, and gets no P10 result; the manifest is optional."""
    from .harness import result

    if wk["status"] == 404 or wk["status"] == 410:
        return []
    probs: list[str] = []
    doc = wk["doc"]
    if wk["status"] != 200:
        return [result(P10, False, {"http": wk["status"], "problems": ["the manifest URL answered neither 200 nor 404"]},
                       severity="warning")]
    if not isinstance(doc, dict):
        return [result(P10, False, {"http": 200, "problems": ["the manifest is not a JSON object"]}, severity="warning")]
    host = urllib.parse.urlsplit(target).hostname or ""
    v = doc.get("x402Version")
    if v is not None and v not in (1, 2):
        probs.append(f"x402Version is {v!r}, not 1 or 2")
    urls = _resource_urls(doc)
    for u in urls:
        if not _same_site(u, host):
            probs.append(f"listed resource {u!r} is not HTTPS on this host or a subdomain of it")
    if doc.get("resources") is not None and _strip(target) not in {_strip(u) for u in urls}:
        probs.append(f"the paid URL {_strip(target)} is not listed in resources")
    live = [a for a in offers if isinstance(a, dict)]
    compared = []
    for t in _declared_terms(doc, target):
        keys = [k for k in ("scheme", "network", "asset", "payTo") if isinstance(t.get(k), str)]
        match = [a for a in live if all(str(a.get(k, "")).lower() == str(t[k]).lower() for k in keys)]
        row: Json = {"declared": {k: t[k] for k in keys}, "matches_live_offer": bool(match)}
        if not match:
            probs.append("declared terms " + json.dumps(row["declared"], sort_keys=True) + " match no live offer")
        elif isinstance(t.get("amount"), str) and re.fullmatch(r"[0-9]+", t["amount"]) \
                and not any(str(a.get("amount")) == t["amount"] for a in match):
            probs.append(f"declared amount {t['amount']} differs from the live amount {match[0].get('amount')}")
        compared.append(row)
    return [result(P10, not probs, {"manifest": wk["url"], "listed": len(urls), "terms_compared": compared,
                                    "problems": probs[:20]}, severity="warning")]
