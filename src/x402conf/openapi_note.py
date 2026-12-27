"""`resource --openapi`: one GET of each origin's /openapi.json, and a NOTE of where a seller's own lists of paid routes differ:
that file, /.well-known/x402 when the run read it, and the live answer. No text of x402 gives an OpenAPI file payment terms, so
this is no check: it passes and fails nothing. An operation counts as paid when it declares a 402 answer; a price in the file is
not read. The agent card is not asked: nothing says that a paid route has to stand there."""
from __future__ import annotations

import http.client
import itertools
import re
import urllib.parse
from collections.abc import Iterable
from typing import Any, Final

from .discovery import _resource_urls, _strip, fetch_well_known, same_origin, well_known_url

Json = dict[str, Any]
NAME: Final = re.compile(r"\{[^{}]*\}")
METHODS: Final = ("get", "post", "put", "patch", "delete", "head", "options", "trace")
SHOWN: Final = 10    # paths named in each list; the count beside it is the whole
FAR: Final = 2000    # paths looked through, of the file and of the manifest
SHAPES: Final = 64   # ways in which paths of one length hold {names}: a file with more is not looked through to its end


def openapi_url(url: str) -> str:
    u = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit((u.scheme, u.netloc, "/openapi.json", "", ""))


def paid_paths(doc: Json, origin: str) -> tuple[dict[str, set[str]], bool]:
    """Each path of the file on this origin, with the methods that declare a 402, and whether the file has more than was read. A
    path under a server's own base path stands with that base."""
    bases = {""}
    servers = doc.get("servers")
    for s in (servers if isinstance(servers, list) else [])[:20]:
        at = s.get("url") if isinstance(s, dict) else None
        if isinstance(at, str) and "{" not in at:
            try:
                full = urllib.parse.urljoin(origin + "/", at)
                if same_origin(origin, full):
                    bases.add(urllib.parse.urlsplit(full).path.rstrip("/"))
            except ValueError:
                continue
    if len(bases) > 1:
        bases.discard("")
    paths = doc.get("paths")
    items = paths if isinstance(paths, dict) else {}
    out: dict[str, set[str]] = {}
    for p, item in itertools.islice(items.items(), FAR):
        if not p.startswith("/") or not isinstance(item, dict):
            continue
        paid = {m.upper() for m in METHODS if isinstance(item.get(m), dict) and isinstance(item[m].get("responses"), dict)
                and "402" in {str(k) for k in item[m]["responses"]}}
        for b in bases:
            out.setdefault(urllib.parse.unquote(b + p).rstrip("/") or "/", set()).update(paid)
    return out, len(items) > FAR


class Templates:
    """The file's paths, found by an address in a few steps however many there are: {names} stand for one part each."""

    def __init__(self, paths: Iterable[str]) -> None:
        self.whole = set(paths)
        self.shapes: dict[int, dict[tuple[int, ...], dict[tuple[str, ...], list[str]]]] = {}
        self.more = False
        for p in self.whole:
            parts = p.split("/")
            free = tuple(i for i, x in enumerate(parts) if NAME.fullmatch(x))
            if not free:
                continue
            of_length = self.shapes.setdefault(len(parts), {})
            if free not in of_length and len(of_length) >= SHAPES:
                self.more = True
                continue
            of_length.setdefault(free, {}).setdefault(tuple(x for i, x in enumerate(parts) if i not in free), []).append(p)

    def matching(self, path: str) -> list[str]:
        """The path itself when the file has it, as OpenAPI has a written-out path go first; else each with names that fits."""
        if path in self.whole:
            return [path]
        parts = path.split("/")
        out: list[str] = []
        for free, kept in self.shapes.get(len(parts), {}).items():
            if all(parts[i] for i in free):
                out += kept.get(tuple(x for i, x in enumerate(parts) if i not in free), [])
        return out


