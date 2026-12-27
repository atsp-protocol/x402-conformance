"""Polite pacing for live targets.

Every request the CLI sends to a live target goes through one Pacer: at least `min_interval` seconds between the
answer to one request and the next (5 s by default), at most `max_requests` requests in the run when a cap is set, and
one log line per request on stderr. Loopback targets (127.0.0.0/8, ::1, localhost) are counted and logged but not
spaced, so local servers and CI runs are not slowed down. A request that would go over the cap is not sent:
RequestBudgetExceeded is raised before anything leaves the machine, and the caller reports the target as skipped.
No request follows a redirect (XC-142): a 3xx is the answer the check grades, its Location is kept in the pacing entry,
and nothing is sent to it. Each entry also records what came back (XC-134): the HTTP status, or the error when there
was no answer."""

from __future__ import annotations

import http.client
import ipaddress
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any, TextIO

DEFAULT_MIN_INTERVAL = 5.0


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """XC-142: a 3xx is the answer. urllib's default handler sends the follow-up inside the same call, uncounted, unspaced
    and unlogged, possibly to another origin; this one sends nothing, so urllib raises HTTPError with the 3xx."""

    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
        return None


class _UntilTheBlankLine:
    """The connection's file while the head of an answer is read. A line without its end is a connection that closed inside the
    head: http.client takes such a head for a finished one, so half a status line was graded as the answer it began to be."""

    def __init__(self, fp: Any) -> None:
        self._fp, self._begun = fp, False

    def readline(self, *a: Any) -> bytes:
        line: bytes = self._fp.readline(*a)
        if (line or self._begun) and not line.endswith(b"\n") and len(line) < (a[0] if a else 65537):
            raise ConnectionAbortedError("the connection was closed inside the head of the answer")
        self._begun = True
        return line

    def __getattr__(self, name: str) -> Any:
        return getattr(self._fp, name)


class _WholeHead(http.client.HTTPResponse):
    def begin(self) -> None:
        if self.headers is not None:   # begun before, as in the base class
            return
        fp = self.fp
        self.fp = _UntilTheBlankLine(fp)
        try:
            super().begin()
        finally:
            if self.fp is not None:       # the base class lets go of it when no body follows
                self.fp = fp


class _HTTP(http.client.HTTPConnection):
    response_class = _WholeHead


class _HTTPS(http.client.HTTPSConnection):
    response_class = _WholeHead


class _HTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req: Any) -> Any:
        return self.do_open(_HTTP, req)


class _HTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req: Any) -> Any:
        return self.do_open(_HTTPS, req, context=self._context)  # type: ignore[attr-defined]


_NO_REDIRECT = urllib.request.build_opener(_NoRedirect, _HTTPHandler, _HTTPSHandler)


def whole(headers: Any, body: bytes, most: int, status: int, method: str = "GET") -> bytes:
    """The body, or IncompleteRead when the connection closed before as much came as content-length says: read with a limit,
    http.client gives what came and says nothing. An answer to HEAD, a 204 and a 304 have no body, whatever length they name
    (RFC 9110, 8.6)."""
    if method == "HEAD" or status in (204, 304):
        return body
    said = str((headers.get("content-length") if headers else None) or "").strip()
    if said.isascii() and said.isdigit() and len(body) < min(int(said), most):
        raise http.client.IncompleteRead(body, int(said) - len(body))
    return body

_LEFT = threading.local()   # .at: when the last paced request of this thread left, after its wait


def answer_ms(asked: float) -> int:
    """How long an answer took, in ms, up to now (XC-426). `asked` is time.monotonic() from before the opener was called. When
    a Pacer made that call wait, the time runs from the moment the request left: the pause is this suite's, not the seller's."""
    return int((time.monotonic() - max(asked, getattr(_LEFT, "at", asked))) * 1000)


class SchemeRefused(ValueError):
    """The URL's scheme is not http or https; nothing was opened."""


def require_http(url: Any) -> None:
    """Only http and https URLs are ever fetched. urllib also opens file:, ftp: and data: URLs, so a caller's string is
    checked before any opener sees it: the default one and one the caller passes."""
    scheme = urllib.parse.urlsplit(str(getattr(url, "full_url", url))).scheme.lower()
    if scheme not in ("http", "https"):
        raise SchemeRefused(f"only http and https URLs are fetched; this one's scheme is {scheme or 'missing'!r}, "
                            "so nothing was sent")


