"""XC-414: a facilitator row may name thirteen test networks more than any other row (tools/maintainer_run.py). Every run here
goes to the recording double of tests/test_maintainer_facilitator.py on loopback; no request leaves this machine."""
from __future__ import annotations

import json
import re
import shutil
import sys
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
for folder in ("tools", "src", "tests"):
    sys.path.insert(0, str(ROOT / folder))
import auto_listing as AL  # noqa: E402
import maintainer_run as M  # noqa: E402
import matrix_rows as MR  # noqa: E402
import merchant_rows as MER  # noqa: E402
import owner_add as OA  # noqa: E402
import test_auto_listing as listing  # noqa: E402
import test_maintainer_facilitator as facilitator  # noqa: E402
from test_maintainer_facilitator import FAC, FORBIDDEN_HEADERS, REF_SUPPORTED, Run, checks, row  # noqa: E402
from x402conf import spec as S  # noqa: E402
from x402conf import tiers as T  # noqa: E402
from x402conf import unpaid_facilitator as U  # noqa: E402

STELLAR = "stellar:testnet"
MORE = {"stellar:testnet", "casper:casper-test", "xrpl:1", "hedera:testnet", "near:testnet", "aptos:2",
        "algorand:SGO1GKSzyE7IEPItTxCByw9x8FmnrCDe", "eip155:46630", "eip155:11142220", "eip155:181228", "eip155:72344",
        "eip155:42431", "mvx:T"}
# The mainnet of each family on the two lists.
MAINNETS = {"stellar:pubnet", "casper:casper", "xrpl:0", "hedera:mainnet", "near:mainnet", "aptos:1",
            "algorand:wGHE2Pwdvd7S12BL5FaOP20EGYesN73k", "eip155:4663", "eip155:42220", "eip155:190415", "eip155:4217", "mvx:1",
            "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp", "sui:mainnet", "eip155:1", "eip155:8453", "eip155:137", "eip155:42161",
            "eip155:10", "eip155:43114", "eip155:1329", "eip155:143", "eip155:196", "eip155:480", "eip155:59144", "eip155:324",
            "eip155:56", "eip155:5042"}
A_TEST_NETWORK = re.compile(r"testnet|devnet|test network|sepolia|amoy|fuji", re.I)


def on(network: str, **over: Any) -> dict[str, Any]:
    """A facilitator's row whose one network, and its testnet id, is this one."""
    m = {"kind": "facilitator", "facilitator": FAC, "testnet_id": network}
    return row(**{"networks": [network], "maintainer": m, **over})


def supported(network: str) -> dict[str, Any]:
    return {**REF_SUPPORTED, "kinds": [{"x402Version": 2, "scheme": "exact", "network": network}]}


