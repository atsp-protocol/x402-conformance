"""XC-366: the pages say what the suite never pays with, and name the one command that pays test funds."""
from __future__ import annotations

import ast
import contextlib
import io
import json
import re
import unittest
from collections.abc import Iterator
from pathlib import Path

from x402conf import cli

ROOT = Path(__file__).resolve().parent.parent
COMMAND = "x402conf devnet"
# History, the signed contract's own words and what is made from them are not held to today's wording.
LEFT_OUT = {"CHANGELOG.md", "docs/RELEASES.md", "docs/VV.md", "docs/INTERDEPENDENCY.md", "docs/TRACEABILITY.md"}
PAGES = ("*.md", "docs/*.md", "docs/site/*.html", "skills/**/*.md", "ts/README.md", "ts/mcp/README.md", "ts/mcp/src/paid.ts",
         "action.yml", ".github/workflows/conformance.yml", "agent/adopt.json")
SUITE = re.compile(r"\b(the|this) (whole |entire )?suite( itself)?\b(?!'s)", re.I)
NEVER = re.compile(r"\b(never|does not|doesn't|won't|will not) (\w+ (a |any )?(real )?(payment|key)s?,? "
                   r"(and|or) (never )?)?(ever )?(pay|pays)\b"
                   r"|\bpays (nothing|nobody|no one)\b", re.I)
LIMIT = re.compile(r"real (money|funds)|mainnet|test funds", re.I)
CHAIN = re.compile(r"createSolanaRpc|sendTransaction|sendRawTransaction|sendAndConfirm|createWalletClient|createPublicClient|"
                   r"JsonRpcProvider|api\.(devnet|testnet|mainnet-beta)\.solana\.com|sepolia\.base\.org|getGenesisHash|"
                   r"eth_sendRaw")
# The generated list of the words that a shared case may hold: it names such calls and makes none. It stands once in each of
# two files, where tools/corpus_build.py --check holds it to the words; anywhere else such marks hide nothing.
WORD_LIST = re.compile(r"(?:#|//) XC-445, written by .*?(?:#|//) XC-445 end", re.S)
WORD_FILES = ("src/x402conf/cli.py", "ts/src/corpus.ts")


def reaches_a_chain(rel: str, text: str) -> bool:
    return bool(CHAIN.search(WORD_LIST.sub("", text, count=1) if rel in WORD_FILES else text))


def pages() -> Iterator[tuple[str, str]]:
    for pattern in PAGES:
        for p in sorted(ROOT.glob(pattern)):
            rel = p.relative_to(ROOT).as_posix()
            if rel not in LEFT_OUT:
                yield rel, p.read_text(encoding="utf-8")


def unlimited(text: str) -> list[str]:
    """Sentences that say of the whole suite, without a limit, that it never pays. 'It' right after such a subject counts."""
    text = re.sub(r"<[^>\n]+>|^\s*(//|#+|>|\*)\s?", " ", text.replace("\\n", "\n"), flags=re.M)
    out = []
    for block in re.split(r"\n\s*\n|\n\s*[-|] |\",?\n", text):
        about_suite = False
        for sentence in re.split(r"(?<=[.!?])\s+", " ".join(block.split())):
            here = SUITE.search(sentence)
            about_suite = bool(here) or (about_suite and sentence.startswith("It "))
            if about_suite and NEVER.search(sentence, here.end() if here else 0) and not LIMIT.search(sentence):
                out.append(sentence)
    return out


