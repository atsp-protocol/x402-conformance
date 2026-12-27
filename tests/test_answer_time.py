"""XC-426: the time of an answer is the seller's own. The pause this suite makes before a request is not in it.

The clock is a planted one: a pause and a slow seller move it forward and nobody waits. No request leaves this process."""

from __future__ import annotations

import base64
import contextlib
import email.message
import io
import json
import threading
import unittest
import urllib.error
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest import mock

from x402conf import advertised as A
from x402conf import external as E
from x402conf import harness as H
from x402conf import pacing as P

ROOT = Path(__file__).resolve().parent.parent
USDC = "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
PAY_TO = "0x000000000000000000000000000000000000dEaD"
ENTRY = {"scheme": "exact", "network": "eip155:84532", "amount": "10000", "asset": USDC, "payTo": PAY_TO,
         "maxTimeoutSeconds": 300, "extra": {"name": "USDC", "version": "2"}}
PAUSE = 11.0   # seconds: longer than P12's limit of ten
URLS = [f"https://seller.example/{n}" for n in (1, 2, 3)]


class Clock:
    def __init__(self) -> None:
        self.t = 5_000.0

    def __call__(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += s


class Got(io.BytesIO):
    def __init__(self, body: bytes) -> None:
        super().__init__(body)
        self.status, self.headers = 200, email.message.Message()


class Answer(unittest.TestCase):
    @contextlib.contextmanager
    def seller(self, *seconds: float, paced: bool = True) -> Iterator[Any]:
        """An opener whose nth answer takes the nth time, behind a pacer that waits eleven seconds between two requests."""
        clock, takes = Clock(), iter(seconds)

        def base(req: Any, timeout: float = 0) -> Any:
            clock.sleep(next(takes))
            if req.full_url.endswith("/supported"):
                return Got(json.dumps({"kinds": [], "extensions": [], "signers": {}}).encode())
            offer = {"x402Version": 2, "resource": {"url": req.full_url}, "accepts": [ENTRY]}
            headers = email.message.Message()
            headers["PAYMENT-REQUIRED"] = base64.b64encode(json.dumps(offer).encode()).decode()
            raise urllib.error.HTTPError(req.full_url, 402, "Payment Required", headers, io.BytesIO(b""))

        # both clocks of the time module, so that a measurement by either one is seen
        # and a note of its own of when the last request left: this clock's hour is the future of a machine just started
        with (mock.patch("time.monotonic", clock), mock.patch("time.time", clock),
              mock.patch.object(P, "_LEFT", threading.local())):
            self.pacer = P.Pacer(PAUSE, log=io.StringIO(), clock=clock, sleep=clock.sleep)
            yield self.pacer.wrap(base) if paced else base

    def p12(self, run: dict[str, Any]) -> tuple[bool, int]:
        c = next(c for c in run["checks"] if c["check"] == H.P12)
        self.assertEqual(c["detail"]["ms"], run["ms"])
        return c["pass"], run["ms"]

    def test_a_quick_server_passes_p12_on_every_address_whatever_the_pause(self) -> None:
        with self.seller(0.25, 0.5, 0.75) as opener:
            got = [self.p12(H.run_resource(u, opener=opener)) for u in URLS]
        self.assertEqual(got, [(True, 250), (True, 500), (True, 750)])

    def test_the_borrowed_clock_leaves_no_hour_behind(self) -> None:
        with mock.patch.object(P, "_LEFT", threading.local()):
            with self.seller(0.25) as opener:
                H.run_resource(URLS[0], opener=opener)
            with mock.patch("time.monotonic", lambda: 300.0):   # a machine that was started five minutes ago
                self.assertEqual(P.answer_ms(299.5), 500)

    def test_a_slow_server_is_warned_on_the_first_and_on_a_later_address(self) -> None:
        with self.seller(10.5, 0.25, 12) as opener:
            got = [self.p12(H.run_resource(u, opener=opener)) for u in URLS]
        self.assertEqual(got, [(False, 10500), (True, 250), (False, 12000)])

    def test_the_resource_the_live_and_the_advertised_run_count_no_pause(self) -> None:
        with self.seller(*[0.5] * 5, *[0.5] * len(E.MALFORMED_HEADERS)) as opener:
            resource = [H.run_resource(u, opener=opener)["ms"] for u in URLS[:2]]
            live = H.run_live("https://facilitator.example", opener=opener)["ms"]
            rows = [{"url": u, "source": "a page", "asset": USDC, "payTo": PAY_TO, "amount": "10000",
                     "network": ENTRY["network"]} for u in URLS[:2]]
            run = A.run(["https://seller.example"], rows, opener=opener, requests=self.pacer.requests)
            advertised = [r["ms"] for r in run["checks"][0]["detail"]["rows"]]
            r24 = [c["ms"] for c in E.malformed_header(URLS[0], 402, opener=opener)["detail"]["cases"]]
        self.assertEqual((resource, live, advertised), ([500, 500], 500, [500, 500]))
        self.assertEqual(set(r24), {500})
        self.assertEqual([r["waited_s"] for r in self.pacer.requests][:2], [0.0, 11.0])   # counted from the answer before it

    def test_the_pacers_record_still_says_how_long_it_waited(self) -> None:
        with self.seller(0.25, 0.25) as opener:
            for u in URLS[:2]:
                H.run_resource(u, opener=opener)
        self.assertEqual([r["waited_s"] for r in self.pacer.requests], [0.0, 11.0])

    def test_an_opener_without_a_pacer_is_measured_as_before(self) -> None:
        with self.seller(0.25) as opener:   # a paced request earlier in this thread leaves nothing behind
            H.run_resource(URLS[0], opener=opener)
        with self.seller(3, 10.5, paced=False) as opener:
            got = [self.p12(H.run_resource(u, opener=opener)) for u in URLS[:2]]
        self.assertEqual(got, [(True, 3000), (False, 10500)])


class Page(unittest.TestCase):
    def test_the_changelog_names_the_release_that_counted_the_pause(self) -> None:
        note = ROOT / "changes" / "xc-426.md"   # until the release that takes it into CHANGELOG.md
        text = " ".join((note if note.is_file() else ROOT / "CHANGELOG.md").read_text(encoding="utf-8").split())
        self.assertRegex(text, r"XC-426: [^#]*\b2\.0\.0 counted [^#]*\bpause\b")


if __name__ == "__main__":
    unittest.main()
