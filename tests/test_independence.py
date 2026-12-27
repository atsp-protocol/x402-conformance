"""XC-409: nobody can pay for a listing, a row, a badge, a stamp or a pass, and what decides them reads no payment.

DECIDES names every file that decides one of them. OTHERS names each other file that speaks of matrix/, with the reason
why it decides nothing. A new file that speaks of matrix/ has to go on one of the two lists. The paid route's own side is
held by ts/mcp/test/independence.test.ts."""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tokenize
import unittest
from collections.abc import Mapping
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from tests import test_attestation as signed  # noqa: E402
from tests import test_run_queue as queued  # noqa: E402

DECIDES = (
    "tools/attestation.py", "tools/auto_listing.py", "tools/compat_matrix.py", "tools/discover_rows.py",
    "tools/keep_rows.py", "tools/maintainer_run.py", "tools/matrix_freshness.py", "tools/matrix_rows.py",
    "tools/matrix_withdraw.py",
    "tools/merchant_rows.py", "tools/owner_add.py", "tools/pin_suite.py", "tools/row_from_evidence.py",
    "tools/run_queue.py", "tools/stamp.mjs", "tools/url_run.py", "tools/verify-owner-add.mjs",
    "src/x402conf/evidence.py", "src/x402conf/tiers.py", "ts/src/stamp.ts",
    ".github/workflows/acceptance-listing.yml", ".github/workflows/compat-matrix.yml", ".github/workflows/conformance.yml",
    ".github/workflows/impl-matrix.yml", ".github/workflows/maintainer-run.yml", ".github/workflows/matrix-freshness.yml",
    ".github/workflows/matrix-row.yml", ".github/workflows/run-queue.yml",
)
OTHERS = {
    "tools/agent_surface.py": "writes the texts for agents: they name the matrix and how a project asks for a row",
    "tools/interdeps.py": "names every tracked file in the map",
    "tools/launch_page.py": "writes a page that links the matrix",
    "tools/mutation_matrix.py": "another matrix: the faulty build that each check catches",
    "tools/pages_match_release.py": "builds the published site and takes the matrix pages over as they are",
    "tools/release_watch.py": "keeps the private queue of projects with a new release: a run it proposes decides nothing",
    "tools/schema_compat.py": "compares versions of the published schemas",
    ".github/workflows/ci.yml": "runs the tests, the paid route's among them, and writes no row",
    ".github/workflows/matrix-row-keep.yml": "writes the generated tables of an open row's branch anew and leaves the row: "
                                             "it lists, merges and labels nothing",
}
# What a reader of a payment would have to name: the paid tier's settings, its route, tool and modules, a header or a
# member that carries a payment, a settlement, a wallet.
PAYMENT = re.compile(r"X402_PAID|X402_FREE_RUN|full[-_]run\b|x402-conformance[-/](?:free-run|payment)|x402/payment"
                     r"|(?:/|\b)(?:paid|charge|shared-payments)\.(?:js|ts|mjs)\b|PaidTier|handleFullRun"
                     r"|payment-(?:signature|response)|x-payment|settle|wallet", re.I)
# Words of the code that hold such a name and read no payment, each with the reason.
HARMLESS = {
    "batch-settlement": "a scheme's name",
    "client-wallet": "a row's type", "client / wallet": "that type on the form", "clients and wallets": "its tab",
    "settlement_status": "a stamp's own member: always 'not_run'",
    '"payment-signature" , "x-payment"': "the headers the merchant run never sends",
    '"verify" , "settle" , "supported"': "a facilitator's paths, which the merchant run never asks",
    "/verify, /settle or /supported": "the words that refuse them",
    "malformed PAYMENT-SIGNATURE": "why a run in url mode does not grade R24",
    "about settlement, delivery": "what a stamp says it does not prove",
}