class NeverPays(unittest.TestCase):
    def test_no_page_says_without_a_limit_that_the_whole_suite_never_pays(self) -> None:
        found = {rel: s for rel, text in pages() if (s := unlimited(text))}
        self.assertEqual(found, {})
        rules = json.loads((ROOT / "agent" / "adopt.json").read_text(encoding="utf-8"))["stop_rules"]
        self.assertTrue(any(r.startswith("Never send a payment or a signed payment to a host off loopback:") for r in rules),
                        "the rule itself stays as strict as it was")
        for rel in ("README.md", "docs/GUIDE.md", "docs/ROADMAP.md", "agent/adopt.json"):
            self.assertIn(COMMAND, " ".join((ROOT / rel).read_text(encoding="utf-8").split()), rel)

    def test_a_planted_sentence_without_the_limit_fails(self) -> None:
        for bad in ("The suite holds no keys of yours and never pays. Its probes sign.",
                    "The suite never signs a real payment and never pays.",
                    "Never send a payment off loopback: the suite never pays.",
                    "The suite itself still never pays anyone.", "This suite does not pay.",
                    "The suite reads one answer. It never pays."):
            self.assertEqual(len(unlimited(bad)), 1, bad)
        for good in ("The suite never pays with real money.", "The suite never pays or signs on mainnet.",
                     "Resource mode never pays.", "The Action runs the suite's unpaid checks. It never pays.",
                     "The hosted check never pays or signs."):
            self.assertEqual(unlimited(good), [], good)

    def test_the_command_the_pages_name_is_the_only_one_that_pays_funds_on_a_chain(self) -> None:
        reach = {p.relative_to(ROOT).as_posix() for d in ("src/x402conf", "ts/src", "ts/mcp/src") for p in (ROOT / d).rglob("*")
                 if p.suffix in (".py", ".ts", ".mjs", ".js") and "node_modules" not in p.parts
                 and reaches_a_chain(p.relative_to(ROOT).as_posix(), p.read_text(encoding="utf-8"))}
        self.assertTrue(reach, "the pattern finds the code that does reach a chain")
        # XC-457: the stand-ins for a chain answer these calls themselves on loopback; they hold nothing that could pass one on
        stand_in, solana = "src/x402conf/chain_double.py", "src/x402conf/svm_double.py"
        self.assertEqual({r for r in reach if not r.startswith("src/x402conf/devnet/")}, {stand_in, solana})
        text = (ROOT / solana).read_text(encoding="utf-8")   # it has no server of its own: it answers through the other one
        took = {(n.module or "." * n.level if isinstance(n, ast.ImportFrom) else "", a.name)
                for n in ast.walk(ast.parse(text)) if isinstance(n, ast.Import | ast.ImportFrom) for a in n.names}
        self.assertEqual({m for m, name in took if m not in ("", "chain_double")}, {"__future__", "typing", "."})
        self.assertEqual({name for m, name in took if m in ("", ".")}, {"base64", "hashlib", "struct", "time", "svm"})
        self.assertNotRegex(text, r"urlopen|HTTPS?Connection|create_connection|socket|subprocess|__import__|https?://")
        text = (ROOT / stand_in).read_text(encoding="utf-8")
        took = {(n.module or "." * n.level if isinstance(n, ast.ImportFrom) else "", a.name)
                for n in ast.walk(ast.parse(text)) if isinstance(n, ast.Import | ast.ImportFrom) for a in n.names}
        self.assertEqual(took, {("", "json"), ("", "threading"), ("", "time"), ("__future__", "annotations"), ("typing", "Any"),
                                ("http.server", "BaseHTTPRequestHandler"), ("http.server", "ThreadingHTTPServer"),
                                (".", "eip712")}, "nothing that can send, and of the suite only what hashes")
        self.assertNotRegex(text, r"urlopen|HTTPS?Connection|create_connection|socket|subprocess|__import__|https://(?!eips)")
        self.assertRegex(text, r'ThreadingHTTPServer\(\("127\.0\.0\.1", ')
        used = [p.name for p in (ROOT / "src" / "x402conf").glob("*.py")
                if re.search(r"^\s*(from|import) (x402conf)?\.devnet", p.read_text(encoding="utf-8"), re.M)]
        self.assertEqual(used, ["cli.py"], "one door leads to it")
        text = (ROOT / "src" / "x402conf" / "cli.py").read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r"from \.devnet import", text)), 1)
        self.assertRegex(text, r'if args\[:1\] == \["devnet"\]:\n\s+from \.devnet import runner')
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as end:
            cli.main(["devnet", "--help"])
        self.assertEqual(end.exception.code, 0)
        self.assertIn("--facilitator", out.getvalue())

    def test_the_word_lists_marks_hide_a_call_nowhere_else(self) -> None:
        block = "# XC-445, written by a tool\nsendTransaction\n# XC-445 end\n"
        self.assertFalse(reaches_a_chain(WORD_FILES[0], block))
        for rel, text in ((WORD_FILES[0], block * 2), (WORD_FILES[0], block + "sendTransaction()"),
                          ("src/x402conf/pacing.py", block)):
            self.assertTrue(reaches_a_chain(rel, text), (rel, text))

    def test_the_action_and_the_reusable_workflow_never_run_that_command(self) -> None:
        runs = re.compile(r"x402conf(\.cli)?[\"']?\s+devnet\b|x402conf\.devnet|devnet[./]runner")
        for rel in ("action.yml", ".github/workflows/conformance.yml"):
            self.assertNotRegex((ROOT / rel).read_text(encoding="utf-8"), runs, rel)
        for planted in ("python3 -m x402conf devnet --faults", "x402conf devnet", "python3 -m x402conf.devnet.runner"):
            self.assertRegex(planted, runs)


if __name__ == "__main__":
    unittest.main()
