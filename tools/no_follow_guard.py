#!/usr/bin/env python3
"""no_follow_guard: no live request in ts/src follows a redirect (XC-156).

    python3 tools/no_follow_guard.py <dir>     check every .ts file under <dir> (ts/src)
    python3 tools/no_follow_guard.py --plant   self-test on a copy of ts/src/probe.ts

Exit 0 when every site is clean, 1 naming each bad site as file:line, 2 on a usage error.

fetch follows a 3xx inside the call unless it is told not to: the follow-up is not counted, not spaced, not recorded,
can go to another origin, and for a paid probe it carries PAYMENT-SIGNATURE there. So, in ts/src:
  - a call written fetch(...) must pass redirect: "manual" in its arguments (ts/src/nofollow.ts's fetchNoFollow does);
  - fetch used as a value (a default parameter, `opts.fetch ?? fetch`, an argument, an object shorthand `{ fetch }`)
    is refused, because the call it reaches cannot be checked here; use fetchNoFollow as the value instead.
    `globalThis.fetch`, `window.fetch` and `self.fetch` are the same global. `typeof fetch` and a property named fetch
    (`fetch: f`, `fetch?: ...`, `opts.fetch`) are not uses of the global;
  - exempt, with the reason: ts/src/mock-server.ts (our own loopback servers); ts/src/facilitator-hook.ts, which runs inside
    the shop under test and hands on the shop's own requests with the shop's own redirect setting: no request of ours goes
    through it, and with another setting the probe would test another shop. It leaks no payment by a redirect: a request with
    a payment header, or to /verify or /settle of any other address, is held back; those of the named service go to the
    stand-in on this machine; what is left are plain reads without one. And the body of the function answers()
    in ts/src/cli.ts (the readiness poll of our own server on 127.0.0.1). Only that function: a new fetch elsewhere in
    cli.ts is still checked.
Comments, strings and regular-expression literals are masked before matching, so a fetch( in a comment is not a site.

--plant checks the guard itself: a clean copy of probe.ts must pass, and the same copy with one added fetch( that has
no redirect option, then the global fetch added as a default value, as an object shorthand and as a globalThis.fetch(
call, must each be rejected, naming that line.
And a file that has only the name of an exempt one must be rejected. It exits 0 only when every one holds.
"""
from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXEMPT_FILES = {os.path.join("ts", "src", f) for f in ("mock-server.ts", "facilitator-hook.ts")}   # and no namesake
EXEMPT_FUNCTIONS = {"cli.ts": ["answers"]}
MANUAL = re.compile(r"""redirect\s*:\s*["'`]manual["'`]""")
# the global fetch: bare, or reached through globalThis, window or self (a property named fetch elsewhere is not it)
CALL_OR_VALUE = re.compile(r"(?:(?<![\w$.])|(?<=\bglobalThis\.)|(?<=\bwindow\.)|(?<=\bself\.))fetch(?![\w$])")
REGEX_BEFORE = set("(,=:[!&|?{};+-*%<>~^")


def mask(src: str) -> str:
    """The source with comments, strings, template literals and regex literals replaced by spaces (newlines kept), so
    offsets and line numbers stay the same."""
    out = list(src)
    i, n = 0, len(src)
    last = ""  # the last significant code character, to tell a regex literal from a division

    def blank(a: int, b: int) -> None:
        for k in range(a, min(b, n)):
            if out[k] != "\n":
                out[k] = " "

    while i < n:
        c = src[i]
        if src.startswith("//", i):
            j = src.find("\n", i)
            j = n if j < 0 else j
            blank(i, j)
            i = j
            continue
        if src.startswith("/*", i):
            j = src.find("*/", i + 2)
            j = n if j < 0 else j + 2
            blank(i, j)
            i = j
            continue
        if c in "\"'`":
            j = i + 1
            while j < n and src[j] != c:
                j += 2 if src[j] == "\\" else 1
            blank(i, j + 1)
            i = j + 1
            last = "x"
            continue
        if c == "/" and (last == "" or last in REGEX_BEFORE or src[max(0, i - 6):i].rstrip().endswith("return")):
            j, cls = i + 1, False
            while j < n and src[j] != "\n":
                if src[j] == "\\":
                    j += 2
                    continue
                if src[j] == "[":
                    cls = True
                elif src[j] == "]":
                    cls = False
                elif src[j] == "/" and not cls:
                    break
                j += 1
            if j < n and src[j] == "/":
                blank(i, j + 1)
                i = j + 1
                last = "x"
                continue
        if not c.isspace():
            last = c
        i += 1
    return "".join(out)


def close_of(masked: str, open_at: int, o: str = "(", c: str = ")") -> int:
    depth = 0
    for k in range(open_at, len(masked)):
        if masked[k] == o:
            depth += 1
        elif masked[k] == c:
            depth -= 1
            if depth == 0:
                return k
    return len(masked)


