"""XC-397: the format page, the bundles beside the verifier, and the verifier held against the suite. Node is needed: a missing
one fails, never skips."""

from __future__ import annotations

import base64
import copy
import hashlib
import json
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

from x402conf import __version__
from x402conf import evidence as EV
from x402conf import harness as H

ROOT = Path(__file__).resolve().parent.parent
VERIFIER, FIXTURES, PAGE = ROOT / "verifier/verify-bundle.mjs", ROOT / "verifier/fixtures", ROOT / "docs/RESULT-BUNDLE.md"
GRADED = ("P1", "P2", "P3", "P4", "P5", "P6", "P7")
FIRST = (2, 1, 0)  # the first release whose reports have the evidence object


def node(*args: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    exe = shutil.which("node")
    if not exe:
        raise AssertionError("node is needed for this test: a missing tool fails, never skips")
    return subprocess.run([exe, *args], input=stdin, capture_output=True, text=True, timeout=120)


def git(*args: str) -> bytes | None:
    r = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True)
    return r.stdout if r.returncode == 0 else None


def table() -> dict[str, dict[str, Any]]:
    return dict(json.loads((FIXTURES / "expected.json").read_text(encoding="utf-8"))["bundles"])


def releases() -> dict[str, str]:
    p = node(
        "--input-type=module",
        "-e",
        f"import {{RELEASES}} from {json.dumps(VERIFIER.as_uri())}; console.log(JSON.stringify(RELEASES))",
    )
    return dict(json.loads(p.stdout))


def section(name: str) -> str:
    return PAGE.read_text(encoding="utf-8").split(f"## {name}\n", 1)[1].split("\n## ", 1)[0]


def release_problems(known: dict[str, str], version: str, tags: list[str], catalogue_at: Any, writes_block: Any) -> list[str]:
    """What the verifier's list lacks: each released version whose code writes the block, and the one being prepared, the
    tree's own version while it has no tag. catalogue_at(None) is the tree's own file."""
    out = []
    wanted = [(t, t) for t in tags if writes_block(t)]
    if version not in tags and tuple(int(x) for x in version.split(".")) >= FIRST:
        wanted.append((version, None))
    for release, where in wanted:
        want = hashlib.sha256(catalogue_at(where)).hexdigest()
        if known.get(release) != want:
            out.append(f'verifier/verify-bundle.mjs, RELEASES: "{release}": "{want}",')
    return out


