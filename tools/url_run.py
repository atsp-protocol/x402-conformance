"""XC-212, mode: url. A project's own CI checks its own deployed paid URL with unpaid requests only.

    python3 tools/url_run.py --url https://api.example.com/paid --consent listing,unpaid_live[,unpaid_head][,unpaid_post]
                             [--out DIR]

GITHUB_REPOSITORY (the runner's default variable: in a called workflow, the caller's repository) names who may run it.

1. Refused before any request, with one line: a URL that is not https; a host that is an IP literal, localhost or a
   .localhost, .local, .internal or .test name; a name that does not resolve, or resolves to any private, loopback,
   link-local, shared, multicast, unspecified or reserved address; no GITHUB_REPOSITORY.
2. Ownership first: the first request is one GET of the origin's /.well-known/x402. The run goes on only when that
   document's 'repository' equals, case-insensitively, github.com/<GITHUB_REPOSITORY>; otherwise it records
   'ownership not proven', sends nothing more and is never eligible.
3. Then one GET of the URL. A 2xx to it stops the run: the route served without payment, nothing more is sent. HEAD
   is sent only with the unpaid_head consent (R16a); one POST only with the unpaid_post consent, carrying as its body
   the JSON object in the 'post_body' of this URL's entry in the manifest (at most 4096 bytes; otherwise no POST and
   the POST is recorded not_run). No request carries a payment, signature or authorization header (R24, whose requests
   carry a malformed PAYMENT-SIGNATURE, is therefore never sent in this mode and is recorded not_run); no request goes
   to any host but the URL's own (a facilitator named in the offer is never contacted); no redirect is followed (the
   3xx is recorded with its Location). Every request goes through the suite's pacer: at most 8, at least 5 s apart.
4. P1-P7 and P9 are graded on the 402 from the GET, or from the consented POST for a route that answers 402 only to
   POST; P10 on the manifest. run.json records mode 'url', the URL, the networks the offer names, the recipients of the
   offers (XC-399) and every request (time, method, URL, status). Mainnet network ids are recorded as they are: url mode
   is the only mode that accepts them (tools/auto_listing.py grades that).
"""
from __future__ import annotations

import argparse
import http.client
import ipaddress
import json
import os
import socket
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from x402conf import external, harness  # noqa: E402
from x402conf.discovery import _strip, check_well_known, well_known_url  # noqa: E402
from x402conf.pacing import Pacer, RequestBudgetExceeded, _NoRedirect  # noqa: E402
from x402conf.untrusted import loads  # noqa: E402

MAX_REQUESTS = 8
MIN_INTERVAL = 5.0
POST_BODY_MAX = 4096
LOCAL_SUFFIXES = (".localhost", ".local", ".internal", ".test")
# header names a url-mode request never carries: a payment, a signature or a credential of any kind
FORBIDDEN_HEADERS = ("payment", "signature", "authorization", "cookie")
R24_NOT_RUN = "url mode sends no signature header, and R24's requests carry a malformed PAYMENT-SIGNATURE"

Resolver = Callable[[str], Iterable[str]]


class Forbidden(RuntimeError):
    """A request url mode never sends: it was not sent."""


def system_resolve(host: str) -> list[str]:
    # IPv4 first: a GitHub-hosted runner has no IPv6 route, so an IPv6 first answer would fail even when IPv4 works.
    return sorted({str(a[4][0]) for a in socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)},
                  key=lambda a: ":" in a)


