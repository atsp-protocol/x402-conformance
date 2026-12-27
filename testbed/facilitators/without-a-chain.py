# Sound, and called faulty by F7, F8 and F9 of 2.0.0: a payment service handed to the library's own checks, with no chain that
# can be moved.
import json
import sys

from x402conf import harness, mock


class Service:
    def __init__(self):
        self.inner = mock.Reference()

    def verify(self, payment, offer):
        return self.inner.verify(payment, offer)

    def settle(self, payment, offer):
        return self.inner.settle(payment, offer)


results = harness.check_safety(Service(), mock.vectors())
print(json.dumps({"results": results}))
sys.exit(1 if any(r["pass"] is False and r.get("status") != "not_applicable" for r in results) else 0)
