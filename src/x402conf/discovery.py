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

import hashlib
import json
import math
import re
import urllib.error
import urllib.parse
import urllib.request
from fractions import Fraction
from typing import Any

from . import untrusted
from .types import CheckResult, Json

P9 = "P9 the bazaar discovery info (info.input and its examples) validates against the schema the endpoint declares"
P10 = "P10 the /.well-known/x402 manifest lists the paid URL on its own origin and its terms match the live offer"
# XC-347: P9 holds a declaration to the schema its seller sends, so a seller whose own schema allows a mistake passes.
P13 = ("P13 a bazaar declaration is free of two known traps: bodyFields, and a NUL escape in a schema pattern (the "
       "seller's own schema is what the extension makes binding: a warning)")
LINT_NODES = 20_000   # how much of a declaration the lint walks; past it P13 says that it stopped
# One schema's budget of work. A schema is the endpoint's, so its size and shape are too: thirty definitions that each
# refer twice to the next are a few kilobytes and a thousand million steps, and twenty thousand patterns against twenty
# thousand keys need no slow pattern at all. A step is one visit of a value with a subschema or one comparison with an
# enum member; a pattern match, which crosses to a child process, costs MATCH_COST steps. A count, not a clock: the
# same schema gets the same answer on a slow machine. The matches that do not end share PATTERN_BUDGET_S: each is
# charged the matcher's limit, so five of them fit at two seconds each, and the patterns after them are not run.
# A schema that runs into one of these limits is never passed (Validator.could_not_grade).
WORK_LIMIT = 250_000
MATCH_COST = 40
PATTERN_BUDGET_S = 10.0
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

    A schema of ours (the matrix row schema) is trusted: with no matcher its patterns run in this process, as they
    always did. The schema of an endpoint is not, and neither is the instance beside it: give a Matcher
    (untrusted.DEFAULT) and every regular expression is run in a child process with a time limit.

    The endpoint never chooses its verdict. A problem that was established is returned, whatever limit the schema runs
    into afterwards; and a schema that ran into a limit with no problem established is not passed: validate() lists the
    limits in could_not_grade, and the caller must not call the instance valid. To that end:
    - Every keyword that is not a pattern is checked over the whole instance first, in a walk of its own, so a long
      list of pattern-checked values cannot use up the steps before a plain fault beside it is reached.
    - A value is then walked again with the patterns. One match that does not end stops only that match; the matches
      that do not end share PATTERN_BUDGET_S, and the steps are counted (WORK_LIMIT, MATCH_COST per match). When this
      walk runs to its end its list is the answer; only when it is cut short are the first walk's problems added.
    - What could not be decided is kept apart from what is wrong: under anyOf, oneOf and not, a branch that could not
      be decided neither satisfies nor violates the keyword, and no problem is made of it.
    A pattern that Python's re does not compile, and a place where no child process can be started, are limits of
    ours, not of the schema: the keyword goes into not_graded and nothing is concluded from it, as before; why_not
    says which it was.
    """

    def __init__(self, schema: Any, matcher: untrusted.Matcher | None = None) -> None:
        self.root = schema
        self.not_graded: set[str] = set()
        self.why_not: set[str] = set()       # why a pattern was not graded, when the reason is ours
        self.could_not_grade: list[str] = []  # the limits the schema ran into, when the grading did not reach its end
        self._matcher = matcher
        self._patterns = True
        self._saw_pattern = False
        self._work = 0
        self._spent = False
        self._lost_s = 0.0
        self._limits: set[str] = set()
        self._canon: dict[int, str] = {}
        self._excerpt: dict[tuple[int, int], str] = {}
        self._enums: dict[int, tuple[set[Any], set[tuple[bool, str]]]] = {}
        self._matched: dict[tuple[str, str], bool] = {}

    def validate(self, inst: Any) -> list[str]:
        # Written-out values are kept by id(), which is only theirs while this call holds the instance: start empty.
        self._canon, self._excerpt, self._enums, self._matched = {}, {}, {}, {}
        self.could_not_grade = []
        self._saw_pattern = False
        first, unknown = self._walk(inst, patterns=False)
        if not self._saw_pattern:
            if unknown:
                self.could_not_grade = sorted(self._limits)
            return first
        second, unknown = self._walk(inst, patterns=True)
        if not unknown:
            return second  # it ran to its end, so it is the whole list: one fault, one line, in the words used before
        # Cut short: what the first walk established still stands, beside what this one got to.
        self.could_not_grade = sorted(self._limits)
        seen = set(second)
        return second + [p for p in first if p not in seen]

    def _walk(self, inst: Any, patterns: bool) -> tuple[list[str], bool]:
        self._patterns, self._work, self._spent, self._lost_s, self._limits = patterns, 0, False, 0.0, set()
        return self._v(inst, self.root, "", 0)

    def _over(self, steps: int) -> bool:
        """Counts steps; True once this walk has used WORK_LIMIT, and from then on."""
        if not self._spent:
            self._work += steps
            if self._work > WORK_LIMIT:
                self._spent = True
                self._limits.add(f"the schema and its example need more than {WORK_LIMIT} steps to check")
        return self._spent

    def _match(self, pattern: str, text: str, keyword: str) -> tuple[bool | None, bool]:
        """(the answer, undecided). (None, False): not graded for a reason of ours, nothing concluded. (None, True):
        not decided: the first walk runs no pattern, or the schema ran into a limit."""
        self._saw_pattern = True
        if not self._patterns:
            return None, True
        if self._matcher is None:  # a schema of ours
            try:
                return re.search(pattern, text) is not None, False
            except re.error:
                self.not_graded.add(keyword)
                return None, False
        known = self._matched.get((pattern, text))
        if known is not None:  # the same pattern on the same text: asked once
            return known, self._over(1)
        if self._over(MATCH_COST):
            return None, True
        if self._lost_s >= PATTERN_BUDGET_S:
            self._limits.add(f"its patterns had used the {PATTERN_BUDGET_S:g} s set aside for matches that do not end")
            return None, True
        hit, why = self._matcher.search_why(pattern, text)
        if hit is not None:
            self._matched[(pattern, text)] = hit
            return hit, False
        if why in (untrusted.NOT_COMPILED, untrusted.NO_CHILD):
            self.not_graded.add(keyword)
            self.why_not.add(why)
            return None, False
        self._lost_s += self._matcher.limit_s
        self._limits.add(f"{keyword}: {why}")
        return None, True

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

    def _in_enum(self, inst: Any, enum: list[Any]) -> bool | None:
        """inst is the same as a member of enum, as _same decides it; None when the steps ran out. The members are
        written out once: an enum of thousands held against thousands of values is a lookup each, not a walk each."""
        got = self._enums.get(id(enum))
        if got is None:
            if self._over(len(enum)):
                return None
            numbers = {e for e in enum if _type_ok(e, "number") and e == e}  # a NaN is the same as nothing
            got = self._enums[id(enum)] = (numbers, {(isinstance(e, bool), self._c(e)) for e in enum
                                                     if not _type_ok(e, "number")})
        if _type_ok(inst, "number"):
            return inst in got[0] if inst == inst else False
        return (isinstance(inst, bool), self._c(inst)) in got[1]

    def _show(self, v: Any, n: int = 60) -> str:
        """The first n characters of v as JSON, for a message; worked out once for a list or an object."""
        if not isinstance(v, dict | list):
            return json.dumps(v)[:n]
        got = self._excerpt.get((id(v), n))
        if got is None:
            got = self._excerpt[(id(v), n)] = json.dumps(v)[:n]
        return got

    def _v(self, inst: Any, s: Any, at: str, depth: int) -> tuple[list[str], bool]:  # noqa: C901
        """(problems established, undecided). Undecided: something under this value could not be decided, so that no
        problem here does not mean the value is valid."""
        where = at or "/"
        if self._over(1):
            return [], True
        if depth > 64:
            return [f"at {where}: schema nests more than 64 levels (a $ref cycle?)"], False
        if s is True or s == {}:
            return [], False
        if s is False:
            return [f"at {where}: the schema allows nothing here"], False
        if not isinstance(s, dict):
            return [f"at {where}: the schema is not an object or a boolean"], False
        p: list[str] = []
        und = False
        for k in s:
            if k not in _ASSERTIONS and k not in ANNOTATIONS:
                self.not_graded.add(k)
        if "$ref" in s:
            ref = s["$ref"]
            if not (isinstance(ref, str) and ref.startswith("#")):
                return [f"at {where}: $ref {ref!r} is not a same-document reference"], False
            try:
                r, u = self._v(inst, _pointer(self.root, ref), at, depth + 1)
            except (KeyError, IndexError, ValueError, TypeError):
                return [f"at {where}: $ref {ref!r} does not resolve"], False
            p += r
            und = und or u
        if "type" in s:
            ts = s["type"] if isinstance(s["type"], list) else [s["type"]]
            if not any(_type_ok(inst, str(t)) for t in ts):
                p.append(f"at {where}: {self._show(inst)} is not of type {' or '.join(map(str, ts))}")
                return p, und  # the other keywords would only repeat the type mismatch
        if "enum" in s and isinstance(s["enum"], list):
            among = self._in_enum(inst, s["enum"])
            if among is None:
                return p, True
            if not among:
                p.append(f"at {where}: {self._show(inst)} is not one of {self._show(s['enum'], 80)}")
        if "const" in s and not self._same(inst, s["const"]):
            p.append(f"at {where}: {self._show(inst)} is not {self._show(s['const'])}")
        if isinstance(inst, dict):
            props: dict[str, Any] = s["properties"] if isinstance(s.get("properties"), dict) else {}
            pats: dict[str, Any] = s["patternProperties"] if isinstance(s.get("patternProperties"), dict) else {}
            for name in s.get("required", []) if isinstance(s.get("required"), list) else []:
                try:
                    missing = name not in inst
                except TypeError:  # a list or an object can be no property's name
                    missing = True
                if missing:
                    p.append(f"at {where}: required property {name!r} is missing")
            for k, v in inst.items():
                sub = f"{at}/{k}"
                matched = maybe = False
                if k in props:
                    matched = True
                    r, u = self._v(v, props[k], sub, depth + 1)
                    p += r
                    und = und or u
                if pats and not self._patterns:  # the first walk runs no pattern: one answer for them all
                    self._saw_pattern = True
                    maybe = und = True
                for pat, ps in pats.items() if self._patterns else ():
                    if self._spent:  # out of steps: the patterns not yet asked stay unasked
                        maybe = und = True
                        break
                    hit, u = self._match(pat, k, "patternProperties")
                    und = und or u
                    if hit:
                        matched = True
                        r, u = self._v(v, ps, sub, depth + 1)
                        p += r
                        und = und or u
                    elif hit is None:
                        maybe = True  # not known whether the pattern names this property
                # A property that a pattern without an answer may have named is not called an additional one.
                if not matched and not maybe and "additionalProperties" in s:
                    ap = s["additionalProperties"]
                    if ap is False:
                        p.append(f"at {where}: property {k!r} is not allowed (additionalProperties: false)")
                    else:
                        r, u = self._v(v, ap, sub, depth + 1)
                        p += r
                        und = und or u
                if "propertyNames" in s:
                    r, u = self._v(k, s["propertyNames"], sub, depth + 1)
                    p += r
                    und = und or u
            if isinstance(s.get("minProperties"), int) and len(inst) < s["minProperties"]:
                p.append(f"at {where}: fewer than {s['minProperties']} properties")
            if isinstance(s.get("maxProperties"), int) and len(inst) > s["maxProperties"]:
                p.append(f"at {where}: more than {s['maxProperties']} properties")
        if isinstance(inst, list):
            pre: list[Any] = s["prefixItems"] if isinstance(s.get("prefixItems"), list) else []
            for i, v in enumerate(inst):
                if i < len(pre):
                    r, u = self._v(v, pre[i], f"{at}/{i}", depth + 1)
                elif "items" in s:
                    r, u = self._v(v, s["items"], f"{at}/{i}", depth + 1)
                else:
                    continue
                p += r
                und = und or u
            if isinstance(s.get("minItems"), int) and len(inst) < s["minItems"]:
                p.append(f"at {where}: fewer than {s['minItems']} items")
            if isinstance(s.get("maxItems"), int) and len(inst) > s["maxItems"]:
                p.append(f"at {where}: more than {s['maxItems']} items")
            if s.get("uniqueItems") is True:
                if self._over(len(inst)):
                    return p, True
                if len({self._c(x) for x in inst}) < len(inst):
                    p.append(f"at {where}: items are not unique")
        if isinstance(inst, str):
            if isinstance(s.get("minLength"), int) and len(inst) < s["minLength"]:
                p.append(f"at {where}: shorter than {s['minLength']} characters")
            if isinstance(s.get("maxLength"), int) and len(inst) > s["maxLength"]:
                p.append(f"at {where}: longer than {s['maxLength']} characters")
            if isinstance(s.get("pattern"), str):
                hit, u = self._match(s["pattern"], inst, "pattern")
                und = und or u
                if hit is False:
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
            if _type_ok(m, "number") and m > 0 and not _multiple(inst, m):
                p.append(f"at {where}: {inst} is not a multiple of {m}")
        for k in ("allOf", "anyOf", "oneOf"):
            subs = s.get(k)
            if not isinstance(subs, list):
                continue
            res = [self._v(inst, x, at, depth + 1) for x in subs]
            holds = sum(1 for r, u in res if not r and not u)      # branches the value is known to satisfy
            open_ = sum(1 for r, u in res if not r and u)          # branches with no problem, but not decided
            if k == "allOf":
                for r, u in res:
                    p += r
                    und = und or u
            elif k == "anyOf":
                if holds == 0 and open_ == 0:
                    p.append(f"at {where}: matches none of anyOf ({'; '.join(r[0] for r, _ in res if r)[:160]})")
                elif holds == 0:
                    und = True
            elif open_ == 0:
                if holds != 1:
                    p.append(f"at {where}: matches {holds} of oneOf, not exactly 1")
            elif holds > 1:
                p.append(f"at {where}: matches at least {holds} of oneOf, not exactly 1")
            else:
                und = True
        if "not" in s:
            r, u = self._v(inst, s["not"], at, depth + 1)
            if not r and not u:
                p.append(f"at {where}: matches a schema under not")
            elif not r:
                und = True
        return p, und


def _multiple(x: Any, m: Any) -> bool:
    """x is a multiple of m (m > 0). As it always was for every pair a double can hold; exact for an integer past a
    double, where the division raised."""
    try:
        return float(x / m).is_integer()
    except OverflowError:
        pass
    try:
        return Fraction(x) % Fraction(m) == 0
    except (OverflowError, ValueError):  # m is an infinity: every finite number divided by it is 0
        return True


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


# A NUL as a pattern can hold it: the character itself (a JSON "\\u0000" becomes it), or one of the regex escapes for it.
_NUL = re.compile(r"\x00|(?<!\\)(?:\\\\)*\\(?:x00|u0000|u\{0+\}|0(?![0-9])|c@)")


def bazaar_lint(pr: Any) -> list[CheckResult]:
    """P13 on a decoded PaymentRequired, beside P9: two mistakes that P9 cannot see when the seller's own schema allows
    them. Emitted only when extensions.bazaar is an object. It walks info and schema with a stack and a budget, never by
    recursion: the declaration is a stranger's text. bazaar-lint.ts is the same."""
    from .harness import result

    ext = pr.get("extensions") if isinstance(pr, dict) else None
    bz = ext.get("bazaar") if isinstance(ext, dict) else None
    if not isinstance(bz, dict):
        return []
    probs: list[str] = []
    seen = 0
    stack: list[tuple[str, Any]] = [("info", bz.get("info")), ("schema", bz.get("schema"))]
    while stack and seen < LINT_NODES:
        at, v = stack.pop()
        seen += 1
        if isinstance(v, dict):
            for k, x in v.items():
                here = f"{at}.{k}"[:200]
                if k == "bodyFields":
                    probs.append(f"{here}: bodyFields is not a field of the pinned extension, which names body and bodyType")
                if at.startswith("schema") and k == "pattern" and isinstance(x, str) and _NUL.search(x):
                    probs.append(f"{here}: the pattern holds a NUL escape, which some validators refuse")
                if at.startswith("schema") and k == "patternProperties" and isinstance(x, dict):
                    probs += [f"{here}: a pattern holds a NUL escape, which some validators refuse"
                              for name in x if isinstance(name, str) and _NUL.search(name)]
                stack.append((here, x))
        elif isinstance(v, list):
            stack += [(f"{at}[{i}]"[:200], x) for i, x in enumerate(v)]
    detail: Json = {"problems": sorted(probs)[:20]}
    if stack:
        detail["stopped_after"] = LINT_NODES
    return [result(P13, not probs, detail, severity="warning")]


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
    v = Validator(schema, matcher=untrusted.DEFAULT)
    found = v.validate(info)
    probs += found
    inp = info.get("input")
    if isinstance(inp, dict) and inp.get("type") not in ("http", "mcp"):
        probs.append(f"info.input.type is {inp.get('type')!r}, not \"http\" or \"mcp\"")
    # The schema ran into a limit and the walk did not reach its end. Whatever was established stands; with nothing
    # established the info is still not known to be valid, so P9 is not passed. The endpoint never chooses its verdict.
    limited = bool(v.could_not_grade) and not found
    if limited:
        probs.append("the suite could not check info against this schema to the end (" + "; ".join(v.could_not_grade)
                     + "), so P9 is not passed; this is not a statement that the schema is wrong")
    detail: Json = {"problems": probs[:20], "input_type": inp.get("type") if isinstance(inp, dict) else None}
    if v.could_not_grade:
        detail["could_not_grade"] = v.could_not_grade
    if v.not_graded:
        detail["keywords_not_graded"] = sorted(v.not_graded)
    if v.why_not:  # a pattern that got no answer for a reason of ours: the result says which
        detail["patterns_not_graded_because"] = sorted(v.why_not)
    if limited and len(probs) == 1:
        detail["fix"] = ("a schema and example that can be checked within the suite's limits: fewer steps, and "
                         "patterns whose match ends")
    elif probs:
        detail["fix"] = ("make the example in info match the schema, or the schema match what the endpoint accepts; "
                         "a facilitator validates info against schema before cataloging")
    return [result(P9, not probs, detail)]