def code_of(name: str, text: str) -> str:
    """The code of a file: no comment, and no docstring of a Python file. A string that the code uses stays."""
    if not name.endswith(".py"):
        return "\n".join(line for line in text.splitlines() if not re.match(r"\s*(?:#|//|/?\*)", line))
    out: list[str] = []
    for t in tokenize.generate_tokens(io.StringIO(text).readline):
        if t.type == tokenize.COMMENT or t.type == tokenize.STRING and t.string.lstrip("rbfuRBFU").startswith('"""'):
            continue
        out.append("\n" if t.type in (tokenize.NEWLINE, tokenize.NL) else t.string)
    return " ".join(out)


def reads_of_a_payment(name: str, text: str) -> list[str]:
    code = code_of(name, text)
    for words in HARMLESS:
        code = re.sub(re.escape(words), "", code, flags=re.I)
    return [f"{name}: {m[0]}" for m in PAYMENT.finditer(code)]


def unlisted(files: Mapping[str, str]) -> list[str]:
    """The files that speak of matrix/ and stand on neither list."""
    return sorted(n for n, text in files.items() if n not in DECIDES and n not in OTHERS
                  and re.search(r"\bmatrix/|[\"']matrix[\"']", text))


def tree() -> dict[str, str]:
    places = [*(ROOT / "tools").iterdir(), *(ROOT / ".github" / "workflows").iterdir()]
    return {str(p.relative_to(ROOT)): p.read_text(encoding="utf-8") for p in places
            if p.suffix in (".py", ".mjs", ".js", ".sh", ".yml", ".yaml")}


def words(rel: str) -> str:
    return " ".join((ROOT / rel).read_text(encoding="utf-8").split())


class Decide(unittest.TestCase):
    def test_no_file_that_decides_a_listing_a_row_a_badge_a_stamp_or_a_verdict_reads_a_payment(self) -> None:
        for name in DECIDES:
            text = (ROOT / name).read_text(encoding="utf-8")
            self.assertEqual(reads_of_a_payment(name, text), [], "a file that decides a listing needs a payment: ask the owner")

    def test_a_new_file_that_writes_under_the_matrix_is_on_a_list(self) -> None:
        files = tree()
        self.assertEqual(unlisted(files), [])
        self.assertEqual([n for n in OTHERS if n not in files], [], "a file on the list is gone")
        self.assertEqual(set(DECIDES) & set(OTHERS), set())
        for new, text in (("tools/new_rows.py", 'open("matrix/rows/x.json", "w")'),
                          ("tools/new_rows.py", 'os.path.join(root, "matrix", "rows")'),
                          (".github/workflows/new.yml", "run: git add matrix/rows")):
            self.assertEqual(unlisted({**files, new: text}), [new])

    def test_a_planted_reader_of_a_payment_setting_a_header_or_the_paid_route_is_found(self) -> None:
        name = "tools/matrix_rows.py"
        text = (ROOT / name).read_text(encoding="utf-8")
        for line in ('PRICE = os.environ.get("X402_PAID_AMOUNT")', 'free = os.environ["X402_FREE_RUN_RECORD"]',
                     'h = headers.get("PAYMENT-SIGNATURE")', 'h = headers.get("payment-response")',
                     'u = base + "/full-run?url=" + url', 'if tool == "x402_full_run": listed = True',
                     'if row.get("settled"): listed = True', 'who = row.get("wallet")'):
            self.assertNotEqual(reads_of_a_payment(name, f"{text}\n{line}\n"), [], line)
        self.assertNotEqual(reads_of_a_payment("ts/src/stamp.ts", 'import { pay } from "../mcp/src/charge.js";'), [])
        self.assertNotEqual(reads_of_a_payment("tools/stamp.mjs", 'const { PaidTier } = await import("./paid.js");'), [])
        # a comment reads nothing, and neither does a docstring
        self.assertEqual(reads_of_a_payment(name, f'{text}\n# a wallet\ndef f():\n    """x402_full_run"""\n'), [])

    def test_the_same_run_gives_the_same_listing_row_and_verdict_with_the_traces_of_a_payment_beside_it(self) -> None:
        paid = {"payment": [{"transaction": "0x" + "5" * 40, "network": "eip155:84532", "payer": "0x" + "2" * 40,
                             "amount": "10000", "settled": True}], "x402/payment-response": [{"success": True}]}
        env = {"X402_PAID_FACILITATOR": "https://facilitator.example", "X402_PAID_AMOUNT": "10000",
               "PAYMENT_RESPONSE": "eyJzdWNjZXNzIjp0cnVlfQ=="}

        def listed(traces: bool, status: str) -> dict[str, object]:
            """What a run that passes, or fails one check, leaves behind."""
            root = signed.make_root()
            self.addCleanup(shutil.rmtree, root, True)
            over = {"results": {"P1": {"status": status}}, **(paid if traces else {})}
            f, g = signed.make_attestation(root, **over)
            r = subprocess.run([sys.executable, signed.TOOL, "verify", "--file", f, "--gh-json", g, "--slug", "example-pay",
                                "--now", "2026-10-25T20:00:00Z", "--root", root, "--apply"], capture_output=True, text=True,
                               env={**os.environ, **(env if traces else {})})
            left = ["matrix/rows/example-pay.json", "docs/MATRIX.md", "docs/site/matrix/rows.json",
                    "docs/site/matrix/index.html", "docs/site/badge/example-pay.svg"]
            files = {p: Path(root, p).read_bytes() if Path(root, p).is_file() else None for p in left}
            # the committed copy of the signed file is that file: the verdict beside it is what has to be the same
            kept = Path(root, "matrix/attestations/example-pay.json")
            verdict = {k: v for k, v in json.loads(kept.read_text()).items() if k != "attestation"} if kept.is_file() else None
            return {"rc": r.returncode, "said": r.stdout.replace(root, ""), "verdict": verdict, **files}
        passed = listed(False, "pass")
        self.assertEqual(passed["rc"], 0, passed["said"])
        self.assertIsNotNone(passed["docs/site/badge/example-pay.svg"])
        self.assertEqual(listed(True, "pass"), passed)
        failed = listed(False, "fail")
        self.assertEqual((failed["rc"], failed["verdict"]), (3, None), failed["said"])
        self.assertEqual(listed(True, "fail"), failed, "a payment lists no run that failed")