def exempt_spans(name: str, masked: str) -> list[tuple[int, int]]:
    spans = []
    for fn in EXEMPT_FUNCTIONS.get(name, []):
        m = re.search(r"\bfunction\s+" + re.escape(fn) + r"\s*\(", masked)
        if not m:
            continue
        body = masked.find("{", close_of(masked, m.end() - 1))
        spans.append((m.start(), close_of(masked, body, "{", "}")))
    return spans


def check_file(path: str, shown: str | None = None) -> list[str]:
    name = os.path.basename(path)
    if os.path.relpath(os.path.realpath(path), os.path.realpath(ROOT)) in EXEMPT_FILES:
        return []
    src = open(path, encoding="utf-8").read()
    masked = mask(src)
    spans = exempt_spans(name, masked)
    bad = []
    for m in CALL_OR_VALUE.finditer(masked):
        at = m.start()
        if any(a <= at < b for a, b in spans):
            continue
        line = masked.count("\n", 0, at) + 1
        where = f"{shown or path}:{line}"
        rest = masked[m.end():]
        stripped = rest.lstrip()
        if stripped.startswith("("):
            open_at = m.end() + (len(rest) - len(stripped))
            args = src[open_at:close_of(masked, open_at) + 1]
            if not MANUAL.search(args):
                bad.append(f"{where}: fetch( without redirect: \"manual\" (use fetchNoFollow from nofollow.ts)")
            continue
        before = masked[:at].rstrip()
        if before.endswith("typeof"):
            continue  # a type, not a use
        if re.match(r"\s*\??\s*:", rest) and not re.search(r"[?:]\s*$", before[-1:] or ""):
            continue  # a property named fetch: `fetch: f`, `fetch?: typeof fetch`
        bad.append(f"{where}: the global fetch used as a value (its calls cannot be checked here; use fetchNoFollow)")
    return bad


def check_dir(d: str) -> list[str]:
    bad = []
    for base, _dirs, files in os.walk(d):
        for f in sorted(files):
            if f.endswith(".ts") and not f.endswith(".d.ts"):
                p = os.path.join(base, f)
                bad += check_file(p, os.path.relpath(p, ROOT))
    return bad


def plant() -> int:
    src = os.path.join(ROOT, "ts", "src", "probe.ts")
    tmp = tempfile.mkdtemp(prefix="no-follow-plant-")
    try:
        copy = os.path.join(tmp, "probe.ts")
        shutil.copyfile(src, copy)
        clean = check_file(copy, "probe.ts (clean copy)")
        if clean:
            print("no_follow_guard --plant: FAIL, the clean copy is rejected:", *clean, sep="\n  ")
            return 1
        plants = {
            "a call": "export async function planted(url: string) {\n  return fetch(url, { method: \"GET\" });\n}\n",
            "a value": "export const plantedDefault = (o: { fetch?: typeof fetch }) => o.fetch ?? fetch;\n",
            "a shorthand": "export const plantedOptions = () => ({ fetch });\n",
            "a globalThis call": "export const plantedGlobal = (u: string) => globalThis.fetch(u);\n",
        }
        for what, code in plants.items():
            shutil.copyfile(src, copy)
            body = open(copy, encoding="utf-8").read()
            line = body.count("\n") + 2 + (1 if what == "a call" else 0)
            with open(copy, "a", encoding="utf-8") as f:
                f.write("\n" + code)
            got = check_file(copy, "probe.ts (planted)")
            hit = [b for b in got if b.startswith(f"probe.ts (planted):{line}:")]
            if not hit or len(got) != 1:
                print(f"no_follow_guard --plant: FAIL, the planted fetch ({what}) at line {line} was not rejected alone:",
                      *(got or ["(nothing rejected)"]), sep="\n  ")
                return 1
            print(f"no_follow_guard --plant: the planted fetch ({what}) at line {line} is rejected: {hit[0]}")
        shutil.copyfile(os.path.join(ROOT, "ts", "src", "facilitator-hook.ts"), os.path.join(tmp, "facilitator-hook.ts"))
        if not check_file(os.path.join(tmp, "facilitator-hook.ts"), "facilitator-hook.ts (elsewhere)"):
            print("no_follow_guard --plant: FAIL, a file with the name of an exempt one passes in another folder")
            return 1
        print("no_follow_guard --plant: ok, the clean copy passes and each planted fetch is rejected")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main(argv: list[str]) -> int:
    if argv == ["--plant"]:
        return plant()
    if len(argv) != 1 or not os.path.isdir(argv[0]):
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    bad = check_dir(argv[0])
    for b in bad:
        print(b)
    print(f"no_follow_guard: {'FAIL, ' + str(len(bad)) + ' site(s)' if bad else 'ok'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