# ---------------- /.well-known/x402 ----------------
def well_known_url(url: str) -> str:
    u = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit((u.scheme, u.netloc, "/.well-known/x402", "", ""))


def _origin(url: str) -> tuple[str, str, int | None] | None:
    try:
        u = urllib.parse.urlsplit(url)
        port = u.port or {"http": 80, "https": 443}.get(u.scheme)
    except ValueError:
        return None
    if u.scheme not in ("http", "https") or not u.hostname or u.username is not None or u.password is not None:
        return None
    return u.scheme, u.hostname.lower(), port


def same_origin(url: str, manifest: str) -> bool:
    """XC-337: a named manifest is read on the paid URL's own origin only."""
    a = _origin(url)
    return a is not None and a == _origin(manifest)


class _NotJson:
    """What a 200 answer holds in place of a document when its body is not JSON (XC-262)."""


NOT_JSON = _NotJson()


def fetch_well_known(url: str, timeout: float = 15, opener: Any = None, at: str | None = None) -> Json:
    """One GET of the origin's /.well-known/x402, or of `at`, a manifest named in its place on the same origin (XC-337)."""
    from . import pacing
    from .harness import MAX_BYTES, user_agent

    pacing.require_http(url)
    if at is not None and not same_origin(url, at):
        raise ValueError("the named manifest is on another origin than the paid URL")
    req = urllib.request.Request(at or well_known_url(url), method="GET",
                                 headers={"accept": "application/json", "user-agent": user_agent()})
    location: str | None = None
    kind = ""
    try:
        with (opener or pacing.urlopen_no_redirect)(req, timeout=timeout) as r:   # XC-142: no redirect followed
            status, body = int(r.status), r.read(MAX_BYTES + 1)
            kind = str((getattr(r, "headers", None) or {}).get("Content-Type") or "")
    except urllib.error.HTTPError as e:
        status, body = int(e.code), e.read(MAX_BYTES + 1)
        location = e.headers.get("Location") if e.headers else None
    doc: Any = None
    try:
        doc = untrusted.loads(body) if status == 200 else None
    except ValueError:
        doc = NOT_JSON
    return {"url": req.full_url, "status": status, "doc": doc,
            "sha256": hashlib.sha256(body).hexdigest() if status == 200 else None,
            **({"html": True} if status == 200 and not isinstance(doc, dict) and _is_html(kind, body) else {}),
            **({"named": True, "location": location} if at else {})}


