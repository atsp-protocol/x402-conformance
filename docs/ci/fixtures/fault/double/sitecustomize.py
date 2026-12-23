"""The planted fault of the offline row: Python reads this file at its start when its folder is on PYTHONPATH. The suite's
own reference double then never remembers what it has settled, so one payment settles twice and F3 fails."""
import sys

if any(a.endswith("x402conf") for a in sys.argv + sys.orig_argv):
    from x402conf import mock

    asked = mock.Reference._dup
    mock.Reference._dup = lambda self, p: False if type(self) is mock.Reference else asked(self, p)  # type: ignore[method-assign]
