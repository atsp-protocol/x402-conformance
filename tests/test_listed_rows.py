"""XC-451 (amended, Sheet I.19b): a deprecated check keeps its place in a listed row's counts. The rows are the repository's."""

from __future__ import annotations

import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import matrix_rows  # noqa: E402
from x402conf import spec as S  # noqa: E402

COUNTS = ("exercised", "not_applicable", "needs_self_hosted")


def published() -> dict[str, dict[str, object]]:
    rows, bad = matrix_rows.load_rows(ROOT)
    assert not bad, bad
    return {str(r["slug"]): r for r in matrix_rows.view(rows, ROOT)}


class Deprecation(unittest.TestCase):
    def test_no_listed_rows_total_moves_because_a_check_was_deprecated(self) -> None:
        # each listed project's row, from its own run: its three numbers add up to the same total whether or not a check of
        # the catalogue is deprecated. A deprecated check is never a pass or a failure there, and it is not taken away.
        self.assertTrue([i for i in S.CATALOG if S.retired_for(i)], "the catalogue has a deprecated check to speak of")
        now = published()
        with mock.patch.object(S, "retired_for", lambda _i: None):
            was = published()
        self.assertEqual(sorted(now), sorted(was), "a deprecation hides or shows no row")
        self.assertGreaterEqual(len(now), 8)
        total = lambda r: sum(int(r[k] or 0) for k in COUNTS)  # noqa: E731
        moved = {s: (total(was[s]), total(now[s])) for s in now if total(now[s]) != total(was[s])}
        self.assertEqual(moved, {}, "a row's counts lost or gained a check by a deprecation: (without it, with it)")


if __name__ == "__main__":
    unittest.main()