def _is_html(content_type: str, body: bytes) -> bool:
    """A page for a person: its type says so, or its first bytes do (XC-423)."""
    return (content_type.split(";")[0].strip().lower() in ("text/html", "application/xhtml+xml")
            or body[:200].lstrip(b"\xef\xbb\xbf \t\r\n").lower().startswith((b"<!doctype html", b"<html")))


def manifests_asked(runs: list[Json], manifests: dict[str, Json], at: str | None = None) -> list[Json]:
    """XC-423: one entry for each manifest a run with --well-known was to read; paid addresses of one origin share one.
    `status` is there only when an answer came, `read` says whether P10 had a manifest in hand, and `reason` says why
    not. It restates what the run did: nothing is requested here, and no verdict comes from it."""
    out: dict[str, Json] = {}
    for run in runs:
        key = at or well_known_url(run["target"])
        wk = manifests.get(key)
        if wk is None:
            why = ("the request cap was reached before the paid address was asked" if run.get("skipped") and "http" not in run
                   else "the paid address gave no answer" if "http" not in run
                   else f"the paid address answered {run['http']}, not 402")
            out.setdefault(key, {"manifest": key, "read": False, "reason": f"not requested: {why}"})
        elif wk.get("skipped"):
            out[key] = {"manifest": key, "read": False, "reason": "not requested: the request cap was reached"}
        elif wk.get("error"):
            out[key] = {"manifest": key, "read": False, "reason": f"no answer came: {wk['error']}"}
        else:
            read = isinstance(wk["doc"], dict)
            out[key] = {"manifest": key, "status": wk["status"], "read": read,
                        **({} if read else {"reason": "an HTML page came, no manifest" if wk.get("html")
                                            else "what came is no JSON object" if wk["status"] == 200
                                            else f"the address answered {wk['status']}"})}
    return list(out.values())