def urlopen_no_redirect(req: Any, *a: Any, **kw: Any) -> Any:
    """urllib.request.urlopen's signature, never following a redirect (XC-142) and never opening a URL that is not http
    or https. Every path of the suite that sends a request without an opener of its own uses this one."""
    require_http(req)
    return _NO_REDIRECT.open(req, *a, **kw)


def no_answer(e: BaseException) -> str:
    """What the pacing record says for a request that got no HTTP answer: the error's type and urllib's reason, cut
    to 200 characters. It names the failure, never a body."""
    reason = getattr(e, "reason", None)
    text = f"{type(e).__name__}: {reason if reason is not None else e}"
    return text[:200]


class RequestBudgetExceeded(RuntimeError):
    """The next request would exceed --max-requests; it was not sent."""


def is_loopback(url: str) -> bool:
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class Pacer:
    def __init__(self, min_interval: float = DEFAULT_MIN_INTERVAL, max_requests: int | None = None, *,
                 log: TextIO | None = None, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep, wall: Callable[[], float] = time.time) -> None:
        if min_interval < 0:
            raise ValueError("--min-interval must be 0 or more seconds")
        if max_requests is not None and max_requests < 1:
            raise ValueError("--max-requests must be at least 1")
        self.min_interval = float(min_interval)
        self.max_requests = max_requests
        self.log = log
        self._clock, self._sleep, self._wall = clock, sleep, wall
        self._last: float | None = None
        self.requests: list[dict[str, Any]] = []

    def before(self, method: str, url: str, note: str = "") -> None:
        """Wait out the interval and record one request, or raise RequestBudgetExceeded without recording it."""
        n = len(self.requests) + 1
        if self.max_requests is not None and n > self.max_requests:
            raise RequestBudgetExceeded(f"--max-requests {self.max_requests} reached; {method} {url} was not sent")
        waited = 0.0
        if not is_loopback(url) and self._last is not None:
            gap = self._last + self.min_interval - self._clock()
            if gap > 0:
                self._sleep(gap)
                waited = gap
        self._last = self._clock()
        at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self._wall()))
        entry: dict[str, Any] = {"n": n, "at": at, "method": method, "url": url, "waited_s": round(waited, 3)}
        if note:
            entry["note"] = note
        self.requests.append(entry)
        cap = f" of at most {self.max_requests}" if self.max_requests is not None else ""
        print(f"x402conf: request {n}{cap} at {at}: {method} {url}" + (f" ({note})" if note else "")
              + (f", after waiting {waited:.1f} s" if waited else ""), file=self.log or sys.stderr)

    def wrap(self, opener: Callable[..., Any] | None = None, note: str = "") -> Callable[..., Any]:
        """An opener with urllib.request.urlopen's signature that paces every request it sends.

        With no opener it sends through urlopen_no_redirect, so no request follows a redirect (XC-142). An opener the
        caller supplies is used as it is: it must not follow redirects either, or a 3xx's follow-up leaves uncounted,
        unspaced and unlogged (build it with a urllib.request.HTTPRedirectHandler whose redirect_request returns None)."""
        base = opener or urlopen_no_redirect

        def paced(req: Any, *a: Any, **kw: Any) -> Any:
            url = req.full_url if hasattr(req, "full_url") else str(req)
            method = req.get_method() if hasattr(req, "get_method") else "GET"
            self.before(method, url, note)
            entry = self.requests[-1]
            # XC-134: the record of what was sent also shows what came back: the HTTP status, or the error when there
            # was no answer
            _LEFT.at = time.monotonic()
            try:
                resp = base(req, *a, **kw)
            except urllib.error.HTTPError as e:
                entry["status"] = e.code
                if 300 <= e.code < 400:   # XC-142: the 3xx is the answer; where it pointed is kept, nothing is sent there
                    entry["location"] = e.headers.get("Location") if e.headers else None
                raise
            except Exception as e:
                entry["error"] = no_answer(e)
                raise
            finally:   # the next one counts from the answer: a slow connection here and a fast one there arrive no closer
                self._last = self._clock()
            status = getattr(resp, "status", None)
            if status is None and hasattr(resp, "getcode"):
                status = resp.getcode()
            if isinstance(status, int):
                entry["status"] = status
            else:
                entry["error"] = "the answer carried no HTTP status"
            return resp

        return paced

    def summary(self) -> dict[str, Any]:
        return {"min_interval_s": self.min_interval, "max_requests": self.max_requests,
                "sent": len(self.requests), "requests": list(self.requests)}
