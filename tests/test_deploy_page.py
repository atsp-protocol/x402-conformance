"""XC-361: the Volume part of deploy/cloudflare/DEPLOY.md says what the code does under load. Every number in it is a
constant of the code, each way a caller is refused is named, and it cannot say that nobody is refused while the code
refuses. The sources are read, not run: a constant that moved to another name or file fails here, never skips."""
from __future__ import annotations

import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FRONT = "deploy/cloudflare/mcp-container/src/front.mjs"
ROUTE = "deploy/cloudflare/mcp-container/src/route.mjs"
LIMITS = "deploy/cloudflare/mcp-container/src/limits.mjs"
CONFIG = "deploy/cloudflare/mcp-container/wrangler.jsonc"
EDGE = "deploy/cloudflare/edge-cache.js"
QUEUE = "ts/mcp/src/queue.ts"
HTTP = "ts/mcp/src/http.ts"
PAID = "ts/mcp/src/paid.ts"
CHECK = "ts/mcp/src/check-http.ts"
REFUSAL = "ts/mcp/src/refusal.ts"
CHARGE = "ts/mcp/src/charge.ts"

# What the page says, with N for its number, and the constant behind it: (file, pattern, divisor).
NUMBERS = (
    (r"a Range answer is kept for N s", EDGE, r"RANGE_TTL_S = (\d+);", 1),
    (r"a cached answer of the MCP host for N s", EDGE, r"MCP_TTL_S = (\d+);", 1),
    (r"over up to N containers", FRONT, r"POOL = (\d+);", 1),
    (r"over up to N containers", CONFIG, r'"max_instances": (\d+)', 1),
    (r"one more for every N in progress", FRONT, r"PER_INSTANCE = (\d+);", 1),
    (r"In each container N checks of a URL", QUEUE, r"X402_FULL_RUN_CONCURRENCY, (\d+)\)", 1),
    (r"at most N of them against one target host", QUEUE, r"TARGET_CAP = (\d+);", 1),
    (r"in arrival order, N s at the longest", QUEUE, r"X402_FULL_RUN_MAX_WAIT_MS, ([\d_]+)\)", 1000),
    (r"A check that waited N s for its turn is not run", QUEUE, r"X402_FULL_RUN_MAX_WAIT_MS, ([\d_]+)\)", 1000),
    (r"One client past N requests a minute", HTTP, r"MAX_PER_WINDOW = (\d+);", 1),
    (r"One client past N requests a minute", LIMITS, r"export const MAX_PER_WINDOW = (\d+);", 1),
    (r"everybody past N requests a minute to the whole service", LIMITS, r"SERVICE_MAX_PER_WINDOW = ([\d_]+);", 1),
    (r"its network, the first N bits", LIMITS, r"the first (\d+) bits, however it is written", 1),
    (r"does not answer within N s", ROUTE, r"COUNT_TIMEOUT_MS = ([\d_]+);", 1000),
    (r"does not start within N s", FRONT, r"START_TIMEOUT_MS = ([\d_]+);", 1000),
    (r"has not answered after N s", FRONT, r"ANSWER_TIMEOUT_MS = ([\d_]+);", 1000),
    (r"\(a run waited N s or more\)", QUEUE, r"SLOW_WAIT_MS = ([\d_]+);", 1000),
)
# Each way a caller is refused: the words that name it, and the code that does it.
REFUSALS = {
    "a check that waited too long": (
        (r"\*\*Busy\.\*\*", r"`/check` and `/full-run` answer `503` with `Retry-After`", r"an error that says `busy`",
         r"told that it was not charged"),
        ((QUEUE, r"new BusyError\(`busy: "),
         (CHECK, r"e instanceof BusyError\) \{ sendRefusal\(res, refusal\(BUSY, .*retryAfterS: RETRY_AFTER_S"),
         (PAID, r"status: busy\(e\) \? BUSY : 400, retryAfterS: busy\(e\) \? BUSY_AGAIN_S"),
         (PAID, r"refusal\(BUSY, \{ error: end\.error, notDone: notDone\(end\.fields\.state\), retryAfterS: "),
         (PAID, r"error: `not charged: "), (REFUSAL, r"BUSY = 503;"),
         (REFUSAL, r"\"retry-after\": String\(f\.retry_after_s\)"))),
    "a paid run that waited and is not done in time": (
        (r"not done within its whole time", r"`504`, not charged"),
        ((CHARGE, r"status: 504, error: words\.late"), (CHARGE, r"late: \"not charged: "))),
    "a client past the limit": (
        (r"\*\*Too many requests\.\*\*", r"answered `429` with `Retry-After`"),
        ((HTTP, r"sendRefusal\(res, refusal\(LIMITED, "), (HTTP, r"retryAfterS: 60 \}"), (REFUSAL, r"LIMITED = 429;"))),
    "a client or a service past the limit, in the front": (
        (r"everybody past \d+ requests a minute to the whole service", r"a limited one reaches no container"),
        ((ROUTE, r"return refusal\(429, "), (ROUTE, r"retryAfterS: told\.retry_after_s"),
         (LIMITS, r"return refused\(\"service\", all\)"))),
    "a container that does not start or answer": (
        (r"\*\*No container\.\*\*", r"is answered `503` with `Retry-After`"),
        ((FRONT, r"refusal\(503, \{ error: message, id, retryAfterS: RETRY_AFTER_S"),
         (FRONT, r"\"retry-after\": String\(retryAfterS\)"),
         (FRONT, r"the MCP container did not start in time"), (FRONT, r"answerTimeoutMs,"))),
}
# A sentence that promises that nobody is refused, in the words the page had and in others.
NOBODY = re.compile(r"\b(no|never a) (caller|client|request|one|agent)\b[^.:;]{0,40}"
                    r"\b(is|are|was|be)( ever)? (refused|limited|turned away)"
                    r"|\bnobody is (refused|limited)|\b(callers|requests) are never (refused|limited)", re.I)
