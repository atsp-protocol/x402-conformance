"""What produced a report, in one object with the same members from every way of running a check (XC-387), the log that
--log writes, and `x402conf evidence verify`. ts/src/evidence.ts is the twin. Nothing is signed and nothing is sent."""
from __future__ import annotations

import base64
import functools
import hashlib
import json
import os
import platform
import re
import subprocess
import time
import urllib.error
import urllib.parse
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Final

from . import __version__
from . import source_commit as SC
from .catalogue_hash import CATALOGUE_SHA256

CATALOGUE_SCHEMA: Final = "x402-conformance.check-catalog/2"
MEMBERS: Final = ("suite_version", "source_commit", "catalogue_schema", "catalogue_sha256", "checks", "target", "run_as", "os",
                  "runtime", "options", "run_at", "log_file", "log_sha256")
RUN_AS_ENV: Final = "X402CONF_RUN_AS"
LOG_SCHEMA: Final = "x402-conformance.request-log/1"
BODY_MAX: Final = 1 << 20
# Never written to a log: what lets its reader act as the caller.
SECRET: Final = frozenset({"authorization", "proxy-authorization", "cookie", "set-cookie"})
# Nor a signed payment, of version 2 or 1: whoever holds one can spend it until it ends. Its length is written (XC-474).
PAYMENT: Final = frozenset({"payment-signature", "x-payment", "sign-in-with-x"})
HIDDEN: Final = "(not written)"
REPEATS: Final = "(not written: it repeats a header the probe sent)"
SECRET_MIN: Final = 16
ROOT = Path(__file__).resolve().parent.parent.parent

commit = functools.lru_cache(maxsize=1)(SC.source_commit)


def run_as(via: str, env: Mapping[str, str] | None = None) -> str:
    """cli, ci, mcp or hosted. A hosted process says so itself; a run inside a CI job is ci, whatever started it."""
    e = os.environ if env is None else env
    if e.get(RUN_AS_ENV) == "hosted":
        return "hosted"
    if via == "mcp":
        return "mcp"
    if via in ("action", "gitlab") or e.get("GITHUB_ACTIONS") == "true" or e.get("CI", "").lower() in ("true", "1"):
        return "ci"
    return "cli"


def ran(results: list[dict[str, Any]]) -> list[str]:
    """The ids that were graded: not the ones a cap kept back, nor the ones that could not be graded."""
    return list(dict.fromkeys(str(r["check"]).split(" ")[0].rstrip(":") for r in results
                              if r.get("status") not in ("not_run", "unsupported")))


def block(results: list[dict[str, Any]], target: str, via: str, *, run_at: str | None = None,
          options: Mapping[str, Any] | None = None, log: tuple[str, str] | None = None) -> dict[str, Any]:
    return {"suite_version": __version__, "source_commit": commit(), "catalogue_schema": CATALOGUE_SCHEMA,
            "catalogue_sha256": CATALOGUE_SHA256, "checks": ran(results), "target": target, "run_as": run_as(via),
            "os": f"{platform.system().lower()} {platform.machine()}", "runtime": f"python {platform.python_version()}",
            "options": dict(options or {}), "run_at": run_at or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "log_file": log[0] if log else None, "log_sha256": log[1] if log else None}


# ---------------- the log of requests and answers ----------------
class _Read:
    """An answer whose body is kept as its reader reads it, so the log asks for no byte the check did not."""

    def __init__(self, inner: Any, entry: dict[str, Any]) -> None:
        self._inner, self._entry = inner, entry

    def read(self, *a: Any) -> bytes:
        got: bytes = self._inner.read(*a)
        self._entry["_body"] += got
        return got

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def __enter__(self) -> _Read:
        self._inner.__enter__()
        return self

    def __exit__(self, *a: Any) -> Any:
        return self._inner.__exit__(*a)


def _headers(h: Any) -> list[list[str]]:
    return [[str(k), HIDDEN if str(k).lower() in SECRET | PAYMENT else str(v)] for k, v in (h.items() if h else ())]