class Program(queued.RunQueue):
    """What ends after six months is the work done unasked, and nothing else."""
    INSIDE, AFTER = "2027-04-25T20:00:00Z", "2028-01-10T20:00:00Z"

    def ask(self, now: str) -> tuple[int, str]:
        f = os.path.join(self.root, "a.md")
        Path(f).write_text("/x402-conformance attest slug=example-pay repo=example/example-pay ref=v1.5.0 run=123")
        shutil.rmtree(self.queue, True)
        return self.tool("attest", "--queue", self.queue, "--now", now, "--comment", f, "--issue-url", queued.ISSUE,
                         "--author", "example", "--issue-author", "someone")

    def test_a_signed_run_after_the_six_months_is_verified_and_listed_as_before_them(self) -> None:
        rows = []
        for now in (self.INSIDE, self.AFTER):
            root = signed.make_root()
            self.addCleanup(shutil.rmtree, root, True)
            f, g = signed.make_attestation(root)
            r = subprocess.run([sys.executable, signed.TOOL, "verify", "--file", f, "--gh-json", g, "--slug", "example-pay",
                                "--now", now, "--root", root, "--apply"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout)
            rows.append(json.loads(Path(root, "matrix/rows/example-pay.json").read_text()))
        self.assertEqual(rows[0]["tier"], "full-suite-self-hosted")
        self.assertEqual(rows[1], rows[0])
        self.assertEqual(rows[1]["program_end"], "2027-04-25", "the two dates stay in the row")

    def test_the_run_queue_still_reruns_only_inside_the_six_months(self) -> None:
        run = "/x402-conformance run slug=example-pay ref=v1.5.0"
        self.assertEqual(self.comment(run, now=self.INSIDE)[0], 0)
        rc, out = self.comment(run.replace("v1.5.0", "v1.6.0"), now=self.AFTER)
        self.assertEqual(rc, 1, out)
        self.assertIn("ended on 2027-04-25", out)
        self.assertIn("nothing to run", self.tool("next", "--queue", self.queue, "--now", self.AFTER)[1])

    def test_the_queue_takes_a_request_to_verify_a_signed_run_after_the_six_months(self) -> None:
        for now in (self.INSIDE, self.AFTER):
            rc, out = self.ask(now)
            self.assertEqual(rc, 0, out)
            self.assertNotIn("ended", out)
            self.assertEqual((self.entry()["attested_ref"], self.entry()["attested_run"]), ("v1.5.0", "123"))
        # every other rule holds after them too
        self.row({"consent": {"listing": True, "data_license": True, "testnet_only": True, "badge": True, "hook": False}})
        self.assertIn("not in the free program", self.ask(self.AFTER)[1])


class Words(unittest.TestCase):
    FREE = "A listing, a matrix row, a badge, a stamp and a pass cost nothing, now and later, and nobody can pay for one."
    PAGES = ("README.md", "GOVERNANCE.md", "docs/MATRIX.md", "docs/GET-LISTED.md", "docs/RUN-IT-YOURSELF.md", "docs/GUIDE.md",
             "docs/BADGE.md", "docs/RERUNS.md", "docs/templates/x402-conformance-notify.yml", "docs/site/index.html",
             "docs/site/get-listed/index.html")

    def test_governance_has_the_signed_words(self) -> None:
        page = words("GOVERNANCE.md")
        self.assertIn(f"{self.FREE} The hosted service can sell a run. It grades the same checks as the free run you can start "
                      "yourself and gives the same result, it costs the same whether you pass or fail, and anybody can buy it "
                      "for any address they may test. Paying for it changes no listing, no stamp and no result, and what "
                      "decides those reads nothing about payments.", page)
        self.assertIn("The suite you run yourself or in your CI is free. The hosted service can sell one full run for test "
                      "money on test networks, and paying for it changes no result. A pass is never sold.", page)
        self.assertNotIn("There is no paid tier", page)
        self.assertNotIn("Results are never sold", page)

    def test_the_matrix_page_and_the_get_listed_page_say_that_nobody_can_pay_for_a_listing(self) -> None:
        for rel in ("docs/MATRIX.md", "docs/GET-LISTED.md"):
            self.assertIn(self.FREE, words(rel), rel)
            self.assertIn("GOVERNANCE.md#neutrality", words(rel), rel)
        site = re.sub(r"<[^>]+>", "", words("docs/site/get-listed/index.html"))
        self.assertIn(self.FREE, site)

    def test_no_page_calls_the_listing_free_for_a_time(self) -> None:
        def timed(text: str) -> list[str]:
            """The sentences that name the six months and the listing or the project's own signed run, and give it an end."""
            parts = re.split(r"(?<=[.:;])\s+(?=[A-Z*`-])", re.sub(r"\s#\s|<[^>]+>", " ", " ".join(text.split())))
            return [p for p in parts if re.search(r"six months|six-month|after the program", p, re.I)
                    and re.search(r"tier[- ]2|attest|verif|\blisting\b", p, re.I)
                    and not re.search(r"no end date|as inside them|not a listing that looks at a price", p)]
        for rel in self.PAGES:
            self.assertEqual(timed((ROOT / rel).read_text(encoding="utf-8")), [], rel)
        for old in ("For six months from your consent, free: tier-1 runs, and verification of your tier-2 attestations.",
                    "For six months from your consent both are free (tier-1 reruns, tier-2 verification and listing)."):
            self.assertEqual(timed(old), [old])

    def test_the_page_says_that_a_hosted_run_is_free_inside_the_six_months_and_why_that_buys_nothing(self) -> None:
        self.assertIn("A full run on the hosted service is free too for a project inside its six months. That is a price that "
                      "looks at the listing, not a listing that looks at a price: paying for a run changes no listing, no "
                      "stamp and no result.", words("docs/MATRIX.md"))


if __name__ == "__main__":
    unittest.main()