def manifest_lines(entries: list[Json], graded: set[str]) -> list[str]:
    """One line for a person for each manifest that was not read and of which P10 said nothing. `graded`: the manifests
    P10 gave a result for; that result says already what was wrong."""
    out = []
    for e in entries:
        if e["read"] or e["manifest"] in graded:
            continue
        head = f"no manifest was read at {e['manifest']} ({e['reason']}), so P10 graded nothing."
        out.append(head if e["reason"].startswith("not requested") else head +
                   " No manifest is owed. If this seller has one at another address of the same origin, name it with "
                   "--well-known-url URL; some sellers serve /.well-known/x402.json. No other address was asked.")
    return out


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


# XC-404: the names under which manifests write a price that P10 does not compare. Only these names are ever repeated.
PRICE_FIELDS = ("priceUsd", "priceUsdc", "price", "usd", "amountAtomic", "maxAmountRequired")
_ATOMIC = re.compile(r"[0-9]+")


# XC-439: the names under which an entry may say what it prices. P10 compares url and resource alone.
ADDRESS_FIELDS = ("url", "resource", "path", "endpoint", "route", "uri", "href")


def _prices_without_address(doc: Json) -> str | None:
    """A problem that counts the entries of resources with a price and no address, by place, and repeats none of their text."""
    entries = _list(doc.get("resources"))
    at = [n for n, r in enumerate(entries, 1) if isinstance(r, dict)
          and any(k in r for k in (*PRICE_FIELDS, "amount", "accepts"))
          and not any(isinstance(r.get(k), str) and r[k].strip() for k in ADDRESS_FIELDS)]
    if not at:
        return None
    places = ", ".join(map(str, at[:10])) + (" and more" if len(at) > 10 else "")
    return (f"{len(at)} of {len(entries)} entries in resources state{'s' if len(at) == 1 else ''} a price and no address "
            f"(place {places}), so nobody can tell what the price is for")