def _secrets(name: str, value: str) -> list[str]:
    """What an answer must not bring back into the log: the value of a credential, a token behind its scheme, and what is
    signed in a payment."""
    out = [value, *re.split(r"[ ;,]+", value)]
    if name in PAYMENT:
        try:
            whole = json.loads(base64.b64decode(value, validate=False))
            out += [p[k] for p in (whole, whole.get("payload") or {}) for k in ("signature", "transaction")
                    if isinstance(p.get(k), str)]
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            pass   # no payment: its value alone
    return [s for s in out if len(s) >= SECRET_MIN]


class RequestLog:
    """--log FILE: one JSON line for each request with its answer. The value of a credential or a payment is never written,
    its length is, and of a request's body only its size and hash: --body's file stays the caller's."""

    def __init__(self) -> None:
        self.entries: list[dict[str, Any]] = []
        self._secrets: set[str] = set()

    def _repeats(self, text: str, cut: bool = False) -> bool:
        """An answer that repeats one, as it was sent or as JSON or an address writes it. A body cut at its limit may
        end inside one."""
        forms = (text, text.replace("\\/", "/"), urllib.parse.unquote(text, errors="replace"))
        return any(s in f or (cut and s[:SECRET_MIN] in f) for s in self._secrets for f in forms)

    def wrap(self, opener: Callable[..., Any]) -> Callable[..., Any]:
        def logged(req: Any, *a: Any, **kw: Any) -> Any:
            full = hasattr(req, "full_url")
            data = getattr(req, "data", None)
            entry: dict[str, Any] = {
                "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "method": req.get_method() if full else "GET",
                "url": req.full_url if full else str(req), "request_headers": _headers(getattr(req, "headers", None)),
                "request_body": {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()} if data else None,
                "status": None, "headers": [], "_body": b""}
            hidden = [(str(k).lower(), str(v)) for k, v in (getattr(req, "headers", None) or {}).items()
                      if str(k).lower() in SECRET | PAYMENT]
            if hidden:
                entry["not_written"] = [{"header": k, "length": len(v)} for k, v in hidden]
                self._secrets.update(s for k, v in hidden for s in _secrets(k, v))
            self.entries.append(entry)
            try:
                r = opener(req, *a, **kw)
            except urllib.error.HTTPError as e:
                entry["status"], entry["headers"] = e.code, _headers(e.headers)
                body: Any = _Read(e, entry)
                raise urllib.error.HTTPError(e.url, e.code, e.msg, e.headers, body) from None
            except Exception as e:
                entry["error"] = type(e).__name__
                raise
            entry["status"], entry["headers"] = getattr(r, "status", None), _headers(getattr(r, "headers", None))
            return _Read(r, entry)
        return logged

    def write(self, path: str) -> tuple[str, str]:
        """The file's name and its sha256."""
        lines = [json.dumps({"schema": LOG_SCHEMA, "written_by": f"x402-conformance {__version__}"})]
        for n, e in enumerate(self.entries, 1):
            body: bytes = e["_body"]
            text = body[:BODY_MAX].decode("utf-8", "replace")
            headers = [[k, HIDDEN if self._repeats(v) else v] for k, v in e["headers"]]
            lines.append(json.dumps({"n": n, **{k: v for k, v in e.items() if k != "_body"}, "headers": headers,
                                     "body": REPEATS if self._repeats(text, len(body) > BODY_MAX) else text,
                                     "body_bytes_read": len(body)}))
        raw = ("\n".join(lines) + "\n").encode()
        Path(path).write_bytes(raw)
        return os.path.basename(path), hashlib.sha256(raw).hexdigest()


# ---------------- verify ----------------
def without(doc: Any) -> list[str]:
    """The targets of a results document whose object is gone, and what an object says otherwise than its result."""
    out: list[str] = []
    results = doc.get("results") if isinstance(doc, dict) else None
    for i, r in enumerate(results if isinstance(results, list) else []):
        if not (isinstance(r, dict) and isinstance(r.get("target"), str) and isinstance(r.get("checks"), list)):
            continue   # a report's own results are checks, not targets
        b = r.get("evidence")
        if not isinstance(b, dict):
            out.append(f"evidence: result {i + 1} ({r['target']}) has none")
            continue
        out += [f"{m}: result {i + 1} says otherwise" for m, v in (("target", r["target"]), ("checks", ran(r["checks"])))
                if b.get(m) != v]
    if isinstance(doc, dict) and doc.get("schema") == "x402-conformance.report/1" and isinstance(doc.get("evidence"), dict):
        b = doc["evidence"]
        rows = [r for r in (results or []) if isinstance(r, dict) and "check" in r]
        out += [f"{m}: the report says otherwise" for m, v in (("target", doc.get("target")), ("checks", ran(rows)))
                if b.get(m) != v]
    return out