class Bundle(unittest.TestCase):
    def test_every_bad_fixture_is_refused_by_the_verifier_and_every_good_one_passes(self) -> None:
        for name, want in table().items():
            p = node(str(VERIFIER), str(FIXTURES / name))
            self.assertEqual(p.returncode, 0 if want["verified"] else 1, f"{name}: {p.stdout}{p.stderr}")
            self.assertEqual(name.startswith("good-"), want["verified"], name)
            if not want["verified"]:
                self.assertIn(want["says"], p.stdout, name)

    def test_the_format_page_names_every_member_of_the_bundle(self) -> None:
        text = PAGE.read_text(encoding="utf-8")
        parts = section("The parts")
        for m in EV.MEMBERS:
            self.assertRegex(parts, rf"(?m)^\| `{m}` \|", m)
        entries = [json.loads(ln) for f in FIXTURES.glob("*/run.jsonl") for ln in f.read_text(encoding="utf-8").splitlines()]
        for m in {k for e in entries for k in e}:
            self.assertIn(f"`{m}`" if m not in ("schema", "written_by") else f'"{m}"', parts, m)
        self.assertIn(EV.LOG_SCHEMA, parts)
        for word in ("`SHA256SUMS`", "`run.json`", *(f"| {p} |" for p in GRADED)):
            self.assertIn(word, text)
        # a member the page leaves out would be seen
        self.assertNotRegex(parts, r"(?m)^\| `signature` \|")

    def test_the_table_of_expected_answers_matches_the_fixtures(self) -> None:
        self.assertEqual(sorted(p.name for p in FIXTURES.iterdir() if p.is_dir() and p.name != "__pycache__"), sorted(table()))
        self.assertGreater(sum(not w["verified"] for w in table().values()), 9)
        node("--version")
        self.assertTrue(
            (ROOT / "ts/dist/src/cli.js").exists(), "build the TypeScript suite first: cd ts && npm ci && npm run build"
        )
        with tempfile.TemporaryDirectory() as d:  # made again from the suite's command lines: the same bytes
            r = subprocess.run(
                [sys.executable, str(FIXTURES / "make.py"), "--out", d], capture_output=True, text=True, cwd=ROOT
            )
            self.assertEqual(r.returncode, 0, r.stderr[-500:])
            made = {str(p.relative_to(d)): p.read_bytes() for p in Path(d).rglob("*") if p.is_file()}
        ours = {
            str(p.relative_to(FIXTURES)): p.read_bytes()
            for p in FIXTURES.rglob("*")
            if p.is_file() and p.name != "make.py" and "__pycache__" not in p.parts
        }
        self.assertEqual(sorted(made), sorted(ours))
        self.assertEqual([n for n in made if made[n] != ours[n]], [], "run verifier/fixtures/make.py")

    def test_the_verifier_and_the_suite_agree_on_every_check_the_verifier_grades(self) -> None:
        answers = made_up_answers(3000) + both_mistakes_of_2_0_0()
        mine = [suite_grades(a) for a in answers]
        script = (
            f"import {{gradeAnswer}} from {json.dumps(VERIFIER.as_uri())}; let s = '';"
            "for await (const c of process.stdin) s += c;"
            "console.log(JSON.stringify(JSON.parse(s).map(gradeAnswer)));"
        )
        p = node("--input-type=module", "-e", script, stdin=json.dumps([entry(a) for a in answers]))
        self.assertEqual(p.returncode, 0, p.stderr[-500:])
        differ, same = [], dict.fromkeys(((c, v) for c in GRADED for v in ("pass", "fail")), 0)
        for a, suite, other in zip(answers, mine, json.loads(p.stdout), strict=True):
            for c in GRADED:
                if other.get(c) == "open":
                    continue
                if suite.get(c) != other.get(c):
                    differ.append((c, suite.get(c), other.get(c), a))
                elif (c, suite.get(c)) in same:
                    same[(c, suite[c])] += 1
        self.assertEqual(differ[:3], [])
        self.assertEqual(
            {k: v for k, v in same.items() if v < 20}, {}, "each check passes and fails often enough to say something"
        )

    def test_every_release_that_writes_the_block_is_in_the_verifiers_list_the_one_being_prepared_too(self) -> None:
        known = releases()
        tags = [t[1:] for t in (git("tag", "-l", "v*.*.*") or b"").decode().split()]

        def at(ref: str | None) -> bytes:
            if ref is None:
                return (ROOT / "agent/catalog.json").read_bytes()
            return git("show", f"refs/tags/v{ref}:agent/catalog.json") or b""

        def writes(ref: str) -> bool:
            return git("cat-file", "-e", f"refs/tags/v{ref}:src/x402conf/evidence.py") is not None

        if tags:
            self.assertEqual(release_problems(known, __version__, tags, at, writes), [])
        else:  # a checkout without tags can say that much
            numbers = re.findall(r"(?m)^## (\d+\.\d+\.\d+) \(", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
            for v in {*numbers, __version__}:
                if tuple(int(x) for x in v.split(".")) >= FIRST:
                    self.assertIn(v, known)
        # planted: a release cut without its line, one with another release's hash, and the one being prepared
        cat = {"2.1.0": b"one", None: b"two"}
        for ver, had, want in (
            ("2.1.0", {}, 1),
            ("2.1.0", {"2.1.0": hashlib.sha256(b"two").hexdigest()}, 1),
            ("2.1.0", {"2.1.0": hashlib.sha256(b"one").hexdigest()}, 0),
            ("2.2.0", {"2.1.0": hashlib.sha256(b"one").hexdigest()}, 1),
        ):
            self.assertEqual(
                len(release_problems(had, ver, ["2.0.0", "2.1.0"], cat.get, lambda t: t == "2.1.0")), want, (ver, had)
            )

    def test_the_page_says_that_a_bundle_carries_the_address_and_the_raw_answers(self) -> None:
        text = " ".join(section("Make one, check one").split())
        self.assertIn("A bundle holds the address of the service and its raw answers.", text)
        self.assertIn("Whoever hands one on hands those on too", text)

    def test_the_docs_say_that_we_wrote_this_verifier_and_that_no_outside_party_has_yet(self) -> None:
        head = " ".join(PAGE.read_text(encoding="utf-8").split("\n## ", 1)[0].split())
        self.assertIn("I wrote it, the maker of the suite", head)
        self.assertIn("until somebody does, nobody has", head)
        using = " ".join((ROOT / "docs/USING.md").read_text(encoding="utf-8").split())
        self.assertIn("nobody outside this project has checked a result with a program of their own yet", using)


# ---------------- made-up answers, graded by both ----------------
EVM: dict[str, Any] = {
    "scheme": "exact",
    "network": "eip155:84532",
    "amount": "10000",
    "maxTimeoutSeconds": 60,
    "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
    "payTo": "0x209693Bc6afc0C5328bA36FaF03C514EF312287C",
    "extra": {"name": "USDC", "version": "2"},
}
SOLANA: dict[str, Any] = {**EVM, "network": "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1", "extra": {"feePayer": "1" * 31 + "2"}}
V2: dict[str, Any] = {"x402Version": 2, "resource": {"url": "https://a.example/x"}, "accepts": [EVM, SOLANA]}
UPTO: dict[str, Any] = {**V2, "accepts": [{**SOLANA, "scheme": "upto", "extra": {"paymentFlow": "eager"}}]}
V1: dict[str, Any] = {
    "x402Version": 1,
    "accepts": [
        {
            **{k: v for k, v in EVM.items() if k != "amount"},
            "network": "base-sepolia",
            "maxAmountRequired": "10000",
            "resource": "https://a.example/x",
            "description": "d",
        }
    ],
}
VALUES: list[Any] = [
    None,
    "",
    0,
    1,
    2,
    3,
    -1,
    60.0,
    60.5,
    False,
    True,
    [],
    {},
    "0",
    "010",
    "10.5",
    "1e3",
    "-1",
    " 1",
    "1\n",
    "eip155:1",
    "xrpl:0",
    "base",
    "solana",
    "upto",
    "exact",
    "permit2",
    "erc7710",
    "x",
    "1" * 32,
    "é",
    2.0,
    [EVM],
    [None],
    {"name": "a"},
    {"url": 3},
    {"feePayer": "1" * 32},
    {"feePayer": "z" * 44},
    {"paymentFlow": ""},
    {"paymentFlow": "eager"},
    {"assetTransferMethod": "permit2"},
    {"assetTransferMethod": "x"},
    10**400,
]


def paths(v: Any, at: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    inner = v.items() if isinstance(v, dict) else enumerate(v) if isinstance(v, list) else ()
    return ([at] if at else []) + [p for k, x in inner for p in paths(x, (*at, k))]


def made_up_answers(n: int) -> list[tuple[int, list[list[str]], bytes]]:
    """The same every time: sound answers with up to three members taken out or given another value, in a header or a body."""
    rnd = random.Random(397)
    out: list[tuple[int, list[list[str]], bytes]] = []
    while len(out) < n:
        doc = copy.deepcopy(rnd.choice([V2, V2, V2, UPTO, V1]))
        for _ in range(rnd.choice([0, 1, 1, 1, 2, 3])):
            if not (where := paths(doc)):
                break
            *way, last = rnd.choice(where)
            at: Any = doc
            for k in way:
                at = at[k]
            if rnd.random() < 0.3:
                del at[last]
            else:
                at[last] = copy.deepcopy(rnd.choice(VALUES))
        raw = json.dumps(doc, ensure_ascii=rnd.random() < 0.5).encode()
        status = rnd.choice([402] * 9 + [200, 301, 404, 503])
        headers, body = [["Content-Type", "application/json"]], b"{}"
        if rnd.random() < 0.7:
            value = (base64.b64encode if rnd.random() < 0.8 else base64.urlsafe_b64encode)(raw).decode()
            r = rnd.random()
            value = (
                value.rstrip("=")
                if r < 0.1
                else value[: len(value) // 2]
                if r < 0.15
                else base64.b64encode(raw + b" " * rnd.choice([5000, 7000, 14000])).decode()
                if r < 0.2
                else rnd.choice(["", "bnVsbA==", "W10="])
                if r < 0.25
                else value
            )
            headers.append([rnd.choice(["PAYMENT-REQUIRED", "payment-required"]), value])
        else:
            body = rnd.choice([raw, raw, raw, b"", b"[]", raw[:-3]])
        out.append((status, headers, body))
    return out


def entry(a: tuple[int, list[list[str]], bytes]) -> dict[str, Any]:
    return {"status": a[0], "headers": a[1], "body": a[2].decode("utf-8", "replace"), "body_bytes_read": len(a[2])}


def both_mistakes_of_2_0_0() -> list[tuple[int, list[list[str]], bytes]]:
    """What release 2.0.0's Python side passed and the verifier fails (XC-425), in a header and in a V1 body: asked every time
    and not left to chance."""
    out: list[tuple[int, list[list[str]], bytes]] = []
    for doc, header in ((V2, True), (UPTO, True), (V1, True), (V1, False)):
        text = json.dumps(doc)
        words = [f'{text[:-1]}, "more": {w}}}' for w in ("Infinity", "-Infinity", "NaN")]
        for raw in (json.dumps({**doc, "x402Version": True}), *words):
            sent = [["PAYMENT-REQUIRED", base64.b64encode(raw.encode()).decode()]] if header else []
            out.append((402, sent, b"{}" if header else raw.encode()))
    return out


def suite_grades(a: tuple[int, list[list[str]], bytes]) -> dict[str, str]:
    rows = H.check_402({"status": a[0], "headers": {k.lower(): v for k, v in a[1]}, "body": a[2]})
    return {r["check"].split(" ")[0]: str(r.get("status") or ("pass" if r["pass"] else "fail")) for r in rows}


if __name__ == "__main__":
    unittest.main()