def _atomic(v: Any) -> bool:
    return isinstance(v, str) and _ATOMIC.fullmatch(v) is not None


def _price_note(doc: Json, target: str, matched: list[Json]) -> str:
    """Why P10 compared no price for the paid URL; `matched` holds the declared terms that match a live offer. It names
    known fields and never repeats a value of the manifest."""
    declared = _declared_terms(doc, target)
    elsewhere = any(_atomic(t.get("amount")) for t in declared)  # comparable, but in terms that match no live offer
    terms = matched or declared
    if elsewhere and not matched:
        return "no price was compared: the terms the manifest declares for this URL match no live offer"
    entries = [r for r in _list(doc.get("resources")) if isinstance(r, dict)
               and _strip(str(r.get("url") or r.get("resource") or "")) == _strip(target)]
    found = [k for k in PRICE_FIELDS if any(k in o for o in [doc, *entries, *terms])]
    if any("amount" in t for t in terms):
        found.append("amount")
    if found:
        return ("no price was compared: the manifest states one in a form that is not compared (" + ", ".join(found)
                + "); accepts[].amount as a string of atomic units is")
    if elsewhere:
        return "no price was compared: the declared terms that match a live offer state none in accepts[].amount"
    return "no price was compared: the manifest states none for this URL in accepts[].amount"