def inward(addr: str) -> bool:
    """True for an address no public check may reach: anything not globally routable."""
    ip = ipaddress.ip_address(addr.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return (not ip.is_global or ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast
            or ip.is_reserved or ip.is_unspecified)


def refusal(url: str, resolve: Resolver = system_resolve) -> str | None:
    """XC-212-AC01: one line saying why the URL is refused, or None. Nothing is sent either way."""
    u = urllib.parse.urlsplit(url)
    if u.scheme != "https":
        return f"refused: {url} is not https"
    host = (u.hostname or "").rstrip(".").lower()
    if not host:
        return f"refused: {url} names no host"
    try:
        ipaddress.ip_address(host)
        return f"refused: {host} is an IP literal; url mode needs a DNS name"
    except ValueError:
        pass
    if host == "localhost" or host.endswith(LOCAL_SUFFIXES):
        return f"refused: {host} is a local name"
    try:
        addrs = list(resolve(host))
    except (OSError, UnicodeError) as e:
        return f"refused: {host} does not resolve ({type(e).__name__})"
    if not addrs:
        return f"refused: {host} does not resolve"
    bad = [a for a in addrs if inward(a)]
    if bad:
        return f"refused: {host} resolves to {', '.join(bad)}, which is not a public address"
    return None


def pinned_opener(resolve: Resolver) -> Callable[..., Any]:
    """An opener that never follows a redirect and connects only to an address it has itself checked (DNS
    rebinding). Each connection resolves the name once, refuses it when any answer is not public, and
    connects to that address by IP; TLS still verifies the certificate for the name (SNI and hostname check)."""

    class Pinned(http.client.HTTPSConnection):
        def connect(self) -> None:
            host = str(self.host).rstrip(".").lower()
            addrs = list(resolve(host))
            bad = [a for a in addrs if inward(a)]
            if not addrs or bad:
                raise Forbidden(f"{host} resolves to {', '.join(bad) or 'nothing'}, which is not a public address")
            last: OSError | None = None
            sock: socket.socket | None = None
            for addr in sorted(addrs, key=lambda a: ":" in a):   # IPv4 before IPv6
                try:
                    sock = socket.create_connection((addr, self.port or 443), self.timeout)
                    break
                except OSError as e:
                    last = e
            if sock is None:
                raise last or OSError("no address connected")
            self.sock = self._context.wrap_socket(sock, server_hostname=host)  # type: ignore[attr-defined]

    class Handler(urllib.request.HTTPSHandler):
        def https_open(self, req: Any) -> Any:
            return self.do_open(Pinned, req, context=ssl.create_default_context())

    # no proxy: a proxy from the environment would carry the request to an address this check never saw
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect, Handler).open


def guarded(opener: Callable[..., Any], url: str) -> Callable[..., Any]:
    """An opener that refuses, before sending, any request to another host or carrying a forbidden header."""
    want = (urllib.parse.urlsplit(url).hostname or "").rstrip(".").lower()

    def send(req: Any, *a: Any, **kw: Any) -> Any:
        host = (urllib.parse.urlsplit(req.full_url).hostname or "").rstrip(".").lower()
        if host != want:
            raise Forbidden(f"{req.full_url} is not on {want}")
        bad = [k for k, _ in req.header_items() if any(f in k.lower() for f in FORBIDDEN_HEADERS)]
        if bad:
            raise Forbidden(f"a url-mode request never carries {', '.join(bad)}")
        return opener(req, *a, **kw)

    return send


def ownership(doc: Any, repository: str) -> bool:
    want = f"github.com/{repository}".lower()
    return isinstance(doc, dict) and isinstance(doc.get("repository"), str) and doc["repository"].lower() == want


def post_body(doc: Any, url: str) -> tuple[bytes | None, str]:
    """The POST body this URL's manifest entry declares, or None and why not."""
    resources = doc.get("resources") if isinstance(doc, dict) else None
    entries = [r for r in (resources if isinstance(resources, list) else []) if isinstance(r, dict)
               and _strip(str(r.get("url") or r.get("resource") or "")) == _strip(url)]
    if not entries or "post_body" not in entries[0]:
        return None, "the manifest declares no post_body for this URL"
    body = entries[0]["post_body"]
    if not isinstance(body, dict):
        return None, "the declared post_body is not a JSON object"
    try:
        raw = json.dumps(body, separators=(",", ":")).encode()
    except (ValueError, RecursionError):  # nested past what the encoder walks: no body this run can send
        return None, "the declared post_body cannot be written as JSON"
    if len(raw) > POST_BODY_MAX:
        return None, f"the declared post_body is {len(raw)} bytes, over {POST_BODY_MAX}"
    return raw, ""


def _send(url: str, method: str, opener: Callable[..., Any], body: bytes | None = None,
          headers: dict[str, str] | None = None) -> dict[str, Any]:
    req = urllib.request.Request(url, method=method, data=body,
                                 headers={"accept": "application/json", "user-agent": harness.user_agent(),
                                          **(headers or {})})
    try:
        with opener(req, timeout=15) as r:
            status, hdrs = int(r.status), dict(r.headers.items())
            data = r.read(harness.MAX_BYTES) if method != "HEAD" else b""
    except urllib.error.HTTPError as e:
        status, hdrs = int(e.code), dict(e.headers.items()) if e.headers else {}
        data = e.read(harness.MAX_BYTES) if method != "HEAD" else b""
    return {"status": status, "headers": {k.lower(): v for k, v in hdrs.items()}, "body": data}


