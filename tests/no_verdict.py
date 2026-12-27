"""Every place in both languages that gives a result without a verdict, with the reason it gives there: read from the source,
for tests/test_applies.py, which holds each against corpus/no-verdict.json."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parent.parent
SIDES = ("not_applicable", "unsupported")
# These read results that others made, or say what the words are; they give none.
NODE_READERS = {"compare.ts", "known-faults-data.ts",
                "corpus.ts", "catalog.ts", "report.ts", "verdict.ts", "buyer-facts.ts", "evidence.ts", "stamp.ts"}
PYTHON_READERS = {"compare.py", "one_shape.py", "cli.py", "buyer_facts.py",
                  "evidence.py", "safety_index.py", "verdict.py", "pytest_plugin.py", "tiers.py"}
# A function that puts the word on what its caller says: the reasons stand at its calls.
WRAPPERS = {"unsupported": "unsupported", "ungraded": "unsupported", "none": "unsupported", "cannot": "unsupported",
            "no": "unsupported", "all": "unsupported", "na": "not_applicable"}
ONLY_IN = {"none": "own-terms.ts", "cannot": "client-price.ts", "no": "refused-order.ts", "all": "told-plainly.ts",
           "na": "client-redirect.ts", "ungraded": "seller-told.ts"}
READS = re.compile(r'[=!]==?\s*"(?:unsupported|not_applicable)"|\[[^\]]*"(?:unsupported|not_applicable)"[^\]]*\]\.includes'
                   r'|\b(?:not )?in \([^)]*"(?:unsupported|not_applicable)"|"pass" \| |\bnew Set')
KEY = re.compile(r'\b(?:reason|error|note|outcome|why)"?\s*[:=]\s*|\b(?:cannot|no)\((?=["`])')


class Place(NamedTuple):
    file: str
    line: int
    side: str
    text: str


def blank(m: re.Match[str]) -> str:
    return re.sub(r"[^\n]", " ", m.group(0))


def statement(s: str, at: int, node: bool) -> str:
    """From the start of its line to the end of the statement; the pieces of one text joined."""
    depth, quote, i = 0, "", at
    while i < len(s):
        c = s[i]
        if quote:
            if c == "\\":
                i += 1
            elif c == quote:
                quote = ""
        elif c in "\"`" or (c == "'" and not s[i - 1].isalpha()):
            quote = c
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        elif depth <= 0 and c == (";" if node else "\n"):
            break
        i += 1
    text = re.sub(r'"\s*\+\s*"|"\s*\n\s*f?"|`\s*\+\s*`|"\s*\+\s*`|`\s*\+\s*"', "", s[at:i])
    return re.sub(r"\s+", " ", text).strip()


def places() -> Iterator[Place]:
    for folder, end, readers in (("ts/src", ".ts", NODE_READERS), ("src/x402conf", ".py", PYTHON_READERS)):
        node = end == ".ts"
        for f in sorted((ROOT / folder).glob("*" + end)):
            if f.name in readers:
                continue
            s = f.read_text("utf-8")
            if node:
                s = re.sub(r"(?m)(?:^|(?<=\s))//.*$", blank, re.sub(r"/\*.*?\*/", blank, s, flags=re.S))
            else:
                s = re.sub(r"(?m)(?:^|(?<=\s))#.*$", blank, re.sub(r'""".*?"""', blank, s, flags=re.S))
            words = [(m.start(), m.group(1)) for m in re.finditer(r'"(unsupported|not_applicable)"', s)]
            for name, side in WRAPPERS.items():
                if node and ONLY_IN.get(name, f.name) == f.name:
                    words += [(m.start(), side) for m in re.finditer(rf"\b{name}\((?!s\)|ids:|detail:|check:|reason:)", s)]
            for at, side in sorted(words):
                start = s.rfind("\n", 0, at) + 1
                line = s[start:s.find("\n", start)]
                if READS.search(line) and not KEY.search(line):
                    continue
                yield Place(f.name, s.count("\n", 0, at) + 1, side, statement(s, start, node))


def reasons(text: str) -> list[str]:
    """The texts that stand behind reason, error, note, outcome or why in it, a choice between two as both of them."""
    out: list[str] = []
    for m in KEY.finditer(text):
        rest = text[m.end():]
        while True:
            t = re.match(r'(?:[^"`,{}]*?\?\s*)?(["`])((?:\\.|(?!\1)[^\\\n])*)\1\s*(:?)\s*', rest)
            if not t:
                break
            out.append(t.group(2))
            if not t.group(3):
                break
            rest = rest[t.end():]
    return out