OLD = "Volume (XC-313). No caller is refused for volume: fixed answers come from the edge, bursts wait in the queue."


def read(rel: str) -> str:
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def volume(page: str) -> str:
    """The Volume part, from its first word to the paragraph on sign-in, on one line."""
    m = re.search(r"^Volume \(.*?(?=^Sign-in \()", page, re.S | re.M)
    if not m:
        raise AssertionError("DEPLOY.md has no Volume part before the paragraph on sign-in")
    return " ".join(m.group(0).split())


def constant(rel: str, pattern: str, divisor: int) -> int:
    found = re.findall(pattern, read(rel))
    if len(found) != 1:
        raise AssertionError(f"{rel}: {pattern} is there {len(found)} times, not once")
    value = int(found[0].replace("_", ""))
    if value % divisor:
        raise AssertionError(f"{rel}: {value} is no whole number of the page's unit")
    return value // divisor


def wrong_numbers(text: str) -> list[str]:
    """Each number of the page that is not the code's, and each number that no constant stands behind."""
    bad, rest = [], text
    for says, rel, pattern, divisor in NUMBERS:
        want = constant(rel, pattern, divisor)
        m = re.search(says.replace("N", r"(\d+)", 1), text)
        if not m:
            bad.append(f"the page does not say: {says}")
        elif int(m.group(1)) != want:
            bad.append(f"{m.group(0)!r}, but {rel} has {want}")
        else:
            rest = rest.replace(m.group(0), "")
    rest = re.sub(r"XC-\d+|`[^`]*`|https?://\S+", "", rest)   # task names, codes and names of settings
    return bad + [f"a number with no constant behind it: {n}" for n in re.findall(r"\d+", rest)]


def unnamed_refusals(text: str) -> list[str]:
    """Each refusal the code holds and the page does not name. A refusal the code no longer holds fails too."""
    bad = []
    for name, (words, code) in REFUSALS.items():
        for rel, pattern in code:
            if not re.search(pattern, read(rel)):
                raise AssertionError(f"{rel} no longer refuses {name} by {pattern}: the page and this test follow the code")
        bad += [f"{name}: the page does not say {w}" for w in words if not re.search(w, text)]
    return bad


class DeployPage(unittest.TestCase):
    def test_every_number_on_the_page_is_the_codes(self) -> None:
        text = volume(read("deploy/cloudflare/DEPLOY.md"))
        self.assertEqual(wrong_numbers(text), [])
        # the check itself catches one changed number, and one nobody can place
        for m in re.finditer(r"\d+(?= (s|containers|in progress|checks|of them|requests)\b)", text):
            changed = text[:m.start()] + str(int(m.group(0)) + 1) + text[m.end():]
            with self.subTest(changed=text[m.start() - 20:m.end() + 12]):
                self.assertTrue(wrong_numbers(changed))
        self.assertTrue(wrong_numbers(text + " At most 77 callers wait."))

    def test_the_page_names_each_way_a_caller_is_refused(self) -> None:
        text = volume(read("deploy/cloudflare/DEPLOY.md"))
        self.assertEqual(unnamed_refusals(text), [])
        for name, (words, _code) in REFUSALS.items():
            with self.subTest(left_out=name):
                self.assertTrue(unnamed_refusals(re.sub(words[0], "", text)))

    def test_the_sentence_that_nobody_is_refused_fails(self) -> None:
        self.assertIsNone(NOBODY.search(volume(read("deploy/cloudflare/DEPLOY.md"))))
        for sentence in (OLD, "Nobody is refused.", "No request is ever refused for being one of many.",
                         "Callers are never limited."):
            with self.subTest(sentence=sentence):
                self.assertIsNotNone(NOBODY.search(sentence))


if __name__ == "__main__":
    unittest.main()