def check_well_known(wk: Json, target: str, offers: list[Any]) -> list[CheckResult]:
    """P10. `wk` is fetch_well_known's answer; `offers` the live accepts[]. A host with no manifest (404) has nothing
    to grade, and gets no P10 result; the manifest is optional."""
    from .harness import result

    if wk.get("named") and wk["status"] != 200:   # XC-337: a file the caller named is expected to be there
        why = (f"the named manifest redirects to {str(wk.get('location'))[:200]}: not followed"
               if 300 <= wk["status"] < 400 else "the named manifest did not answer 200")
        return [result(P10, False, {"http": wk["status"], "manifest": wk["url"], "problems": [why]}, severity="warning")]
    if wk["status"] == 404 or wk["status"] == 410:
        return []
    probs: list[str] = []
    doc = wk["doc"]
    if wk["status"] != 200:
        return [result(P10, False, {"http": wk["status"], "problems": ["the manifest URL answered neither 200 nor 404"]},
                       severity="warning")]
    if not isinstance(doc, dict):
        why = ("the manifest is not JSON: the address answered an HTML page" if wk.get("html")
               else "the manifest is not JSON" if doc is NOT_JSON else "the manifest is not a JSON object")
        return [result(P10, False, {"http": 200, "problems": [why]}, severity="warning")]
    host = urllib.parse.urlsplit(target).hostname or ""
    v = doc.get("x402Version")
    if v is not None and not untrusted.is_version(v, 1, 2):
        probs.append(f"x402Version is {v!r}, not 1 or 2")
    urls = _resource_urls(doc)
    for u in urls:
        if not _same_site(u, host):
            probs.append(f"listed resource {u!r} is not HTTPS on this host or a subdomain of it")
    if doc.get("resources") is not None and _strip(target) not in {_strip(u) for u in urls}:
        probs.append(f"the paid URL {_strip(target)} is not listed in resources")
    if (nameless := _prices_without_address(doc)) is not None:
        probs.append(nameless)
    live = [a for a in offers if isinstance(a, dict)]
    compared = []
    priced = False
    matched: list[Json] = []
    for t in _declared_terms(doc, target):
        keys = [k for k in ("scheme", "network", "asset", "payTo") if isinstance(t.get(k), str)]
        match = [a for a in live if all(str(a.get(k, "")).lower() == str(t[k]).lower() for k in keys)]
        row: Json = {"declared": {k: t[k] for k in keys}, "matches_live_offer": bool(match)}
        if not match:
            probs.append("declared terms " + json.dumps(row["declared"], sort_keys=True) + " match no live offer")
        elif _atomic(t.get("amount")):
            priced = True
            if not any(str(a.get("amount")) == t["amount"] for a in match):
                probs.append(f"declared amount {t['amount']} differs from the live amount {match[0].get('amount')}")
        if match:
            matched.append(t)
        compared.append(row)
    detail: Json = {"manifest": wk["url"], "listed": len(urls), "terms_compared": compared, "problems": probs[:20]}
    if not isinstance(doc.get("resources"), list) and not urls and not compared:   # XC-439
        detail["note"] = "nothing was compared: the manifest has no list under resources"
    elif live and not priced:
        detail["note"] = _price_note(doc, target, matched)
    return [result(P10, not probs, detail, severity="warning")]