def _payment_required(resp: dict[str, Any]) -> dict[str, Any]:
    """The 402's PaymentRequired object (the header first, then the body), or {} when the answer carries none that is
    an object. Whatever the route sent, this gives an object."""
    pr = external._decoded(resp["headers"].get("payment-required"))
    if pr is None:
        try:
            pr = loads(resp["body"] or b"null")
        except ValueError:
            pr = None
    return pr if isinstance(pr, dict) else {}


def _entries(pr: dict[str, Any]) -> list[dict[str, Any]]:
    """accepts[] as a list of objects: accepts may be anything, and so may each entry."""
    acc = pr.get("accepts")
    return [a for a in acc if isinstance(a, dict)] if isinstance(acc, list) else []


def _networks(resp: dict[str, Any]) -> list[str]:
    return sorted({str(a["network"]) for a in _entries(_payment_required(resp)) if a.get("network")})


def _offer(resp: dict[str, Any]) -> dict[str, Any]:
    """What the route offers, in the shape maintainer_run.offer_from gives the listing (extensions, schemes, Permit2);
    url mode reaches the route only after its manifest proved ownership, so well_known is true."""
    pr = _payment_required(resp)
    ext = pr.get("extensions")
    names = sorted(ext) if isinstance(ext, dict) else sorted(str(e) for e in ext if isinstance(e, str)) \
        if isinstance(ext, list) else []
    acc = _entries(pr)
    return {"extensions": names, "schemes": sorted({str(a.get("scheme")) for a in acc if a.get("scheme")}),
            "permit2": any(str((a.get("extra") or {}).get("assetTransferMethod")) == "permit2"
                           for a in acc if isinstance(a.get("extra"), dict)),
            "well_known": True, "transport": "http"}


def _offers(resp: dict[str, Any]) -> list[Any]:
    pr = external._decoded(resp["headers"].get("payment-required"))
    acc = pr.get("accepts") if isinstance(pr, dict) else None
    return acc if isinstance(acc, list) else []


def _recipients(resp: dict[str, Any]) -> list[dict[str, str]]:
    """Who the live offers pay, on which network (XC-399): read from the 402 that is graded, with no request of its own."""
    out: list[dict[str, str]] = []
    for a in _entries(_payment_required(resp)):
        r = {"network": a.get("network"), "payTo": a.get("payTo")}
        if all(isinstance(v, str) and v for v in r.values()) and r not in out:
            out.append(r)  # type: ignore[arg-type]
    return out