def compare(doc: Json, target: str, method: str, http_status: int | None, manifest: Json | None) -> Json:
    u = urllib.parse.urlsplit(target)
    paths, more = paid_paths(doc, f"{u.scheme}://{u.netloc}")
    file = Templates(paths)
    more = more or file.more
    here = urllib.parse.unquote(u.path).rstrip("/") or "/"
    fitting = file.matching(here)
    declares = any(method in paths[p] for p in fitting)
    said = ("the file declares a 402 for the paid address" if declares
            else "the paid address is in the file, and no 402 is declared for it" if fitting
            else "the paid address was not found in what was read of the file" if more
            else "the paid address is not in the file")
    out: Json = {"paid_operations": sum(len(m) for m in paths.values()), "paid_address": said}
    differs = []
    if http_status == 402 and not declares:
        differs.append(said)
    elif http_status not in (402, None) and declares:
        differs.append(f"{said}, and it answered {http_status}")
    if manifest is not None:
        urls = [x for x in map(_strip, itertools.islice(_resource_urls(manifest), FAR)) if x and same_origin(target, x)]
        listed = {urllib.parse.unquote(urllib.parse.urlsplit(x).path).rstrip("/") or "/" for x in urls}
        more = more or len(_resource_urls(manifest)) > FAR
        fits = {x: [p for p in file.matching(x) if paths[p]] for x in listed}
        met = {p for found in fits.values() for p in found}
        only_file = sorted(p for p, methods in paths.items() if methods and p not in met)
        only_manifest = sorted(x for x, found in fits.items() if not found)
        for key, names in (("only_in_openapi", only_file), ("only_in_the_manifest", only_manifest)):
            if names:
                out[key] = {"count": len(names), "paths": [n[:200] for n in names[:SHOWN]]}
        if only_file:
            differs.append(f"{len(only_file)} paid in the file and not in /.well-known/x402")
        if only_manifest:
            differs.append(f"{len(only_manifest)} in /.well-known/x402 and not paid in the file")
    compared = "the file, /.well-known/x402 and the live answer" if manifest is not None else "the file and the live answer"
    out["note"] = (f"{compared} differ: " + "; ".join(differs) + ". A buyer's program that reads one of them alone misses a "
                   "route, or doesn't expect the 402" if differs
                   else f"{compared} name the same paid routes" if manifest is not None
                   else f"{compared} say the same of this one address; no other route was compared")
    if more:
        out["read_in_part"] = f"at most {FAR} paths of each list were looked through: what lies beyond is not compared"
        out["note"] += "; the lists were read in part"
    return out


def ask(targets: list[tuple[str, int | None]], method: str, manifests: dict[str, Json], opener: Any,
        timeout: float) -> list[Json]:
    """One entry for each paid address, one request for each origin. `targets`: the address, and what it answered."""
    from .pacing import RequestBudgetExceeded

    got: dict[str, Json] = {}
    out = []
    for target, http_status in targets:
        at = openapi_url(target)
        if at not in got:
            try:
                got[at] = fetch_well_known(target, timeout, opener, at)
            except RequestBudgetExceeded:
                got[at] = {"why": "not requested: the request cap was reached"}
            except (OSError, ValueError, http.client.HTTPException) as e:
                got[at] = {"why": f"no answer came: {type(e).__name__}"}
        a = got[at]
        why = a.get("why") or (None if isinstance(a["doc"], dict) else "an HTML page came" if a.get("html")
                               else "what came is no JSON object" if a["status"] == 200
                               else f"the address answered {a['status']}")
        entry: Json = {"openapi": at, "target": target, "read": why is None}
        if "status" in a:
            entry["status"] = a["status"]
        if why:
            entry["reason"] = why + "; no such file is owed"
        else:
            m = manifests.get(well_known_url(target), {}).get("doc")
            entry |= compare(a["doc"], target, method, http_status, m if isinstance(m, dict) else None)
        out.append(entry)
    return out
