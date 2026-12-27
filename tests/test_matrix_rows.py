"""tools/matrix_rows.py (XC-96, XC-98): an 'Add or update my row' issue becomes matrix/rows/<slug>.json and a row in
docs/MATRIX.md only with all four consents and only when it passes the schema and the public-safe rules; anything
else writes nothing. A linked full-suite run must be a run in the row's own repository; its attestation is verified
by tools/attestation.py. Rows show their tier, passed/applicable, the denominator, the suite tag and the date."""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import maintainer_run as run  # noqa: E402
import matrix_rows as M  # noqa: E402
from matrix_rows import (  # noqa: E402
    alignment,
    badge_svg,
    badge_text,
    form_labels,
    from_issue,
    labels_missing,
    labels_needed,
    own_text,
    problems,
)

TOOL = os.path.join(ROOT, "tools", "matrix_rows.py")
ISSUE = "https://github.com/atsp-protocol/x402-conformance/issues/7"
FORM = "https://github.com/atsp-protocol/x402-conformance/issues/new?template=matrix-row.yml"
COMMIT_A = "c0ffee" + "0" * 34
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def body(**over: str) -> str:
    f = {
        "Project name": "Example Pay", "Type": "SDK", "Repository URL": "https://github.com/example/example-pay",
        "Docs or site URL": "_No response_", "Languages": "TypeScript, Go", "Chain families": "EVM, SVM",
        "Networks (CAIP-2 ids)": "eip155:84532, solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1",
        "Environments you offer": "testnet, devnet", "Testnet endpoint URL (if any)": "_No response_",
        "Version or commit": "1.4.0", "Full-suite run with an attestation (optional)": "_No response_",
        "Public contact handle": "@example",
        "Consent": "- [X] I'm authorised to list this project, and I agree to list this project in the public matrix.\n"
                   "- [X] I agree that its public results are published under CC BY 4.0 (DATA-LICENSE)\n"
                   "- [X] I agree to testnet-only probes of the endpoints above, never mainnet.\n"
                   "- [X] Display the badge in our README with attribution to Optitransfer/x402-conformance",
        "Free run program": "- [ ] Install the notify hook so each new release joins the x402-conformance run queue",
    }
    f.update(over)
    return "\n\n".join(f"### {k}\n\n{v}" for k, v in f.items()) + "\n"