def run(url: str, *, consent: set[str], repository: str, opener: Callable[..., Any] | None = None,
        resolve: Resolver = system_resolve, pacer: Pacer | None = None) -> dict[str, Any]:
    pacer = pacer or Pacer(MIN_INTERVAL, MAX_REQUESTS)
    if pacer.max_requests is None or pacer.max_requests > MAX_REQUESTS or pacer.min_interval < MIN_INTERVAL:
        # a caller's own limits may only lower the cap and raise the interval
        raise ValueError(f"url mode runs at most {MAX_REQUESTS} requests, at least {MIN_INTERVAL:g} s apart")
    doc: dict[str, Any] = {"mode": "url", "url": url, "networks": [], "consent": sorted(consent), "results": {},
                           "checks": [], "offer": {}, "recipients": [],
                           "requests": pacer.requests, "eligible": False,
                           "ownership": {"proven": False, "result": "not checked"},
                           "post": {"status": "not_run", "reason": "no unpaid_post consent"}}
    why = refusal(url, resolve) or (None if repository.strip() else "refused: GITHUB_REPOSITORY is not set")
    if why:
        doc["refused"] = why
        return _close(doc, pacer)
    send = guarded(pacer.wrap(opener or pinned_opener(resolve)), url)
    try:
        # 2. ownership: one GET of the origin's manifest
        wk = _send(well_known_url(url), "GET", send)
        try:
            manifest = loads(wk["body"]) if wk["status"] == 200 else None
        except ValueError:
            manifest = None
        if not ownership(manifest, repository):
            doc["ownership"] = {"proven": False, "result": "ownership not proven",
                                "expected": f"github.com/{repository}"}
            return _close(doc, pacer)
        doc["ownership"] = {"proven": True, "result": "ownership proven", "expected": f"github.com/{repository}"}
        # 3. the route: one unpaid GET
        get = _send(url, "GET", send)
        if 200 <= get["status"] < 300:
            doc["stopped"] = f"the unpaid GET was answered {get['status']}: the route served without payment"
            doc["results"]["P1"] = {"pass": False, "detail": {"from": "GET", "http": get["status"],
                                                               "error": doc["stopped"]}}
            doc["checks"].append(harness.result(harness.P1, False, doc["results"]["P1"]["detail"]))
            return _close(doc, pacer)
        graded_from, resp = "GET", get
        if "unpaid_head" in consent:
            r16 = external.unpaid_head(url, get["status"], opener=send,
                                       get_pr=external._decoded(get["headers"].get("payment-required")))
            doc["results"]["R16a"] = {"pass": bool(r16["pass"]), "detail": r16.get("detail")}
            doc["checks"].append(r16)
        else:
            doc["results"]["R16a"] = {"status": "not_run", "reason": "no unpaid_head consent"}
        if "unpaid_post" in consent:
            body, reason = post_body(manifest, url)
            if body is None:
                doc["post"] = {"status": "not_run", "reason": reason}
            else:
                post = _send(url, "POST", send, body, {"content-type": "application/json"})
                doc["post"] = {"status": post["status"]}
                if 200 <= post["status"] < 300:
                    doc["stopped"] = f"the unpaid POST was answered {post['status']}: the route served without payment"
                    doc["results"]["P1"] = {"pass": False, "detail": {"from": "POST", "http": post["status"],
                                                                       "error": doc["stopped"]}}
                    doc["checks"].append(harness.result(harness.P1, False, doc["results"]["P1"]["detail"]))
                    return _close(doc, pacer)
                if get["status"] != 402 and post["status"] == 402:
                    graded_from, resp = "POST", post
        # 4. grading: P1-P7 and P9 on the 402, P10 on the manifest; the raw checks are kept for the listing
        doc["networks"] = _networks(resp)
        doc["offer"] = _offer(resp)
        doc["recipients"] = _recipients(resp)
        on_402 = harness.check_402(resp)
        on_manifest = check_well_known({"url": well_known_url(url), "status": wk["status"], "doc": manifest}, url,
                                       _offers(resp))
        doc["checks"].extend([*on_402, *on_manifest])
        for c in on_402:
            doc["results"][c["check"].split()[0]] = {"pass": bool(c["pass"]),
                                                     "detail": {"from": graded_from, **(c.get("detail") or {})},
                                                     **({"status": c["status"]} if "status" in c else {})}
        for c in on_manifest:
            doc["results"][c["check"].split()[0]] = {"pass": bool(c["pass"]), "detail": c.get("detail")}
    except (RequestBudgetExceeded, Forbidden) as e:
        doc["stopped"] = str(e)
    except (urllib.error.URLError, OSError) as e:
        doc["stopped"] = f"no answer: {type(getattr(e, 'reason', e)).__name__}"
        if not doc["ownership"]["proven"] and doc["ownership"].get("result") == "not checked":
            doc["ownership"]["result"] = doc["stopped"]
    doc["results"]["R24"] = {"status": "not_run", "reason": R24_NOT_RUN}
    graded = [r for r in doc["results"].values() if r.get("status") != "not_run"]
    doc["eligible"] = bool(doc["ownership"]["proven"] and "stopped" not in doc and graded
                           and all(r["pass"] for r in graded))
    return _close(doc, pacer)


def _close(doc: dict[str, Any], pacer: Pacer) -> dict[str, Any]:
    doc["pacing"] = {k: v for k, v in pacer.summary().items() if k != "requests"}
    doc["requests"] = [{k: q.get(k) for k in ("at", "method", "url", "status", "location", "error") if k in q}
                       for q in pacer.requests]
    if "refused" not in doc and "R24" not in doc["results"]:
        doc["results"]["R24"] = {"status": "not_run", "reason": R24_NOT_RUN}
    return doc


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--url", required=True)
    ap.add_argument("--consent", default="")
    ap.add_argument("--out", default="x402-url-run")
    a = ap.parse_args(argv)
    consent = {c.strip() for c in a.consent.split(",") if c.strip()}
    doc = run(a.url, consent=consent, repository=os.environ.get("GITHUB_REPOSITORY", ""))
    if "refused" in doc:
        print(doc["refused"], file=sys.stderr)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "run.json").write_text(json.dumps(doc, indent=1, sort_keys=True, default=str) + "\n", encoding="utf-8")
    print(f"url run: {len(doc['requests'])} request(s); eligible: {doc['eligible']}")
    return 0 if doc["eligible"] else 1


if __name__ == "__main__":
    sys.exit(main())