class Testnets(unittest.TestCase):
    def went(self, r: dict[str, Any], kind: str = "package", **dbl: Any) -> tuple[int, str, Run]:
        run = Run(r, **dbl)
        self.addCleanup(run.close)
        # the double is a sound facilitator of the row's own network, so that it judges the body and not the network
        with mock.patch.object(facilitator, "TID", (r.get("maintainer") or {}).get("testnet_id") or facilitator.TID):
            rc, _out, err = run.main(kind)
        return rc, err, run

    def refused(self, r: dict[str, Any], kind: str = "package") -> None:
        rc, err, run = self.went(r, kind)
        self.assertEqual(rc, 2, err)
        self.assertIn(M.NOT_TESTNET, err)
        self.assertEqual((run.double.log, run.urls), ([], []), "a refused run sent a request")

    def test_the_list_is_testnets_and_the_thirteen_ids_and_each_line_has_its_source(self) -> None:
        self.assertEqual(len(MORE), 13)
        self.assertFalse(MORE & M.TESTNETS)
        self.assertEqual(M.FACILITATOR_TESTNETS, M.TESTNETS | MORE)
        source = (ROOT / "tools" / "maintainer_run.py").read_text(encoding="utf-8")
        block = source[source.index("FACILITATOR_TESTNETS = TESTNETS | frozenset({"):].split("})")[0]
        lines = re.findall(r'^    "([^"]+)",  # (.+), (https://\S+)$', block, re.M)
        self.assertEqual({i for i, _, _ in lines}, MORE)
        self.assertEqual(len(lines), len(block.strip().splitlines()) - 1, "one id a line, with its name and its source")
        for i, _, url in lines:
            if i.startswith("eip155:"):
                self.assertTrue(url.endswith(f"/{i.replace(':', '-')}.json"), f"{i}: the source names another chain")

    def test_no_mainnet_id_is_on_either_list(self) -> None:
        for name, listed in (("TESTNETS", M.TESTNETS), ("FACILITATOR_TESTNETS", M.FACILITATOR_TESTNETS)):
            self.assertEqual(listed & MAINNETS, set(), name)
            self.assertEqual({i for i in listed if "mainnet" in i}, set(), name)
        source = (ROOT / "tools" / "maintainer_run.py").read_text(encoding="utf-8")
        for i in M.FACILITATOR_TESTNETS:
            # a line holds the id itself, or the constant of spec.py that S3 reads as well (XC-261)
            names = [rf"S\.{k}" for k, v in vars(S).items() if k.isupper() and v == i]
            note = re.search(rf'^    (?:{"|".join([re.escape(json.dumps(i)), *names])}),\s+# (.+)$', source, re.M)
            self.assertRegex(note[1] if note else "", A_TEST_NETWORK, i)

    def test_a_facilitator_row_on_stellar_testnet_is_run_and_every_body_names_that_network_alone(self) -> None:
        self.assertEqual(MR.problems(on(STELLAR), str(ROOT)), MR.problems(row(), str(ROOT)), "a row holds this id as any other")
        rc, err, run = self.went(on(STELLAR), supported=supported(STELLAR))
        self.assertEqual(rc, 0, err)
        self.assertTrue(run.bundle.is_dir(), "a run that passes has its bundle")
        log = run.double.log
        self.assertEqual([(x["method"], x["path"]) for x in log],
                         [("GET", "/supported")] + [("POST", "/verify")] * 3 + [("POST", "/settle")] * 3)
        for x in log:
            self.assertFalse(set(FORBIDDEN_HEADERS) & set(x["headers"]))
        sent = json.dumps([x["body"] for x in log])
        self.assertEqual(set(re.findall(r'"network": "([^"]*)"', sent)), {STELLAR})
        self.assertFalse(re.search(r'"(signature|authorization|transaction)"', sent))
        # S3 and S4 speak of Solana kinds: this facilitator has none, so its row counts four checks and not six
        self.assertEqual(T.nothing_to_grade(json.loads((run.bundle / "run.json").read_text(encoding="utf-8"))), {"S3", "S4"})
        # each of the other twelve is run the same way
        for network in sorted(MORE - {STELLAR}):
            with self.subTest(network):
                rc, err, run = self.went(on(network), supported=supported(network))
                self.assertEqual((rc, run.bundle.is_dir(), len(run.double.log)), (0, True, 7), err)
                sent = json.dumps([x["body"] for x in run.double.log])
                self.assertEqual(set(re.findall(r'"network": "([^"]*)"', sent)), {network})

    def test_a_package_a_live_and_a_client_row_on_stellar_testnet_are_refused_before_any_request(self) -> None:
        demo = {"registry": "npm", "name": "demo"}
        kinds: dict[str, dict[str, Any]] = {
            "package": {"kind": "package", "package": {**demo, "start": ["node", "x.js"], "port": 4402}},
            "live": {"kind": "live", "endpoint": FAC + "/paid", "testnet_id": STELLAR},
            "client": {"kind": "client", "client": {**demo, "run": ["node", "x.js"], "network": STELLAR}}}
        for kind, m in kinds.items():
            for nets in ([STELLAR], ["eip155:84532", STELLAR]):
                with self.subTest(kind, nets=nets):
                    self.refused(row(networks=nets, maintainer=m), kind)
        self.refused(row(networks=[STELLAR], maintainer=None))   # and a row that arranges no kind

    def test_a_facilitator_row_on_a_mainnet_or_an_unknown_network_is_refused_before_any_request(self) -> None:
        for network in ("stellar:pubnet", "casper:casper", "xrpl:0", "eip155:4663", "mvx:1", "mvx:D", "stellar:futurenet",
                        "eip155:999999"):
            with self.subTest(network):
                self.refused(on(network))
                self.refused(on(STELLAR, networks=[STELLAR, network]))
                self.refused(on(network, networks=[STELLAR]))
        with self.assertRaises(ValueError):
            U.run(FAC, "stellar:pubnet", M.FACILITATOR_TESTNETS, transport=lambda *a: self.fail("a request was sent"))

    def test_the_automatic_listing_the_owner_add_and_the_merchant_rows_keep_the_short_list(self) -> None:
        self.assertIs(OA.testnets(), M.TESTNETS)
        self.assertEqual(MER.outside_testnet([{"scheme": "exact", "network": n} for n in ("eip155:84532", STELLAR)]), [STELLAR])
        root, commit = listing.make_root()
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        pin = json.loads((Path(root) / AL.PIN).read_text(encoding="utf-8"))

        def why(row_nets: list[str], run_nets: list[str]) -> list[str]:
            doc = listing.verified(commit, listing.run_doc(commit, networks=run_nets))
            return AL.eligibility({**listing.row_doc(), "networks": row_nets}, doc, pin, commit, root)
        self.assertEqual(why(["eip155:84532"], ["eip155:84532"]), [])
        for nets in ((["eip155:84532", STELLAR], ["eip155:84532"]), (["eip155:84532"], [STELLAR])):
            self.assertTrue(any(STELLAR in b for b in why(*nets)), nets)

    def test_a_facilitator_that_answers_the_placeholder_addresses_with_a_5xx_fails_and_with_a_structured_refusal_passes(self) -> None:  # noqa: E501
        # The asset and recipient are no address of Stellar's: a facilitator that parses them unguarded breaks: a finding.
        body = U.requirement(STELLAR)
        self.assertEqual((int(body["asset"], 16), int(body["payTo"], 16)), (0, 1), "the placeholders of every network")
        for faults in (("verify_500_authorization_less",), ("settle_500_authorization_less",)):
            _rc, _err, run = self.went(on(STELLAR), supported=supported(STELLAR), faults=faults)
            self.assertFalse(run.bundle.exists(), "a failing run publishes nothing")
            got = checks(run.private_doc())["F15"]
            self.assertFalse(got["pass"], faults)
        _rc, _err, run = self.went(on(STELLAR), supported=supported(STELLAR))
        got = checks(run.private_doc())["F15"]
        self.assertTrue(got["pass"], got)
        self.assertEqual({v["verdict"] for v in got["detail"].values()}, {"pass"})

    def test_the_matrix_page_names_the_longer_list_and_says_what_the_bodies_hold(self) -> None:
        page = " ".join((ROOT / "docs" / "MATRIX.md").read_text(encoding="utf-8").split())
        at = page.index("`FACILITATOR_TESTNETS`")
        part = page[at:page.index("A mainnet is on neither list.", at)]
        self.assertEqual(set(re.findall(r"`([a-z0-9-]+:[A-Za-z0-9-]+)`", part)), MORE)
        self.assertIn("A row of the facilitator kind, and no other,", page)
        for said in ("holds the row's test network and an all-zero asset and recipient",
                     "on most networks no address at all, and nothing that could be paid",
                     "F15 grades only that the refusal is structured, never its reason"):
            self.assertIn(said, page)


if __name__ == "__main__":
    unittest.main()