class MatrixRows(unittest.TestCase):
    def setUp(self) -> None:
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        shutil.copytree(os.path.join(ROOT, "matrix", "schema"), os.path.join(self.root, "matrix", "schema"))
        shutil.copytree(os.path.join(ROOT, "evidence", "impl-matrix"), os.path.join(self.root, "evidence", "impl-matrix"))
        # These fixture tests model a tree with only the suite's reference baseline; a consented project's evidence
        # needs its matrix/rows/<slug>.json, and the fixture has no rows of its own until it creates one.
        ev = os.path.join(self.root, "evidence", "impl-matrix")
        for name in os.listdir(ev):
            readme = os.path.join(ev, name, "README.md")
            if os.path.isfile(readme) and "Listed with the project's consent:" in open(readme, encoding="utf-8").read():
                shutil.rmtree(os.path.join(ev, name))
        os.makedirs(os.path.join(self.root, "docs", "site"))
        for f in ("MATRIX.md", "compat-matrix.json"):
            shutil.copy2(os.path.join(ROOT, "docs", f), os.path.join(self.root, "docs", f))
        cp = os.path.join(self.root, "docs", "compat-matrix.json")
        compat = json.load(open(cp, encoding="utf-8"))
        compat["rows"] = [r for r in compat["rows"] if r.get("row") in os.listdir(ev)]
        json.dump(compat, open(cp, "w", encoding="utf-8"), indent=1)
        shutil.copytree(os.path.join(ROOT, "docs", "site", "badge"), os.path.join(self.root, "docs", "site", "badge"))
        shutil.copytree(os.path.join(ROOT, "docs", "site", "matrix"), os.path.join(self.root, "docs", "site", "matrix"))

    def submit(self, text: str, issue: str = ISSUE) -> tuple[int, str]:
        p = os.path.join(self.root, "issue.md")
        with open(p, "w") as f:
            f.write(text)
        r = subprocess.run([sys.executable, TOOL, "--from-issue", p, "--issue-url", issue, "--root", self.root],
                           capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr

    def pages(self) -> dict:
        return json.load(open(os.path.join(self.root, "docs", "site", "matrix", "rows.json")))

    def rows(self) -> list[str]:
        d = os.path.join(self.root, "matrix", "rows")
        return sorted(os.listdir(d)) if os.path.isdir(d) else []

    def test_valid_issue_writes_row_and_table(self) -> None:
        rc, out = self.submit(body())
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.rows(), ["example-pay.json"])
        row = json.load(open(os.path.join(self.root, "matrix", "rows", "example-pay.json")))
        self.assertEqual(row["type"], "sdk")
        self.assertEqual(row["consent"], {"listing": True, "data_license": True, "testnet_only": True, "badge": True,
                                          "hook": False, "unpaid_head": False,
                                          "maintainer_run": False})
        self.assertIsNone(row["tier"])
        self.assertNotIn("run", row)
        self.assertEqual(row["source_issue"], ISSUE)
        md = open(os.path.join(self.root, "docs", "MATRIX.md")).read()
        self.assertIn("| total | 1 accepted, 0 with results |", md)
        self.assertNotIn("project-example-pay", md)  # MATRIX.md lists accepted rows with evidence only
        pages = self.pages()
        v = next(x for x in pages["rows"] if x["slug"] == "example-pay")
        self.assertEqual((v["environment"], v["tier"], v["checks_applicable"], v["tested_with"]),
                         ("testnet", None, None, "not run yet"))
        html = open(os.path.join(self.root, "docs", "site", "matrix", "index.html")).read()
        self.assertIn('<tr id="example-pay"', html)
        self.assertNotRegex(own_text(md).lower(), r"overall score|\branking\b|certified")
        r = subprocess.run([sys.executable, TOOL, "--check", "--root", self.root], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_project_names_with_score_or_rank_are_not_wording(self) -> None:
        for name in ("agent-score", "Rank Labs"):
            shutil.rmtree(os.path.join(self.root, "matrix", "rows"), True)
            rc, out = self.submit(body(**{"Project name": name}))
            self.assertEqual(rc, 0, out)
            r = subprocess.run([sys.executable, TOOL, "--check", "--root", self.root], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout)
        md = os.path.join(self.root, "docs", "MATRIX.md")
        with open(md, "a") as f:
            f.write("\nThe overall score is shown here.\n")
        r = subprocess.run([sys.executable, TOOL, "--check", "--root", self.root], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn("wording", r.stdout)

    def test_each_missing_consent_writes_nothing(self) -> None:
        lines = body().split("### Consent\n\n")[1].strip().splitlines()
        for i in range(4):
            c = "\n".join(x.replace("[X]", "[ ]") if j == i else x for j, x in enumerate(lines))
            rc, out = self.submit(body(Consent=c))
            self.assertEqual(rc, 1, out)
            self.assertIn("consent not given", out)
            self.assertEqual(self.rows(), [])

    def test_public_safe_rules(self) -> None:
        for over in ({"Public contact handle": "someone@example.com"},
                     {"Version or commit": "1.0 " + "ab" * 32},
                     {"Repository URL": "http://github.com/example/x"},
                     {"Environments you offer": "mainnet-only, testnet"},
                     {"Networks (CAIP-2 ids)": "base mainnet"},
                     {"Type": "exchange"},
                     {"Project name": "<script>x</script>"}):
            rc, out = self.submit(body(**over))
            self.assertEqual(rc, 1, f"{over}: {out}")
            self.assertEqual(self.rows(), [], over)

    def test_free_run_program_needs_hook_and_testnet_endpoint(self) -> None:
        hook = "- [X] Install the notify hook so each new release joins the x402-conformance run queue"
        rc, out = self.submit(body(**{"Free run program": hook}))
        self.assertEqual(rc, 1, out)
        self.assertIn("public testnet endpoint", out)
        rc, out = self.submit(body(**{"Free run program": hook, "Environments you offer": "devnet",
                                      "Testnet endpoint URL (if any)": "https://sandbox.example.com/paid"}))
        self.assertEqual(rc, 1, out)
        rc, out = self.submit(body(**{"Free run program": hook,
                                      "Testnet endpoint URL (if any)": "http://sandbox.example.com/paid"}))
        self.assertEqual(rc, 1, out)
        rc, out = self.submit(body(**{"Free run program": hook,
                                      "Testnet endpoint URL (if any)": "https://sandbox.example.com/paid"}))
        self.assertEqual(rc, 0, out)
        row = json.load(open(os.path.join(self.root, "matrix", "rows", "example-pay.json")))
        self.assertTrue(row["consent"]["hook"])
        self.assertEqual(row["testnet_endpoint"], "https://sandbox.example.com/paid")
        self.assertNotIn("run", row)  # the queue never runs the project's code: no start command
        from matrix_rows import add_months
        self.assertEqual(row["program_end"], add_months(row["program_start"], 6))
        self.assertFalse(row["consent"]["unpaid_head"])  # R16a's HEAD is opt-in on its own (XC-110)

    def test_the_unpaid_head_is_a_separate_optional_permission(self) -> None:
        boxes = ("- [X] Install the notify hook so each new release joins the x402-conformance run queue\n"
                 "- [X] Optional: also allow one unpaid HEAD request per tier-1 run (R16a, is HEAD paywalled like GET)")
        rc, out = self.submit(body(**{"Free run program": boxes,
                                      "Testnet endpoint URL (if any)": "https://sandbox.example.com/paid"}))
        self.assertEqual(rc, 0, out)
        row = json.load(open(os.path.join(self.root, "matrix", "rows", "example-pay.json")))
        self.assertEqual((row["consent"]["hook"], row["consent"]["unpaid_head"]), (True, True))
        form = open(os.path.join(ROOT, ".github", "ISSUE_TEMPLATE", "matrix-row.yml"), encoding="utf-8").read()
        self.assertIn("also allow one unpaid HEAD request per tier-1 run", form)

    def test_an_update_from_the_form_keeps_the_arranged_maintainer_run_while_consent_and_endpoint_stand(self) -> None:
        tick = "- [X] Optitransfer may run the suite against the endpoint or package named here, by arrangement"
        end = "https://pay.example.org/x402/testnet/audit"
        form = {"Maintainer run": tick, "Testnet endpoint URL (if any)": end}
        path = os.path.join(self.root, "matrix", "rows", "example-pay.json")
        arranged = {"kind": "live", "endpoint": end, "testnet_id": "eip155:84532"}

        def arrange() -> None:  # a maintainer writes what the run runs: the form has no field for it
            row = json.load(open(path))
            row["maintainer"] = arranged
            with open(path, "w") as f:
                json.dump(row, f, indent=1)

        self.assertEqual(self.submit(body(**form))[0], 0)
        self.assertNotIn("maintainer", json.load(open(path)))
        arrange()
        # the same form again (an edit, a relabel, a re-run of the workflow), and an edit of another field: kept
        for over in ({}, {"Version or commit": "1.5.0"}):
            rc, out = self.submit(body(**{**form, **over}))
            self.assertEqual(rc, 0, out)
            self.assertEqual(json.load(open(path)).get("maintainer"), arranged, over)
            self.assertNotIn("maintainer run arrangement", out)
        # the project names another endpoint: the old arrangement must not survive, and the output says so
        rc, out = self.submit(body(**{**form, "Testnet endpoint URL (if any)": "https://new.example.org/x402/audit"}))
        self.assertEqual(rc, 0, out)
        self.assertNotIn("maintainer", json.load(open(path)))
        self.assertIn("the maintainer run arrangement was removed: the form now names another testnet endpoint", out)
        # the consent is withdrawn: the arrangement goes with it
        self.assertEqual(self.submit(body(**form))[0], 0)
        arrange()
        rc, out = self.submit(body(**{"Testnet endpoint URL (if any)": end}))
        self.assertEqual(rc, 0, out)
        row = json.load(open(path))
        self.assertIs(row["consent"]["maintainer_run"], False)
        self.assertNotIn("maintainer", row)
        self.assertIn("the maintainer run arrangement was removed: the form no longer carries the maintainer-run consent",
                      out)

    def test_an_update_keeps_a_package_arrangement_which_names_no_endpoint(self) -> None:
        tick = "- [X] Optitransfer may run the suite against the endpoint or package named here, by arrangement"
        path = os.path.join(self.root, "matrix", "rows", "example-pay.json")
        self.assertEqual(self.submit(body(**{"Maintainer run": tick}))[0], 0)
        row = json.load(open(path))
        row["maintainer"] = {"kind": "package", "package": {"registry": "npm", "name": "example-pay", "start": ["node", "s.js"],
                                                            "port": 4021}}
        with open(path, "w") as f:
            json.dump(row, f, indent=1)
        # the form also names a testnet endpoint: that concerns a live run only, a package arrangement stays
        rc, out = self.submit(body(**{"Maintainer run": tick, "Version or commit": "1.5.0",
                                      "Testnet endpoint URL (if any)": "https://pay.example.org/x402/testnet/audit"}))
        self.assertEqual(rc, 0, out)
        self.assertEqual((json.load(open(path)).get("maintainer") or {}).get("kind"), "package")
        self.assertNotIn("maintainer run arrangement", out)

    def test_maintainer_run_is_a_separate_optional_consent(self) -> None:
        tick = "- [X] Optitransfer may run the suite against the endpoint or package named here, by arrangement"
        rc, out = self.submit(body(**{"Maintainer run": tick}))
        self.assertEqual(rc, 0, out)
        row = json.load(open(os.path.join(self.root, "matrix", "rows", "example-pay.json")))
        self.assertIs(row["consent"]["maintainer_run"], True)
        # Ticked under another section it does not count.
        self.setUp()
        rc, out = self.submit(body(**{"Free run program": tick}))
        self.assertEqual(rc, 0, out)
        row = json.load(open(os.path.join(self.root, "matrix", "rows", "example-pay.json")))
        self.assertIs(row["consent"]["maintainer_run"], False)
        form = open(os.path.join(ROOT, ".github", "ISSUE_TEMPLATE", "matrix-row.yml"), encoding="utf-8").read()
        self.assertIn(tick[6:], form)

    def test_readme_snippet_has_badge_and_attribution_line(self) -> None:
        md = open(os.path.join(ROOT, "docs", "MATRIX.md"), encoding="utf-8").read()
        line = next(x for x in md.splitlines() if x.startswith("- Markdown: "))
        self.assertIn("badge/<slug>.svg", line)
        self.assertIn("Conformance tested by [Optitransfer/x402-conformance](https://atsp-protocol.github.io/"
                      "x402-conformance/matrix/#<slug>)", line)
        self.assertIn("Conformance tested by <a href=", next(x for x in md.splitlines() if x.startswith("- HTML: ")))

    def test_a_row_that_the_ticked_maintainer_run_would_refuse_is_not_called_valid(self) -> None:
        # The form said 'Your row is valid' of a row with the maintainer run ticked and a main network among its networks;
        # the run refuses that row whole. The form's check asks the run's own rule first, and both must say the same.
        tick = "- [X] Optitransfer may run the suite against the endpoint or package named here, by arrangement"
        both, test_alone = "eip155:84532, eip155:8453", "eip155:84532"

        def the_run_takes(root: str) -> str:
            try:
                run.load_row(pathlib.Path(root), "example-pay")
            except run.Refused as e:
                return str(e)
            return ""

        rc, out = self.submit(body(**{"Maintainer run": tick, "Type": "MCP tool", "Networks (CAIP-2 ids)": both}))
        self.assertEqual(rc, 1, out)
        self.assertNotIn("Your row is valid", out)
        for part in ("Your row could not be added yet", "you ticked 'Maintainer run'", "test networks alone",
                     "which names eip155:8453 (a main network",
                     "Take it out of 'Networks (CAIP-2 ids)', or untick 'Maintainer run'",
                     "Edit the issue to fix it, and the check runs again"):
            self.assertIn(part, out)
        self.assertNotIn("eip155:84532 (", out, "the test network is not named as a fault")
        self.assertEqual(self.rows(), [], "nothing is written for such a row")
        # the same row WRITTEN, as the old check wrote it: the run itself refuses it, for the reason the form now gives
        row, _, bad = from_issue(body(**{"Maintainer run": tick, "Type": "MCP tool", "Networks (CAIP-2 ids)": both}), ISSUE)
        self.assertEqual(bad, [])
        os.makedirs(os.path.join(self.root, "matrix", "rows"), exist_ok=True)
        with open(os.path.join(self.root, "matrix", "rows", "example-pay.json"), "w", encoding="utf-8") as f:
            json.dump(row, f)
        self.assertEqual(the_run_takes(self.root), run.NOT_TESTNET)
        # each way out that the message names: without the main network, and without the tick
        for form in ({"Maintainer run": tick, "Networks (CAIP-2 ids)": test_alone}, {"Networks (CAIP-2 ids)": both}):
            self.setUp()
            rc, out = self.submit(body(**form))
            self.assertEqual(rc, 0, out)
            self.assertIn("Your row is valid", out)
            if "Maintainer run" in form:
                self.assertEqual(the_run_takes(self.root), "", "a row the form calls valid with the tick is one the run takes")
        # a facilitator may name the longer list of test networks, and nobody else: as the run has it
        for kind, takes in (("facilitator (hosted)", True), ("SDK", False)):
            self.setUp()
            rc, out = self.submit(body(**{"Maintainer run": tick, "Type": kind, "Networks (CAIP-2 ids)": "stellar:testnet"}))
            self.assertEqual(rc == 0, takes, out)
            if not takes:
                self.assertIn("which names stellar:testnet", out)
        # an update: the arrangement a maintainer wrote is part of what is asked
        self.setUp()
        self.assertEqual(self.submit(body(**{"Maintainer run": tick, "Networks (CAIP-2 ids)": test_alone}))[0], 0)
        path = os.path.join(self.root, "matrix", "rows", "example-pay.json")
        with open(path, encoding="utf-8") as f:
            arranged = json.load(f)
        arranged["maintainer"] = {"kind": "package", "testnet_id": "eip155:1"}
        with open(path, "w", encoding="utf-8") as f:
            json.dump(arranged, f)
        rc, out = self.submit(body(**{"Maintainer run": tick, "Networks (CAIP-2 ids)": test_alone}))
        self.assertEqual(rc, 1, out)
        self.assertIn(f"you ticked 'Maintainer run', and that run would refuse this row: {run.NOT_TESTNET}", out)

    def test_a_row_that_names_no_network_is_not_called_valid(self) -> None:
        # The form asks for the networks, and an issue can be EDITED until the field is empty. The check then said 'Your row
        # is valid', with the maintainer run ticked too: that run's rule had nothing to compare, and a row without a
        # network says nothing a reader of the matrix can use.
        tick = "- [X] Optitransfer may run the suite against the endpoint or package named here, by arrangement"
        for form in ({"Networks (CAIP-2 ids)": ""}, {"Networks (CAIP-2 ids)": " , ", "Maintainer run": tick}):
            with self.subTest(form=sorted(form)):
                self.setUp()
                rc, out = self.submit(body(**form))
                self.assertEqual(rc, 1, out)
                self.assertNotIn("Your row is valid", out)
                self.assertIn("'Networks (CAIP-2 ids)' names no network: write the CAIP-2 id of each network your project runs "
                              "on, for example eip155:84532", out)
                self.assertEqual(self.rows(), [], "nothing is written for such a row")
        self.setUp()
        self.assertEqual(self.submit(body())[0], 0, "the form as it is filled in passes as before")

    def test_mainnet_only_is_live_not_run(self) -> None:
        rc, out = self.submit(body(**{"Environments you offer": "mainnet-only", "Networks (CAIP-2 ids)": "eip155:8453"}))
        self.assertEqual(rc, 0, out)
        v = next(x for x in self.pages()["rows"] if x["slug"] == "example-pay")
        self.assertEqual(v["environment"], "live-not-run")

    def test_another_issue_cannot_take_a_row(self) -> None:
        self.assertEqual(self.submit(body())[0], 0)
        rc, out = self.submit(body(**{"Version or commit": "9.9.9"}), issue=ISSUE[:-1] + "8")
        self.assertEqual(rc, 1, out)
        self.assertIn("belongs to another issue", out)
        rc, out = self.submit(body(**{"Version or commit": "1.5.0"}))
        self.assertEqual(rc, 0, out)

    def test_attestation_link_must_be_a_run_in_the_rows_repo(self) -> None:
        key = "Full-suite run with an attestation (optional)"
        for bad in ("https://github.com/evil/repo/actions/runs/123", "https://example.com/runs/1",
                    "https://github.com/example/example-pay/actions/runs/abc", "{\"results\": []}"):
            rc, out = self.submit(body(**{key: bad}))
            self.assertEqual(rc, 1, f"{bad}: {out}")
            self.assertEqual(self.rows(), [])
        gh_out = os.path.join(self.root, "gh-out")
        p = os.path.join(self.root, "issue.md")
        open(p, "w").write(body(**{key: "https://github.com/example/example-pay/actions/runs/123"}))
        r = subprocess.run([sys.executable, TOOL, "--from-issue", p, "--issue-url", ISSUE, "--root", self.root,
                            "--github-output", gh_out], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)
        out = dict(x.split("=", 1) for x in open(gh_out).read().splitlines())
        self.assertEqual((out["attest_repo"], out["attest_run"]), ("example/example-pay", "123"))
        row = json.load(open(os.path.join(self.root, "matrix", "rows", "example-pay.json")))
        self.assertIsNone(row["tier"])  # tier 2 only once tools/attestation.py has verified the attestation

    def test_check_flags_bad_row_and_stale_table(self) -> None:
        self.assertEqual(self.submit(body())[0], 0)
        p = os.path.join(self.root, "matrix", "rows", "example-pay.json")
        row = json.load(open(p))
        row["consent"]["listing"] = False
        json.dump(row, open(p, "w"))
        r = subprocess.run([sys.executable, TOOL, "--check", "--root", self.root], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        row["consent"]["listing"] = True
        row["version"] = "2.0.0"
        json.dump(row, open(p, "w"))
        r = subprocess.run([sys.executable, TOOL, "--check", "--root", self.root], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn("stale", r.stdout)


def owner_row(**over: object) -> dict:
    """A row the owner's manual add writes (XC-217): consent.basis, no contact and no source_issue."""
    row = {"schema": "x402-conformance.matrix-row/1", "slug": "example-pay", "project": "Example Pay", "type": "sdk",
           "repo": "https://github.com/example/example-pay", "languages": ["TypeScript"], "chains": ["EVM"],
           "networks": ["eip155:8453"], "environments": ["mainnet-only"], "version": "1.4.0",
           "consent": {"listing": True, "data_license": True, "testnet_only": True, "badge": True,
                       "basis": "written agreement, 2026-12-14"},
           "evidence": None, "tier": "maintainer-live", "attestation": None}
    row.update(over)
    return row


class RowVersionPairsWithEvidence(unittest.TestCase):
    """A row's version equals the version its evidence ran: a row and its evidence move together
    (tools/row_from_evidence.py --update), so no path can show one version beside another's run."""

    def tree(self) -> str:
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        for d in ("matrix", "evidence", "docs"):
            if os.path.isdir(os.path.join(ROOT, d)):
                shutil.copytree(os.path.join(ROOT, d), os.path.join(root, d))
        shutil.copy2(os.path.join(ROOT, "README.md"), os.path.join(root, "README.md"))
        return root

    def check(self, root: str) -> tuple[int, str]:
        p = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "matrix_rows.py"), "--check", "--root", root],
                           capture_output=True, text=True)
        return p.returncode, p.stdout + p.stderr

    def paired(self) -> list[tuple[str, str]]:
        out = []
        for name in sorted(n for n in os.listdir(os.path.join(ROOT, "matrix", "rows")) if n.endswith(".json")):
            r = json.load(open(os.path.join(ROOT, "matrix", "rows", name), encoding="utf-8"))
            rj = os.path.join(ROOT, str(r.get("evidence") or "-"), "run.json")
            if r.get("evidence") and os.path.isfile(rj) and json.load(open(rj, encoding="utf-8")).get("version"):
                out.append((name, str(r["version"])))
        return out

    def test_every_committed_row_pairs_with_its_evidence(self) -> None:
        self.assertTrue(self.paired(), "no row with versioned evidence: this test would compare nothing")
        rc, out = self.check(self.tree())
        self.assertEqual(rc, 0, out)

    def test_a_hand_edited_row_version_is_refused(self) -> None:
        name, version = self.paired()[0]
        root = self.tree()
        p = os.path.join(root, "matrix", "rows", name)
        text = open(p, encoding="utf-8").read()
        self.assertEqual(text.count(f'"version": "{version}"'), 1)
        open(p, "w", encoding="utf-8").write(text.replace(f'"version": "{version}"', '"version": "99.0.0"'))
        rc, out = self.check(root)
        self.assertEqual(rc, 1, out)
        self.assertIn(f"version 99.0.0 but its evidence ran version {version}", out)


class VersionIsWhoseWord(unittest.TestCase):
    """A run by address names no version of the project: the page says whose word the version is."""

    def test_a_version_that_no_run_names_is_the_projects_word_and_one_that_a_run_names_is_not(self) -> None:
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        os.makedirs(os.path.join(root, "evidence/impl-matrix/p"))
        run = os.path.join(root, "evidence/impl-matrix/p/run.json")
        for said, want in (({"version": "1.2.3"}, "1.2.3"),
                           ({"target": "https://p.example"}, "1.2.3 (as the project gives it)")):
            with open(run, "w", encoding="utf-8") as f:
                json.dump(said, f)
            self.assertEqual(M.version_shown({"version": "1.2.3", "evidence": "evidence/impl-matrix/p"}, root), want)
        self.assertEqual(M.version_shown({"version": "1.2.3"}, root), "1.2.3 (as the project gives it)")

    def test_no_table_calls_it_the_version_tested_and_each_shows_whose_word_it_is(self) -> None:
        rows, bad = M.load_rows(ROOT)
        self.assertEqual(bad, [])
        shown = {str(v["slug"]): str(v["version_shown"]) for v in M.view(rows, ROOT) if v["tier"]}
        said = [M.SAID_BY_PROJECT in v for v in shown.values()]
        self.assertTrue(any(said) and not all(said), shown)
        md = M.table(rows, ROOT)
        self.assertNotIn("version tested", md)
        for v in shown.values():
            self.assertIn(f"| {v} |", md)


class HostedFacilitatorBeforeItsRun(unittest.TestCase):
    """A hosted facilitator is out of reach until its operator has given both a testnet address and permission."""

    def test_a_named_testnet_address_with_the_operators_permission_is_testnet(self) -> None:
        row: dict[str, object] = {"type": "facilitator-hosted", "environments": ["testnet"],
                                  "testnet_endpoint": "https://facilitator.example", "consent": {"facilitator_operator": True}}
        self.assertEqual(M.environment(row, None), "testnet")
        for less in ({"consent": {"facilitator_operator": False}}, {"consent": {}}, {"testnet_endpoint": None},
                     {"environments": ["mainnet-only"]}):
            self.assertEqual(M.environment({**row, **less}, None), "out-of-reach", less)
        self.assertEqual(M.environment(row, {"environment": "devnet"}), "devnet", "a run says where it ran")


class OwnerAddRows(unittest.TestCase):
    """XC-217's row shape, in the schema XC-212 edits: consent.basis 'written agreement,
    YYYY-MM-DD'; with it, no contact and no source_issue, and a maintainer-package or maintainer-live tier."""

    def problems(self, row: dict) -> list[str]:
        return problems(row, ROOT)

    def test_owner_row_is_valid(self) -> None:
        self.assertEqual(self.problems(owner_row()), [])
        self.assertEqual(self.problems(owner_row(tier="maintainer-package")), [])

    def test_basis_pattern(self) -> None:
        for bad in ("written agreement", "written agreement, 14 Dec 2026", "email, 2026-12-14",
                    "written agreement, 2026-12-14 by a@b"):
            row = owner_row()
            row["consent"]["basis"] = bad
            self.assertTrue(self.problems(row), bad)

    def test_owner_row_carries_no_contact_or_issue(self) -> None:
        for k, v in (("contact", "@someone"), ("source_issue", "https://github.com/example/example-pay/issues/7")):
            self.assertIn(f"{k}: a row with consent.basis (the owner's manual add) carries no {k}",
                          self.problems(owner_row(**{k: v})))

    def test_owner_row_tier(self) -> None:
        for tier in ("external-verified", "full-suite-self-hosted", "maintainer-facilitator", None):
            self.assertIn("tier: a row with consent.basis is listed at maintainer-package or maintainer-live",
                          self.problems(owner_row(tier=tier)), tier)

    def test_owner_row_renders_everywhere_without_contact_or_issue(self) -> None:
        import matrix_rows as M
        row = owner_row(tier="maintainer-package")
        self.assertEqual(self.problems(row), [])
        out = [json.dumps(M.view([row], ROOT), default=str), M.table([row], ROOT), *M.page([row], ROOT),
               M.readme_block([row], ROOT), json.dumps(M.badges([row], ROOT))]
        for text in out:
            self.assertNotIn("example-pay/issues", text)   # the row's own issue; the generic form link stays
            self.assertNotIn("None", text.replace("null", ""))
        self.assertIn("example-pay", "".join(out))

    def test_an_owner_live_row_is_labelled_live_unpaid_and_only_it(self) -> None:
        # XC-217 signs "Maintainer-verified (live unpaid)" for the owner's live rows; XC-166 signs "(live)" for a run
        # against a project's testnet endpoint, on the same tier id. One constant, read from one place.
        import matrix_rows as M
        self.assertEqual(M.OWNER_LIVE_LABEL, "Maintainer-verified (live unpaid)")
        self.assertEqual(M.tier_label_of(owner_row(), "maintainer-live"), M.OWNER_LIVE_LABEL)
        testnet = owner_row()
        testnet["consent"].pop("basis")
        self.assertEqual(M.tier_label_of(testnet, "maintainer-live"), "Maintainer-verified (live)")
        self.assertEqual(M.tier_label_of(owner_row(), "maintainer-package"), "Maintainer-verified (package)")
        left, _ = M.badge_text("maintainer-live", "v1.7.1", 9, 9, "2026-12-15", False, False,
                               label=M.tier_label_of(owner_row(), "maintainer-live"))
        self.assertTrue(left.startswith("Maintainer-verified (live unpaid) \u00b7 x402-conformance v1.7.1"), left)
        self.assertTrue(M.badge_text("maintainer-live", "v1.7.1", 9, 9, "x", False, False)[0]
                        .startswith("Maintainer-verified (live) \u00b7"))

    def test_a_form_row_still_needs_contact_and_issue(self) -> None:
        row = owner_row(contact="@example", source_issue="https://github.com/example/example-pay/issues/7",
                        tier=None, networks=["eip155:84532"], environments=["testnet"])
        row["consent"].pop("basis")
        self.assertEqual(self.problems(row), [])
        for k in ("contact", "source_issue"):
            r = json.loads(json.dumps(row))
            r.pop(k)
            self.assertIn(f"{k}: required (only the owner's manual add, with consent.basis, has none)",
                          self.problems(r), k)


class UrlModeRows(unittest.TestCase):
    """XC-212: a row listed from a url-mode run shows how it was verified, 'Live unpaid (project CI)', and on a mainnet
    network the note that paid steps were not exercised."""

    def setUp(self) -> None:
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        os.makedirs(os.path.join(self.root, "matrix", "attestations"))

    def row(self, networks: list[str]) -> dict:
        import matrix_rows as M
        res = {"P1": {"status": "pass"}, "R24": {"status": "not_run", "reason": M.SELF_HOSTED}}
        run = {"mode": "url", "networks": networks, "results": res, "suite": {"version": "1.7.1"}}
        att = {"schema": M.SUITE_RUN, "run_json": json.dumps(run), "verified_at": "2026-12-15T12:00:00Z",
               "suite_status": "current"}
        json.dump(att, open(os.path.join(self.root, "matrix", "attestations", "example-pay.json"), "w"))
        return {**owner_row(), "tier": "external-verified", "attestation": "matrix/attestations/example-pay.json",
                "networks": networks}

    def test_mainnet_url_row_label_and_note(self) -> None:
        import matrix_rows as M
        v = M.view([self.row(["eip155:8453"])], self.root)[0]
        self.assertEqual(v["tier_label"], "Live unpaid (project CI)")
        self.assertEqual(v["note"], "Unpaid checks (live, mainnet): paid steps not exercised")
        self.assertIn("Unpaid checks (live, mainnet): paid steps not exercised", M.md_row(v))
        self.assertIn("Unpaid checks (live, mainnet): paid steps not exercised", M.html_row(v))

    def test_pages_row_shows_the_badge_once_not_the_raw_snippets(self) -> None:
        import matrix_rows as M
        row = next(x for x in M.view(M.load_rows(ROOT)[0], ROOT) if x["slug"] == "sipiteno")
        html_row = M.html_row(row)
        self.assertIn('badge/sipiteno.svg', html_row)
        self.assertIn("Conformance tested by Optitransfer/x402-conformance", html_row)
        self.assertNotIn("<code>[![", html_row)
        self.assertNotIn("&lt;a href", html_row)

    def test_testnet_url_row_has_no_mainnet_note(self) -> None:
        import matrix_rows as M
        v = M.view([self.row(["eip155:84532"])], self.root)[0]
        self.assertEqual(v["tier_label"], "Live unpaid (project CI)")
        self.assertNotIn("note", v)


class Freshness(unittest.TestCase):
    def test_alignment(self) -> None:
        rel = {"checked_at": "2026-10-25", "latest": "v1.5.0", "default_branch_commit": None, "behind_since": None}
        self.assertEqual(alignment("1.5.0", "2026-10-20", rel), ("current", False))
        self.assertEqual(alignment("1.4.0", "2026-10-20", {**rel, "behind_since": "2026-10-18"}),
                         ("behind (v1.4.0 tested, v1.5.0 latest)", False))
        self.assertEqual(alignment("1.4.0", "2026-10-20", {**rel, "behind_since": "2026-09-25"})[1], True)
        self.assertEqual(alignment("1.5.0", "2026-09-24", rel), ("stale", True))
        self.assertEqual(alignment("1.5.0", "2026-10-20", None), ("not checked yet", False))
        self.assertEqual(alignment("1.5.0", None, rel), ("not run yet", False))
        # after the free run program ends, a row whose last run predates the end goes stale; a later self-run does not
        ended = ("stale (free run program ended 2026-10-24)", True)
        self.assertEqual(alignment("1.5.0", "2026-10-20", rel, "2026-10-24"), ended)
        same_day = {**rel, "checked_at": "2026-10-24"}
        self.assertEqual(alignment("1.5.0", "2026-10-24", same_day, "2026-10-24"), ("current", False))
        self.assertEqual(alignment("1.5.0", "2026-10-25", rel, "2026-10-24"), ("current", False))

    def test_badge_shows_version_and_is_never_grey_for_age(self) -> None:
        """The badge shows the tier, the suite tag (the suite version), checks passed out of applicable and the date.
        A listed badge never turns grey (XC-213); only a withdrawn row's 'not listed' badge is grey (XC-165)."""
        l1, r1 = badge_text("external-verified", "v1.7.0", 6, 7, "2026-10-20", False, False)
        self.assertEqual((l1, r1), ("External-verified \u00b7 x402-conformance v1.7.0 \u00b7 Optitransfer",
                                    "6/7 checks \u00b7 2026-10-20"))
        l2, r2 = badge_text("full-suite-self-hosted", "v1.7.0", 65, 66, "2026-10-22", False, False)
        self.assertEqual(l2, "Full suite (self-hosted) \u00b7 x402-conformance v1.7.0 \u00b7 Optitransfer")
        self.assertEqual(badge_text("external-verified", "v1.7.0", 6, 7, "2026-10-20", True, False)[1],
                         "6/7 checks \u00b7 2026-10-20")
        self.assertEqual(badge_text("full-suite-self-hosted", "v1.6.0", 6, 7, "2026-10-22", False, True)[1],
                         "6/7 checks \u00b7 2026-10-22")
        listed, withdrawn = badge_svg("p", l1, r1, False), badge_svg("p", l1, "not listed", True)
        self.assertIn(">6/7 checks \u00b7 2026-10-20<", listed)
        self.assertIn("#2e7d32", listed)
        self.assertIn("#9e9e9e", withdrawn)

    def test_release_facts_private_row_shows_tested_with(self) -> None:
        import tempfile
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        for rel in ("docs", "matrix", "evidence"):
            shutil.copytree(os.path.join(ROOT, rel), os.path.join(d, rel))
        p = os.path.join(d, "matrix", "rows", "a2a-live-node.json")
        row = json.load(open(p))
        row["release"] = {"checked_at": "2026-12-14", "latest": "v1.9.0",
                          "default_branch_commit": None, "behind_since": "2026-10-01", "readme_badge": True}
        json.dump(row, open(p, "w"))
        import matrix_rows as MR
        rows, bad = MR.load_rows(d)
        self.assertEqual(bad, [])
        v = next(x for x in MR.view(rows, d) if x["slug"] == "a2a-live-node")
        self.assertTrue(str(v["tested_with"]).startswith("tested with "))
        self.assertEqual(v["last_run"], "2026-12-16")
        md = MR.table(rows, d)
        html = MR.page(rows, d)[0]
        self.assertNotRegex(md + html, SHAMING)
        self.assertEqual(json.load(open(p))["release"]["behind_since"], "2026-10-01")

    def test_example_row_is_labelled_and_not_counted(self) -> None:
        md = open(os.path.join(ROOT, "docs", "MATRIX.md"), encoding="utf-8").read()
        line = next(x for x in md.splitlines() if 'id="project-example"' in x)
        self.assertIn("Example (illustrative, not a real result)", line)
        self.assertIn("example-org/example-x402-server", line)
        html = open(os.path.join(ROOT, "docs", "site", "matrix", "index.html"), encoding="utf-8").read()
        self.assertIn('<tr id="example" class="example"', html)
        self.assertIn('<td><strong>Example (illustrative, not a real result):', html)
        pages = json.load(open(os.path.join(ROOT, "docs", "site", "matrix", "rows.json"), encoding="utf-8"))
        self.assertNotIn("example", [r["slug"] for r in pages["rows"]])

    def test_weekly_check_records_release_and_verifies_attestations(self) -> None:
        from test_attestation import make_attestation, make_root
        root = make_root()
        self.addCleanup(shutil.rmtree, root, True)
        f, g = make_attestation(root)
        facts = os.path.join(root, "facts.json")
        reqs = os.path.join(root, "req.jsonl")
        readme = "[![b](https://atsp-protocol.github.io/x402-conformance/badge/example-pay.svg)](x)"
        json.dump({"example-pay": {"latest": "v1.5.0", "latest_commit": COMMIT_A, "default_branch_commit": "b" * 40,
                                   "attest": {"file": f, "gh_json": g}, "readme": readme}}, open(facts, "w"))
        tool = os.path.join(ROOT, "tools", "matrix_freshness.py")
        r = subprocess.run([sys.executable, tool, "--today", "2026-10-25", "--root", root, "--facts", facts,
                            "--requests", reqs], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("attestation verified", r.stdout)
        row = json.load(open(os.path.join(root, "matrix", "rows", "example-pay.json")))
        self.assertEqual((row["version"], row["tier"]), ("1.5.0", "full-suite-self-hosted"))
        self.assertEqual(row["release"]["behind_since"], None)
        self.assertFalse(os.path.exists(reqs))  # the version tested is the latest release: no rerun asked
        pages = json.load(open(os.path.join(root, "docs", "site", "matrix", "rows.json")))
        v = next(x for x in pages["rows"] if x["slug"] == "example-pay")
        self.assertEqual((v["tested_with"][:12], v["readme_badge"], v["tier_label"]),
                         ("tested with ", "shown", "Full suite (self-hosted)"))
        # A later release asks the run queue for a tier-1 rerun and puts the row behind from that day.
        json.dump({"example-pay": {"latest": "v1.6.0", "latest_commit": "c" * 40, "default_branch_commit": "c" * 40}},
                  open(facts, "w"))
        for day in ("2026-11-01", "2026-11-08"):
            subprocess.run([sys.executable, tool, "--today", day, "--root", root, "--facts", facts, "--requests", reqs],
                           capture_output=True)
        row = json.load(open(os.path.join(root, "matrix", "rows", "example-pay.json")))
        self.assertEqual(row["release"]["behind_since"], "2026-11-01")
        self.assertIs(row["release"]["readme_badge"], None)  # README not read this time
        req = json.loads(open(reqs).read().splitlines()[0])
        self.assertEqual(req, {"slug": "example-pay", "repo": "example/example-pay", "ref": "v1.6.0", "version": "1.6.0"})
        json.dump({"example-pay": {"latest": "v1.6.0", "latest_commit": "c" * 40, "default_branch_commit": "c" * 40,
                                   "readme": "# no badge here"}}, open(facts, "w"))
        subprocess.run([sys.executable, tool, "--today", "2026-11-08", "--root", root, "--facts", facts], capture_output=True)
        pages = json.load(open(os.path.join(root, "docs", "site", "matrix", "rows.json")))
        v = next(x for x in pages["rows"] if x["slug"] == "example-pay")
        self.assertEqual(v["readme_badge"], "missing (flagged)")
        r = subprocess.run([sys.executable, TOOL, "--check", "--root", root], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_renewal_heads_up_at_five_months(self) -> None:
        t = MatrixRows("test_valid_issue_writes_row_and_table")
        t.setUp()
        self.addCleanup(shutil.rmtree, t.root, True)
        hook = "- [X] Install the notify hook so each new release joins the x402-conformance run queue"
        issue = os.path.join(t.root, "i.md")
        open(issue, "w").write(body(**{"Free run program": hook,
                                       "Testnet endpoint URL (if any)": "https://sandbox.example.com/paid"}))
        r = subprocess.run([sys.executable, TOOL, "--from-issue", issue, "--issue-url", ISSUE, "--root", t.root,
                            "--today", "2026-10-25"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)
        p = os.path.join(t.root, "matrix", "rows", "example-pay.json")
        self.assertEqual(json.load(open(p))["program_end"], "2027-04-25")
        facts, notices = os.path.join(t.root, "f.json"), os.path.join(t.root, "n.jsonl")
        json.dump({"example-pay": {"latest": None, "latest_commit": None, "default_branch_commit": None}}, open(facts, "w"))
        tool = os.path.join(ROOT, "tools", "matrix_freshness.py")
        for day in ("2027-03-24", "2027-03-25", "2027-04-01"):
            subprocess.run([sys.executable, tool, "--today", day, "--root", t.root, "--facts", facts, "--notices", notices],
                           capture_output=True)
        lines = open(notices).read().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertEqual(json.loads(lines[0])["program_end"], "2027-04-25")
        self.assertEqual(json.load(open(p))["program_notice"], "2027-03-25")


class UrlModeConsent(unittest.TestCase):
    """XC-229-AC01. The form's url-mode ticks: a ticked one is written into the row's consent, an unticked one never;
    the row with them passes the schema. It borrows MatrixRows' fixture and helper, not its tests."""
    setUp = MatrixRows.setUp
    submit = MatrixRows.submit

    LIVE = "- [X] unpaid_live: my CI may send unpaid GET requests to my own URL (needed for a url-mode row)"
    POST = "- [X] unpaid_post: my CI may send one unpaid POST, with the body my /.well-known/x402 declares, to my own URL"
    SECTION = "url mode (a service that runs only in production)"

    def row_from(self, boxes: str | None) -> dict:
        over = {} if boxes is None else {self.SECTION: boxes}
        rc, out = self.submit(body(**over))
        self.assertEqual(rc, 0, out)
        return json.load(open(os.path.join(self.root, "matrix", "rows", "example-pay.json")))

    def test_the_live_tick_writes_unpaid_live_true(self) -> None:
        c = self.row_from(self.LIVE)["consent"]
        self.assertIs(c.get("unpaid_live"), True)
        self.assertNotIn("unpaid_post", c)

    def test_both_ticks_write_both(self) -> None:
        c = self.row_from(self.LIVE + "\n" + self.POST)["consent"]
        self.assertEqual((c.get("unpaid_live"), c.get("unpaid_post")), (True, True))

    def test_without_a_tick_the_row_carries_neither_key(self) -> None:
        for boxes in (None, self.LIVE.replace("[X]", "[ ]") + "\n" + self.POST.replace("[X]", "[ ]")):
            with self.subTest(boxes=boxes is not None):
                c = self.row_from(boxes)["consent"]
                self.assertNotIn("unpaid_live", c)
                self.assertNotIn("unpaid_post", c)

    def test_the_form_carries_both_ticks_under_its_own_heading(self) -> None:
        form = open(os.path.join(ROOT, ".github", "ISSUE_TEMPLATE", "matrix-row.yml"), encoding="utf-8").read()
        self.assertIn("label: " + self.SECTION, form)
        for words in ("unpaid_live: my CI may send unpaid GET requests to my own URL",
                      "unpaid_post: my CI may send one unpaid POST"):
            self.assertIn(words, form)


if __name__ == "__main__":
    unittest.main()


# XC-213: only conforming projects are listed, never shamed. A listed row shows the suite it was
# tested with and the date, and no public output says behind, stale, failed, failing or "rerun on current suite"; the
# release facts stay in the row file, and the owner reads them privately with --aging.
SHAMING = r"(?i)\b(behind|stale|failed|failing)\b|rerun on current suite"
OLD_ROW = {"schema": "x402-conformance.matrix-row/1", "slug": "old-pay", "project": "Old Pay", "type": "sdk",
           "repo": "https://github.com/example/old-pay", "languages": ["Go"], "chains": ["EVM"],
           "networks": ["eip155:84532"], "environments": ["testnet"], "version": "1.4.0", "contact": "@example",
           "consent": {"listing": True, "data_license": True, "testnet_only": True, "badge": True},
           "source_issue": ISSUE, "tier": "external-verified", "evidence": "evidence/impl-matrix/old-pay",
           "release": {"checked_at": "2026-12-14", "latest": "v1.9.0", "latest_commit": COMMIT_A,
                       "default_branch_commit": None, "behind_since": "2026-10-01", "readme_badge": True}}
OLD_RESULT = ("external-verified", {"counts": {"passed": 9, "applicable": 9, "exercised": 9, "not_applicable": 2,
                                               "needs_self_hosted": 70, "failed": 0},
                                    "last_run": "2026-10-20", "suite_tag": "v1.6.0", "suite_status": "earlier",
                                    "na": {}, "evidence": "https://example.invalid/run"})


class Labels(unittest.TestCase):
    """A label a form or a workflow needs must exist in the repository: GitHub drops a form's label it does not have,
    and the row workflow, which runs only on issues labelled matrix-row, then never starts."""

    FORMS = {"bug": "bug.yml", "results": "add-facilitator.yml", "matrix-row": "matrix-row.yml",
             "false-positive": "false-positive.yml", "check-proposal": "check-proposal.yml",
             "corpus-case": "corpus-case.yml"}

    def run_tool(self, have: object, root: str = ROOT, raw: str | None = None) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "labels.json")
            with open(f, "w", encoding="utf-8") as fh:
                fh.write(raw if raw is not None else json.dumps([{"name": n} for n in have]))  # type: ignore[union-attr]
            return subprocess.run([sys.executable, TOOL, "--labels", f, "--root", root], capture_output=True, text=True)

    def test_every_form_label_and_every_label_a_workflow_reads_or_passes_is_needed(self) -> None:
        need, unread = labels_needed(ROOT)
        self.assertEqual(unread, [])
        for label, form in self.FORMS.items():
            self.assertIn(f".github/ISSUE_TEMPLATE/{form}", need.get(label, []), label)
        # the row workflow reads the label in its condition and passes it to gh pr create; two more workflows pass it
        for wf in ("matrix-row.yml", "run-queue.yml", "matrix-freshness.yml"):
            self.assertIn(f".github/workflows/{wf}", need["matrix-row"], wf)
        # labels a workflow creates itself before adding them are not asked of the repository
        self.assertNotIn("matrix-row: valid", need)
        self.assertNotIn("matrix-row: needs changes", need)
        self.assertEqual(set(need), set(self.FORMS), "a new needed label: add it to FORMS and create it in the repository")

    def test_all_present_passes_and_case_does_not_matter(self) -> None:
        r = self.run_tool(list(self.FORMS) + ["question"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("6 label(s) needed by the forms and workflows, 0 missing", r.stdout)
        self.assertEqual(self.run_tool([n.upper() for n in self.FORMS]).returncode, 0)
        self.assertEqual(labels_missing({"matrix-row": ["x"]}, ["Matrix-Row"]), [])

    def test_a_missing_or_renamed_label_fails_and_names_the_label_and_who_needs_it(self) -> None:
        for gone, other in (("matrix-row", "matrix row"), ("results", "result")):
            with self.subTest(gone=gone):
                r = self.run_tool([n for n in self.FORMS if n != gone] + [other])
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn(f"the repository has no label '{gone}'", r.stdout)
                self.assertIn(f".github/ISSUE_TEMPLATE/{self.FORMS[gone]}", r.stdout)
                self.assertIn("1 missing", r.stdout)
        r = self.run_tool([n for n in self.FORMS if n != "matrix-row"])
        self.assertIn(".github/workflows/matrix-row.yml", r.stdout)
        self.assertEqual(self.run_tool([]).returncode, 1)

    def test_an_unreadable_list_and_a_tree_with_nothing_to_check_are_refused(self) -> None:
        for raw in ("not json", '{"name": "bug"}', '[{"label": "bug"}]', "[1]"):
            with self.subTest(raw=raw):
                r = self.run_tool(None, raw=raw)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn("cannot read the label list", r.stdout)
        r = subprocess.run([sys.executable, TOOL, "--labels", os.path.join(ROOT, "no-such-file.json")],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        with tempfile.TemporaryDirectory() as empty:  # a check that finds nothing to check must not pass
            r = self.run_tool(list(self.FORMS), root=empty)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("nothing was checked", r.stdout)

    def tree(self, forms: dict[str, str], workflows: dict[str, str]) -> str:
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        for sub, files in ((".github/ISSUE_TEMPLATE", forms), (".github/workflows", workflows)):
            os.makedirs(os.path.join(d, sub))
            for name, text in files.items():
                with open(os.path.join(d, sub, name), "w", encoding="utf-8") as f:
                    f.write(text)
        return d

    def test_a_label_only_a_workflow_condition_reads_is_needed_in_both_shapes(self) -> None:
        # no form names these two: only the conditions do, so they are found by the condition rule or not at all
        wf = ("on:\n  issues:\n    types: [labeled]\njobs:\n  a:\n"
              "    if: contains(github.event.issue.labels.*.name, 'queue-me') && github.event.issue.state == 'open'\n"
              "  b:\n    if: github.event.label.name == 'publish-now'\n")
        root = self.tree({"bug.yml": "name: Bug\nlabels: [bug]\nbody: []\n"}, {"queue.yml": wf})
        need, unread = labels_needed(root)
        self.assertEqual(unread, [])
        self.assertEqual(need, {"bug": [".github/ISSUE_TEMPLATE/bug.yml"], "queue-me": [".github/workflows/queue.yml"],
                                "publish-now": [".github/workflows/queue.yml"]})
        r = self.run_tool(["bug", "queue-me"], root=root)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("the repository has no label 'publish-now', needed by .github/workflows/queue.yml", r.stdout)
        r = self.run_tool(["bug", "publish-now"], root=root)
        self.assertIn("the repository has no label 'queue-me', needed by .github/workflows/queue.yml", r.stdout)
        self.assertEqual(self.run_tool(["bug", "queue-me", "publish-now"], root=root).returncode, 0)

    def test_a_form_names_its_labels_as_an_inline_list_a_block_list_or_one_string(self) -> None:
        for text, want in (("labels: [bug]\n", ["bug"]), ('labels: ["a b", c]\n', ["a b", "c"]),
                           ("labels: a, b\n", ["a", "b"]), ('labels: "a, b"\n', ["a", "b"]),
                           ('labels:\n  - a\n  - "b c"\nbody:\n', ["a", "b c"]), ("labels:\n- a\nbody: x\n", ["a"]),
                           ("labels: [bug]  # triage\n", ["bug"]), ("labels: []\n", []), ("name: x\nbody: y\n", [])):
            with self.subTest(text=text):
                self.assertEqual(form_labels("name: A form\n" + text), want)
        root = self.tree({"block.yml": "name: Block\nlabels:\n  - triage\n  - needs-info\nbody: []\n"}, {})
        r = self.run_tool(["triage"], root=root)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("the repository has no label 'needs-info', needed by .github/ISSUE_TEMPLATE/block.yml", r.stdout)
        self.assertEqual(self.run_tool(["triage", "needs-info"], root=root).returncode, 0)

    def test_a_form_whose_labels_cannot_be_read_fails_and_is_named(self) -> None:
        for text in ("labels: [a\n", "labels:\nbody: x\n", "labels: [a, ]\n", "labels: ,\n"):
            with self.subTest(text=text):
                self.assertIsNone(form_labels(text))
                root = self.tree({"odd.yml": "name: Odd\n" + text, "bug.yml": "labels: [bug]\n"}, {})
                r = self.run_tool(["bug", "a"], root=root)  # every readable label is present: only the form fails it
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("could not read the labels of .github/ISSUE_TEMPLATE/odd.yml", r.stdout)

    def test_ci_reads_the_repository_labels_and_runs_the_check(self) -> None:
        ci = open(os.path.join(ROOT, ".github", "workflows", "ci.yml"), encoding="utf-8").read()
        step = [b for b in ci.split("\n      - ") if "tools/matrix_rows.py --labels" in b]
        self.assertEqual(len(step), 1, "one CI step runs the label check")
        self.assertIn("gh label list", step[0])
        self.assertIn('--repo "$GITHUB_REPOSITORY"', step[0])
        self.assertIn("GH_TOKEN: ${{ github.token }}", step[0])
        self.assertNotIn("|| true", step[0])
        # a contributor's fork has none of these labels and serves no form: the step is for the repository itself
        self.assertIn("if: ${{ !github.event.repository.fork }}", step[0])


def old_suite_view():
    from unittest import mock

    import matrix_rows as M
    return mock.patch.object(M, "results_of", lambda r, run, root: OLD_RESULT), M


class NeutralLabels(unittest.TestCase):
    def setUp(self) -> None:
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)

    def test_badge_is_the_listed_badge_with_version_and_date(self) -> None:
        for stale, rerun in ((True, False), (False, True), (True, True)):
            left, right = badge_text("external-verified", "v1.6.0", 9, 9, "2026-10-20", stale, rerun)
            self.assertEqual(right, "9/9 checks · 2026-10-20")
            self.assertIn("x402-conformance v1.6.0", left)
            self.assertNotRegex(left + right, SHAMING)

    def test_a_row_tested_on_an_older_suite_shows_tested_with_and_its_date(self) -> None:
        p, M = old_suite_view()
        with p:
            v = M.view([OLD_ROW], self.root)[0]
        self.assertEqual(v["tested_with"], "tested with v1.6.0")
        self.assertEqual(v["last_run"], "2026-10-20")
        self.assertNotIn("release_alignment", v)
        self.assertNotIn("stale", v)
        self.assertNotRegex(json.dumps(v), SHAMING)
        self.assertEqual(OLD_ROW["release"]["behind_since"], "2026-10-01")  # the fact stays in the row file

    def test_every_generated_public_output_holds_no_shaming_word(self) -> None:
        p, M = old_suite_view()
        with p:
            md = M.table([OLD_ROW], self.root)
            html, data = M.page([OLD_ROW], self.root)
            readme = M.readme_block([OLD_ROW], self.root)
            svgs = M.badges([OLD_ROW], self.root)
        for name, text in [("MATRIX.md block", md), ("index.html", html), ("rows.json", data),
                           ("README block", readme)] + list(svgs.items()):
            self.assertNotRegex(text, SHAMING, name)
        self.assertIn("tested with v1.6.0", md)
        self.assertIn("tested with v1.6.0", html)

    def test_the_listed_badge_is_never_grey(self) -> None:
        p, M = old_suite_view()
        with p:
            svg = M.badges([OLD_ROW], self.root)[f"{M.BADGES}/old-pay.svg"]
        self.assertIn("#2e7d32", svg)
        self.assertNotIn("#9e9e9e", svg)


class Aging(unittest.TestCase):
    def test_aging_lists_a_row_untested_on_the_current_suite_for_30_days_and_writes_nothing(self) -> None:
        import io
        from contextlib import redirect_stdout

        import matrix_rows as M
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        shutil.copytree(os.path.join(ROOT, "matrix", "schema"), os.path.join(root, "matrix", "schema"))
        os.makedirs(os.path.join(root, "matrix", "rows"))
        json.dump(OLD_ROW, open(os.path.join(root, "matrix", "rows", "old-pay.json"), "w"))
        before = {f: open(os.path.join(d, f), "rb").read() for d, _, fs in os.walk(root) for f in fs}
        p, _ = old_suite_view()
        out = io.StringIO()
        with p, redirect_stdout(out):
            rc = M.main(["--aging", "--root", root, "--today", "2026-12-15"])
        self.assertEqual(rc, 0)
        self.assertIn("old-pay", out.getvalue())
        self.assertIn("v1.6.0", out.getvalue())
        after = {f: open(os.path.join(d, f), "rb").read() for d, _, fs in os.walk(root) for f in fs}
        self.assertEqual(before, after)
        out = io.StringIO()
        with p, redirect_stdout(out):
            M.main(["--aging", "--root", root, "--today", "2026-11-01"])  # 12 days after the run: not yet listed
        self.assertNotIn("old-pay", out.getvalue())

    def test_aging_output_is_in_no_workflow(self) -> None:
        wf = os.path.join(ROOT, ".github", "workflows")
        for f in os.listdir(wf):
            self.assertNotIn("--aging", open(os.path.join(wf, f)).read(), f)
