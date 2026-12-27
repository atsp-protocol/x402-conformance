"""The payment service of this folder: tests/facilitator_double.py, sound as it stands, or with its one rule missing
(`fault`), or with another word on a payment (`judge`, which gets the sound one's own judgement)."""

import os
import sys
from http.server import ThreadingHTTPServer

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
sys.path[:0] = [os.path.join(ROOT, "src"), os.path.join(ROOT, "tests")]


def serve(fault="", judge=None):
    os.environ["FAULT"] = fault
    import facilitator_double as double

    if judge:
        sound = double.refusal
        double.refusal = lambda payment, offer: judge(sound, payment, offer)
    ThreadingHTTPServer.request_queue_size = 128  # as lib/shop.py, which hands on what comes to it
    ThreadingHTTPServer(("127.0.0.1", int(os.environ["PORT"])), double.Handler).serve_forever()