def blocks(doc: Any) -> list[dict[str, Any]]:
    """The objects of a report (its own member) or of a results document (one inside each target's result, or in
    provenance.run)."""
    if not isinstance(doc, dict):
        return []
    results = doc.get("results")
    prov = doc.get("provenance")
    found = [doc.get("evidence"), prov.get("run") if isinstance(prov, dict) else None,
             *(r.get("evidence") for r in (results if isinstance(results, list) else []) if isinstance(r, dict))]
    return [b for b in found if isinstance(b, dict)]


def tag_is_missing(release: str, root: Path = ROOT) -> bool:
    """Whether this is a clone in which the release's tag can't be read, as in a shallow one."""
    if SC.checkout_head(root) is None or not re.fullmatch(r"\d+\.\d+\.\d+", release):
        return False
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git", "-C", str(root), "rev-parse", "-q", "--verify", f"refs/tags/v{release}"], capture_output=True,
                          check=False, env=env, timeout=30).returncode != 0


def released_catalogue(release: str, root: Path = ROOT) -> str | None:
    """The hash of that release's catalogue: from its tag in a checkout, else from this package when it is that release."""
    if SC.checkout_head(root) is not None and re.fullmatch(r"\d+\.\d+\.\d+", release):
        env = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, "GIT_NO_LAZY_FETCH": "1"}
        r = subprocess.run(["git", "-C", str(root), "show", f"refs/tags/v{release}:agent/catalog.json"], capture_output=True,
                           check=False, env=env, timeout=30)
        if r.returncode == 0:
            return hashlib.sha256(r.stdout).hexdigest()
    return CATALOGUE_SHA256 if release == __version__ else None


def released_commit(release: str, root: Path = ROOT) -> str | None:
    try:
        pin = json.loads((root / "matrix" / "queue" / "suite.json").read_text(encoding="utf-8"))
        rows = [pin, *(pin.get("accepted") or [])]
        return next((str(r["commit"]) for r in rows if r.get("version") == release or r.get("tag") == f"v{release}"), None)
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        return None


def verify(doc: Any, log: bytes | None = None, root: Path = ROOT) -> tuple[list[str], list[str]]:
    """The problems, each naming its member, and what could not be checked. Reads files and git objects, nothing else."""
    found = blocks(doc)
    if not found:
        return ["evidence: the file has no such object, so there is nothing to verify"], []
    bad: list[str] = without(doc)
    notes: list[str] = []
    for b in found:
        missing = [m for m in MEMBERS if m not in b]
        if missing:
            bad.append(f"evidence: without {', '.join(missing)}")
            continue
        release, sha = str(b["suite_version"]), b["source_commit"]
        want = released_catalogue(release, root)
        no_tag = f"the tag v{release} is not in this clone (a shallow one?); for the full check: git fetch --tags --unshallow"
        if want is None:
            bad.append(f"catalogue_sha256: release {release} is not known here; run the verify command of that release"
                       + (f", or: {no_tag}" if tag_is_missing(release, root) else ""))
        elif tag_is_missing(release, root):
            notes.append(f"catalogue_sha256: held against the catalogue of this copy, for {no_tag}")
        if want is not None and b["catalogue_sha256"] != want:
            bad.append(f"catalogue_sha256: not the catalogue of release {release}")
        pin = released_commit(release, root)
        if sha is None:
            notes.append("source_commit: commit not checked, the report has none")
        elif pin is None:
            notes.append("source_commit: commit not checked, no matrix/queue/suite.json here names that release")
        elif sha != pin:
            bad.append(f"source_commit: not built from release {release} (a run from a checkout of main says this too)")
        if log is not None and b["log_sha256"] != hashlib.sha256(log).hexdigest():
            bad.append("log_sha256: not the hash of this log" if b["log_sha256"] else "log_sha256: the report names no log")
        elif log is None and b["log_sha256"]:
            notes.append(f"log_sha256: log not checked, give --log {b['log_file']}")
    return list(dict.fromkeys(bad)), list(dict.fromkeys(notes))
