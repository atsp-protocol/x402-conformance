"""XC-479: which faults of the suite's own a release is known to have. ts/src/known-faults.ts is its twin, word for word.

The list is docs/known-faults.json. A package carries it as it was at its release (fixtures/known-faults.json), and nothing is
fetched: `--known-faults URL-or-FILE` reads a newer one, once. What can't be read is said, the package's own list is used, and
no verdict and no exit code moves by any of it."""
from __future__ import annotations

import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from importlib import resources
from pathlib import Path
from typing import Any, Final

from . import pacing as PG

FILE: Final = "https://raw.githubusercontent.com/atsp-protocol/x402-conformance/main/docs/known-faults.json"
FROM: Final = ("the package", "the address given", "the file given")
SCHEMA: Final = "x402-conformance.known-faults/1"
PROGRAM: Final = "x402conf"
MAX_BYTES: Final = 1 << 20
WAIT_S: Final = 10.0
_ADDRESS = re.compile(r"[a-z][a-z0-9+.-]*://", re.I)
_RELEASE = re.compile(r"[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_ID = re.compile(r"K[0-9]{1,4}")
_LINE = re.compile(r"[ -~]{1,600}")   # one line of plain text: it is printed beside the suite's own words
_TOOL = re.compile(r"x402-conformance(-svm)?(?: ([0-9.]+))?")


class NotRead(ValueError):
    """Why a list can't be used, in the suite's own words: nothing of the file or of an answer is repeated."""


@dataclass(frozen=True)
class Faults:
    version: int
    date: str
    none_known: tuple[str, ...]
    entries: tuple[Mapping[str, Any], ...]
    read_from: str = "the package"
    not_read: str | None = None


def _texts(value: object, form: re.Pattern[str]) -> bool:
    return isinstance(value, list) and all(isinstance(x, str) and form.fullmatch(x) for x in value)


def _sound(entry: object) -> bool:
    if not isinstance(entry, dict):
        return False
    return (isinstance(entry.get("id"), str) and _ID.fullmatch(entry["id"]) is not None
            and _texts(entry.get("releases"), _RELEASE) and _texts(entry.get("where"), _LINE)
            and ("beside" not in entry or _texts(entry["beside"], _LINE) and _texts([entry.get("sentence")], _LINE))
            and ("mended_in" not in entry or _texts([entry["mended_in"]], _RELEASE))
            and ("only_in" not in entry or _texts([entry["only_in"]], _LINE)))


def accept(doc: object) -> Faults:
    """The list, when a program can use it. A member that this release doesn't know is left aside: a newer file may have one."""
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
        raise NotRead(f"it is no {SCHEMA} file")
    version, date, entries, none = doc.get("version"), doc.get("date"), doc.get("entries"), doc.get("none_known", [])
    if isinstance(version, float) and version.is_integer():
        version = int(version)   # JSON has one kind of number, and 1.0 is 1 for the twin
    if (isinstance(version, bool) or not isinstance(version, int) or not 0 < version < 10**9
            or not isinstance(date, str) or not _DATE.fullmatch(date)):
        raise NotRead("its version or its date is missing or malformed")
    if not isinstance(entries, list) or not _texts(none, _RELEASE):
        raise NotRead("its entries are missing or malformed")
    for n, entry in enumerate(entries, 1):
        if not _sound(entry):
            raise NotRead(f"its entry number {n} is malformed")
    return Faults(version, date, tuple(none), tuple(entries))


def _fetched(address: str) -> bytes:
    """One GET, no redirect followed, with a limit on the size and on the whole time."""
    try:
        parts = urllib.parse.urlsplit(address)
        allowed = bool(parts.hostname) and (parts.scheme.lower() == "https"
                                            or parts.scheme.lower() == "http" and PG.is_loopback(address))
    except ValueError:
        allowed = False
    if not allowed:
        raise NotRead("an address is https, or http on this machine alone; nothing was sent")
    from .harness import user_agent  # noqa: PLC0415  harness.py is large, and a run without the option needs none of this
    until = time.monotonic() + WAIT_S
    body = b""
    try:
        with PG.urlopen_no_redirect(urllib.request.Request(address, headers={
                "accept": "application/json", "user-agent": user_agent()}), timeout=WAIT_S) as r:
            if r.status != 200:
                raise NotRead(f"the address answered {r.status}")
            while len(body) <= MAX_BYTES and (more := r.read1(1 << 16)):
                body += more
                if time.monotonic() > until:
                    raise TimeoutError
            told = str(r.headers.get("content-length") or "")
            if len(body) <= MAX_BYTES and told.isdigit() and int(told) > len(body):
                raise NotRead("the address gave no whole answer")
    except NotRead:
        raise
    except urllib.error.HTTPError as e:
        raise NotRead(f"the address answered {e.code}") from None
    except Exception:  # noqa: BLE001  whatever breaks here, the run goes on with the package's own list
        raise NotRead("the address gave no whole answer") from None
    return body


def _no_number(word: str) -> object:
    raise ValueError(word)


def read(source: str) -> Faults:
    """The list at an address or in a file; NotRead says why there is none."""
    address = _ADDRESS.match(source) is not None
    if address:
        raw = _fetched(source)
    else:
        try:
            with open(source, "rb") as f:
                raw = f.read(MAX_BYTES + 1)
        except (OSError, ValueError):
            raise NotRead("the file can't be read") from None
    if len(raw) > MAX_BYTES:
        raise NotRead("it is too large: more than 1 MiB")
    try:
        doc = json.loads(raw.decode("utf-8", "replace"), parse_constant=_no_number)
    except (ValueError, RecursionError):
        raise NotRead("it holds no JSON") from None
    return replace(accept(doc), read_from="the address given" if address else "the file given")


def packaged() -> Faults:
    return accept(json.loads((resources.files("x402conf") / "fixtures" / "known-faults.json").read_text(encoding="utf-8")))


_current: Faults | None = None


def use(source: str | None) -> None:
    """The list for this run: what --known-faults names, or without it the package's own."""
    global _current
    _current = None
    if source is not None:
        try:
            _current = read(source)
        except NotRead as e:
            _current = replace(packaged(), not_read=str(e))


def current() -> Faults:
    global _current
    if _current is None:
        _current = packaged()
    return _current


def of_release(release: str) -> list[str] | None:
    """The ids of the entries that speak of a release; [] when none is known, and None when the list says nothing of it."""
    faults = current()
    ids = [str(e["id"]) for e in faults.entries if release in e["releases"]]
    return ids if ids or release in faults.none_known else None


def beside(check: str, status: str, release: str, program: str = PROGRAM) -> list[dict[str, str]]:
    """What the entries of a release say of one line: the check's id, and whether it is a pass, a failure or unsupported."""
    cid = check.split(" ")[0].rstrip(":")
    return [{k: str(e[k]) for k in ("id", "sentence", "mended_in") if k in e} for e in current().entries
            if release in e["releases"] and cid in e["where"] and status in e.get("beside", ())
            and e.get("only_in", program) == program]


def status_of(result: Mapping[str, Any]) -> str:
    return str(result.get("status") or ("pass" if result.get("pass") else "fail"))


def with_faults(results: Sequence[Mapping[str, Any]], release: str, program: str = PROGRAM) -> list[dict[str, Any]]:
    """The results, and beside each one that an entry speaks of what it says, as `known_fault`."""
    return [{**r, **({"known_fault": said} if (said := beside(str(r["check"]), status_of(r), release, program)) else {})}
            for r in results]


def of_row(result: Mapping[str, Any], made: tuple[str, str] | None) -> list[dict[str, str]]:
    """For a result that is read from a file: what this list says of it, for the release that made it, and what the run itself
    had put beside it, perhaps from a newer list."""
    said = beside(str(result["check"]), status_of(result), *made) if made else []
    kept = result.get("known_fault")
    for k in kept if isinstance(kept, list) else []:
        if (isinstance(k, dict) and _texts([k.get("id")], _ID) and _texts([k.get("sentence")], _LINE)
                and ("mended_in" not in k or _texts([k["mended_in"]], _RELEASE)) and k["id"] not in [s["id"] for s in said]):
            said.append({m: k[m] for m in ("id", "sentence", "mended_in") if m in k})
    return said


def made_by(doc: Mapping[str, Any]) -> tuple[str, str] | None:
    """(release, program) of whatever wrote a results file, by what it says of itself; None when it doesn't say."""
    found = _TOOL.fullmatch(str(doc.get("tool", "")))
    release = (found[2] or str(doc.get("version", ""))) if found else ""
    return (release, "x402conf-svm" if found[1] else PROGRAM) if found and _RELEASE.fullmatch(release) else None


def member(releases: Iterable[str]) -> dict[str, Any]:
    """`known_faults` of a report: which list was used, and which of its entries speak of the release that made the result."""
    faults = current()
    return {"file": FILE, "version": faults.version, "date": faults.date, "read_from": faults.read_from,
            "releases": {r: of_release(r) for r in releases}, **({"not_read": faults.not_read} if faults.not_read else {})}


def named_in(folder: str) -> dict[str, Any] | None:
    """The newest list that the results files of a run name as the one they used: for a summary that is written by another
    process than the run. Nothing but the closed forms is taken from a file."""
    found: list[dict[str, Any]] = []
    for path in sorted(Path(folder).glob("*.json")) if Path(folder).is_dir() else []:
        try:
            said: Any = json.loads(path.read_text(encoding="utf-8")).get("known_faults")
            releases = {r: ids for r, ids in said["releases"].items()
                        if _RELEASE.fullmatch(r) and (ids is None or _texts(ids, _ID))}
            if (type(said["version"]) is int and 0 < said["version"] < 10**9 and _DATE.fullmatch(said["date"])
                    and said["read_from"] in FROM):
                found.append({"file": FILE, "version": said["version"], "date": said["date"], "read_from": said["read_from"],
                              "releases": releases})
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
            continue
    return max(found, key=lambda x: (x["version"], x["read_from"] != FROM[0])) if found else None


def lines(results: Iterable[Mapping[str, Any]]) -> list[str]:
    """Each sentence in a line of its own, with the check it stands beside."""
    return [f"KNOWN FAULT beside {str(r['check']).split(' ')[0].rstrip(':')} ({status_of(r)}): {k['sentence']} ({k['id']}"
            + (f", mended in {k['mended_in']})" if "mended_in" in k else ")")
            for r in results for k in r.get("known_fault", [])]


def closing(said: Mapping[str, Any]) -> list[str]:
    """For a person: the list's address, its version and date, and how many of its entries speak of the release."""
    out = []
    if "not_read" in said:
        out.append(f"Known faults: what --known-faults names was not used: {said['not_read']}. "
                   "The package's own list stands in.")
    told = [f"{release}: {'the list says nothing of it' if ids is None else len(ids) or 'none'}"
            for release, ids in said["releases"].items()]
    out.append(f"Known faults of {'; of '.join(told) or 'this result: it names no release'}. The list is version "
               f"{said['version']} of {said['date']}, from {said['read_from']}; "
               f"the newest is at {said['file']} (--known-faults reads it).")
    return out


def tell(results: Iterable[Mapping[str, Any]], said: Mapping[str, Any]) -> None:
    """Both on stderr, for a command that has no closing lines of its own."""
    for line in (*lines(results), *closing(said)):
        print(line, file=sys.stderr)
