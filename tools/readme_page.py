#!/usr/bin/env python3
"""The head of README.md and its three pictures (XC-530).

    python3 tools/readme_page.py --write [--root DIR]   puts the head, the line for machines and the three pictures into
                                                        README.md, and draws the pictures
    python3 tools/readme_page.py --check [--root DIR]   exit 1 when README.md or a picture is not what --write makes

Everything from "Open conformance and safety checks" down stays word for word; run twice, it changes nothing. The badges and the
line below them are taken from the page as it stands, so another tool may still change them; the badges share one line, because
the page has a limit of 120 (XC-292).
Two of the pictures are drawn from two recorded runs of the demo, evidence/readme-demo/: a verdict, the count and the exit code
in them come from there and are never typed. The third shows who does what when an agent adds the suite. They stand on the
site at fixed addresses, since the same text is the page on PyPI.
No script and no outside font in them; nothing moves for a reader who asks for reduced motion."""
from __future__ import annotations

import argparse
import html
import math
import os
import re
import sys

REPO = "https://github.com/atsp-protocol/x402-conformance/blob/main/"
SITE = "https://atsp-protocol.github.io/x402-conformance/"
PICTURES = "docs/site/readme"
RUNS = {"bug": "evidence/readme-demo/demo-with-the-bug.txt", "sound": "evidence/readme-demo/demo-without-it.txt"}
BODY = "Open conformance and safety checks"
FAMILIES, AGENTS = "## What it checks\n", "## For agents\n"   # a picture stands right under each: the page has a limit of lines
MONO = "ui-monospace,SFMono-Regular,Menlo,Consolas,'DejaVu Sans Mono',monospace"
SANS = "-apple-system,BlinkMacSystemFont,'Segoe UI','Noto Sans',Helvetica,Arial,sans-serif"
# One set of colours for all three pictures: paper, its edge, black, grey, the red of a fault and the green of its mend.
PAPER, EDGE, INK, GREY, RED, GREEN = "#f7f5f0", "#ddd8cc", "#1b1c1e", "#77756d", "#d24a3a", "#1f7a4d"
# What each of the demo's checks looks at, in words that fit a receipt.
WORDS = {"R0": "asks for payment", "R1": "serves when paid", "R2": "same payment again", "R3": "payment never answers",
         "R4": "error page 502", "R5": "error 503, says yes", "R6": "answer isn't JSON", "R7": "answer cut in half",
         "R8": "payment still pending", "R9": "payment invalid", "R10": "sends a receipt"}

# What the two big pictures say in turn: a fault in two short sentences, and the check that finds it. The two never share one.
SAYS = {"402": (("R2", "One payment.", "Two deliveries."), ("R9", "The payment failed.", "The goods went out."),
                ("R7", "Half an answer.", "A whole delivery."), ("R17", "One buyer paid.", "The cache served everyone."),
                ("R8", "Still pending.", "Already delivered."), ("R14", "The server crashed.", "The payment was forgotten.")),
        "receipt": (("R11", "Paid for the small one.", "Got the big one."),
                    ("C13", "The answer got lost.", "The buyer paid again."), ("C11", "One order.", "Three payments."),
                    ("F24", "The payment was forged.", "The answer was yes."),
                    ("C2", "The agent had a limit.", "It paid more."), ("R4", "Error 502.", "Delivered anyway."))}


class Run:
    """One recorded run of the demo: its checks in order, the version that ran and the exit code."""

    def __init__(self, text: str) -> None:
        self.rows = re.findall(r"^  (pass|FAIL)  (R\d+) ", text, re.M)
        version = re.match(r"x402conf-svm (\d+\.\d+\.\d+) demo: ", text)
        code = re.search(r"^exit code (\d+)$", text, re.M)
        if version is None or code is None or [c for _, c in self.rows] != list(WORDS):
            raise ValueError("a recorded run lacks its first line, one of the demo's checks or its exit code")
        self.version, self.code = version[1], int(code[1])
        fault = re.search(r"\(fault: (\w+)\)", text)
        self.fault = fault[1] if fault else "none"
        self.passed = sum(s == "pass" for s, _ in self.rows)


def text(x: float, y: float, s: str, size: float, fill: str, font: str = SANS, weight: int = 400, anchor: str = "start",
         extra: str = "") -> str:
    return (f'<text x="{x}" y="{y}" font-family="{font}" font-size="{size}" fill="{fill}" font-weight="{weight}" '
            f'text-anchor="{anchor}" xml:space="preserve" {extra}>{html.escape(s)}</text>')


class Picture:
    """An SVG that plays a loop of `seconds`; `rest` is what stands there for a reader who asks for no motion."""

    def __init__(self, height: int, seconds: float, title: str, ground: str, line: str) -> None:
        self.height, self.seconds, self.title = height, seconds, title
        self.css: list[str] = []
        self.body = [f'<rect x="1" y="1" width="1198" height="{height - 2}" rx="18" fill="{ground}" '
                     f'stroke="{line}" stroke-width="2"/>']
        self.count = 0

    def at(self, second: float) -> float:
        return round(100 * second / self.seconds, 2)

    def between(self, x: str, a: float, b: float, rest: int = 1) -> str:
        """x, seen from second a to second b of the loop."""
        self.count += 1
        name, fade = f"a{self.count}", .18
        start = f"0%,{self.at(a)}%{{opacity:0}}{self.at(a + fade)}%"
        steps = (f"{start},{self.at(b)}%{{opacity:1}}{min(100, self.at(b + fade))}%,100%{{opacity:0}}"
                 if b < self.seconds - .2
                 else f"{start},98.5%{{opacity:1}}100%{{opacity:0}}")
        self.css.append(f"@keyframes {name}{{{steps}}}"
                        f".{name}{{animation:{name} {self.seconds}s linear infinite;opacity:{rest}}}")
        return f'<g class="{name}">{x}</g>'

    def turns(self, said: list[str], each: float = 9) -> str:
        """One after the other, `each` seconds long, by a clock of their own; the first stays for who asks for no motion."""
        out, n, fade = [], len(said), 100 * .7 / (each * len(said))
        for i, x in enumerate(said):
            self.count += 1
            name, a, b = f"a{self.count}", 100 * i / n, 100 * (i + 1) / n
            steps = (f"0%,{b - fade:.2f}%{{opacity:1}}{b:.2f}%,{100 - fade:.2f}%{{opacity:0}}100%{{opacity:1}}" if i == 0 else
                     f"0%,{a:.2f}%{{opacity:0}}{a + fade:.2f}%,{b - fade:.2f}%{{opacity:1}}{b:.2f}%,100%{{opacity:0}}")
            self.css.append(f"@keyframes {name}{{{steps}}}"
                            f".{name}{{animation:{name} {each * n:g}s linear infinite;opacity:{int(i == 0)}}}")
            out.append(f'<g class="{name}">{x}</g>')
        return "".join(out)

    def svg(self) -> str:
        css = "".join(self.css) + "@media (prefers-reduced-motion:reduce){*{animation:none!important}}"
        name = html.escape(self.title)
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 {self.height}" role="img" aria-label="{name}">'
                f'<title>{name}</title><style>{css}</style>' + "".join(self.body) + "</svg>\n")


def in_words(picture: str) -> str:
    """What a picture says in turn, for a reader who sees none."""
    return " ".join(f"{one} {two}" for _, one, two in SAYS[picture])


def big_402(bug: Run, sound: Run) -> Picture:
    """402, its zero a ring with one piece for each check: first the shop with the bug, then the sound one."""
    ink, grey, dim, red, green = INK, GREY, "#e3dfd4", RED, GREEN
    n = len(bug.rows)
    name = (f"402. {in_words('402')} Would you notice? The zero shows the first {n} checks: a shop with a bug "
            f"passes {bug.passed}, a sound shop {'all ' if sound.passed == n else ''}{sound.passed}.")
    p = Picture(560, 12, name, PAPER, EDGE)

    def piece(i: int, colour: str) -> str:
        a, b = (math.radians(-90 + (i + k) * 360 / n + g) for k, g in ((0, 3), (1, -3)))
        ends = [f"{600 + 132 * math.cos(w):.1f} {232 + 132 * math.sin(w):.1f}" for w in (a, b)]
        return f'<path d="M{ends[0]}A132 132 0 0 1 {ends[1]}" fill="none" stroke="{colour}" stroke-width="9"/>'

    p.body.append(text(330, 372, "4", 400, ink, SANS, 100, "middle")
                  + text(870, 372, "2", 400, ink, SANS, 100, "middle"))
    p.body += [piece(i, dim) for i in range(n)]
    for run, a, b, rest, who in ((bug, .3, 5.8, 1, "a shop with a bug"), (sound, 6.2, 12, 0, "a sound shop")):
        for i, (state, _) in enumerate(run.rows):
            colour = red if state != "pass" else green if bug.rows[i][0] != "pass" else ink
            p.body.append(p.between(piece(i, colour), a + .2 + i * .16, b, rest))
        p.body.append(p.between(text(600, 244, f"{run.passed}/{n}", 46, green if run.passed == n else red, SANS, 200, "middle")
                                + text(600, 276, who, 15, grey, MONO, 400, "middle"), a + 2, b, rest))
    p.body.append(p.turns([text(600, 456, f"{one} {two} Would you notice?", 28, ink, SANS, 300, "middle")
                           + text(1160, 528, f"check {check}", 17, grey, MONO, 400, "end") for check, one, two in SAYS["402"]])
                  + text(600, 500, f"The first {n} checks take about three seconds. "
                         "No wallet, no real money.", 19, grey, SANS, 300,
                         "middle"))
    return p


def receipt(bug: Run, sound: Run) -> Picture:
    """The receipt of the test shop: printed with the bug, then mended line by line."""
    n, mend = len(bug.rows), [i for i, (s, _) in enumerate(bug.rows) if s != "pass"]
    name = (f"{in_words('receipt')} Would you notice? The receipt of a test shop: {bug.passed} of {n} checks "
            f"passed with the bug, and {sound.passed} of {n} without it.")
    p = Picture(680, 18, name, PAPER, EDGE)
    red, green, grey, ink = RED, GREEN, GREY, INK
    begin, step, last = 8.2, .62, 17.6
    done = begin + len(mend) * step
    x, w = 752, 380
    middle, right = x + w / 2, x + w - 24
    pct = [f"{100 * q / p.seconds:.1f}" for q in (begin, done, 4.6)]
    half = f"{50 * (begin + done) / p.seconds:.1f}"   # from red to green by way of black, and never through brown
    p.css.append(f"@keyframes hue{{0%,{pct[0]}%{{fill:{red}}}{half}%{{fill:{ink}}}{pct[1]}%,97%{{fill:{green}}}"
                 f"100%{{fill:{red}}}}}"
                 f".hue{{fill:{green};animation:hue {p.seconds}s linear infinite}}")
    p.body.append(p.turns(["".join(text(64, 200 + i * 64 * 1.19, line, 64, ink, SANS, 200, extra='letter-spacing="-1.5"')
                                   for i, line in enumerate((one, two))) + text(68, 616, f"check {check}", 17, grey, MONO)
                           for check, one, two in SAYS["receipt"]])
                  + text(64, 200 + 2 * 64 * 1.19, "Would you notice?", 64, green, SANS, 200,
                         extra='class="hue" letter-spacing="-1.5"')
                  + text(68, 418, "x402 Conformance breaks the payment on purpose", 21, grey, SANS, 300)
                  + text(68, 448, "and gives you the receipt.", 21, grey, SANS, 300))

    def rule(y: int) -> str:
        return f'<path d="M{x + 24} {y}H{right}" stroke="#c9c3b4" stroke-width="2" stroke-dasharray="6 5"/>'

    edge = "".join(f"l{-w / 20:.1f} {12 if i % 2 == 0 else -12}" for i in range(20))
    slip = (f'<path d="M{x} 40H{x + w}V632{edge}Z" fill="#ffffff" stroke="{EDGE}" stroke-width="2"/>'
            + text(middle, 88, "TEST SHOP", 24, ink, MONO, 700, "middle")
            + p.between(text(middle, 114, f"fault: {bug.fault}", 15, grey, MONO, 400, "middle"), 0, done - .3, 0)
            + p.between(text(middle, 114, f"fault: {sound.fault}", 15, green, MONO, 400, "middle"), done, last) + rule(134))
    for i, (state, check) in enumerate(bug.rows):
        y = 166 + i * 31
        slip += text(x + 24, y, check, 16.5, grey, MONO) + text(x + 72, y, WORDS[check], 16.5, ink, MONO)
        if state == "pass":
            slip += text(right, y, "ok", 16.5, ink, MONO, 700, "end")
            continue
        q = begin + mend.index(i) * step
        after = "ok" if sound.rows[i][0] == "pass" else "FAIL"
        slip += (p.between(text(right, y, "FAIL", 16.5, red, MONO, 700, "end"), 0, q, 0)
                 + p.between(text(right, y, after, 16.5, green if after == "ok" else red, MONO, 700, "end"), q + .15, last))
    slip += rule(522) + text(x + 24, 562, "PASSED", 24, ink, MONO, 700)
    for k in range(len(mend) + 1):
        end = k == len(mend)
        slip += p.between(text(right, 562, f"{bug.passed + k} of {n}", 24, green if end else ink, MONO, 700, "end"),
                          0 if k == 0 else begin + (k - 1) * step + .15, last if end else begin + k * step, int(end))
    slip += (p.between(text(middle, 604, f"exit code {bug.code}. No refunds.", 15, grey, MONO, 400, "middle"), 0, done - .3, 0)
             + p.between(text(middle, 604, f"exit code {sound.code}. Thank you.", 15, grey, MONO, 400, "middle"), done, last))
    p.css.append(f"@keyframes prn{{0%{{transform:translateY(-610px)}}{pct[2]}%,100%{{transform:translateY(0)}}}}"
                 f".prn{{animation:prn {p.seconds}s steps(34,end) infinite}}")
    p.body.append(f'<defs><clipPath id="rn"><rect x="{x - 10}" y="40" width="{w + 20}" height="640"/></clipPath></defs>'
                  f'<rect x="{x - 26}" y="30" width="{w + 52}" height="16" rx="8" fill="{ink}"/>'
                  f'<g clip-path="url(#rn)"><g class="prn">{slip}</g></g>')
    return p


FLOW = ("Your agent sets it up, you decide: you say one line, the agent looks, tests and opens a pull request, you merge, "
        "CI runs, the agent reports.")


def flow() -> str:
    """Who does what when an agent adds the suite: seven steps on three lanes, and a ring that walks them."""
    ink, grey, red, ground, line = INK, GREY, RED, PAPER, EDGE
    lanes = {"You": 210, "Your agent": 330, "Your CI": 450}
    steps = [("You", 250, "say one line"), ("Your agent", 360, "look"), ("Your agent", 466, "test"),
             ("Your agent", 590, "pull request"), ("You", 690, "merge"), ("Your CI", 800, "run"), ("Your agent", 900, "report")]
    first, moves = steps[0], []
    for i, (lane, x, _) in enumerate(steps):
        to = f"{x - first[1]}px,{lanes[lane] - lanes[first[0]]}px"
        moves.append(f"{100 * (.8 + i * 1.6) / 12:.1f}%{{transform:translate({to});opacity:1}}")
    end = moves[-1].split("{", 1)[1]
    css = (f"@keyframes w{{0%{{opacity:0}}{''.join(moves)}96.7%{{{end}100%{{{end.replace('opacity:1', 'opacity:0')}}}"
           ".w{animation:w 12s ease-in-out infinite;opacity:0}"
           "@media (prefers-reduced-motion:reduce){*{animation:none!important}}")
    out = [f'<rect x="1" y="1" width="998" height="598" rx="15" fill="{ground}" stroke="{line}" stroke-width="2"/>',
           text(46, 108, "Your agent sets it up. You decide.", 53, ink, SANS, 200,
                extra='letter-spacing="-1.2"')]
    for lane, y in lanes.items():
        out.append(f'<rect x="40" y="{y - 46}" width="920" height="96" rx="10" fill="#ffffff" stroke="{line}" '
                   'stroke-width="2"/>'
                   + text(62, y + 9, lane, 22, grey, SANS, 600))
    way = "L".join(f"{x} {lanes[lane] - 6}" for lane, x, _ in steps)
    out.append(f'<path d="M{way}" fill="none" stroke="{ink}" stroke-width="3" opacity=".55"/>')
    for lane, x, name in steps:
        y, mine = lanes[lane], lane == "You"
        out.append(f'<circle cx="{x}" cy="{y - 6}" r="{16 if mine else 11}" fill="{red if mine else ground}" '
                   f'stroke="{red if mine else ink}" stroke-width="4"/>')
        out.append(text(x + 30, y, name, 18.5, ink, SANS, 700) if mine
                   else text(x, y + (-28 if name == "report" else 34), name, 17.5, ink, SANS, 500, "middle"))
    out.append(f'<g class="w"><circle cx="{first[1]}" cy="{lanes["You"] - 6}" r="24" fill="none" stroke="{ink}" '
               'stroke-width="3"/></g>')
    out.append(text(48, 548, "Every step is a file the agent can read. It never merges, and it can pick up where it stopped.",
                    20, grey))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 600" role="img" aria-label="{FLOW}">'
            f"<title>{FLOW}</title><style>{css}</style>" + "".join(out) + "</svg>\n")


def title(red: str, ink: str, green: str) -> str:
    """The name: a red x, 402 on its way, and a green Conformance. The colours stand still."""
    stops = "".join(f'<stop offset="{at}" stop-color="{c}"/>'
                    for at, c in ((0, red), (.08, red), (.18, ink), (.3, green), (1, green)))
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 760 92" role="img" aria-label="x402 Conformance">'
            '<title>x402 Conformance</title><defs><linearGradient id="t" gradientUnits="userSpaceOnUse" x1="110" y1="0" '
            f'x2="650" y2="0">{stops}</linearGradient></defs>'
            f'<text x="380" y="66" text-anchor="middle" font-family="{SANS}" font-size="64" font-weight="600" '
            'letter-spacing="-1.5" fill="url(#t)">x402 Conformance</text></svg>\n')


def read(root: str, rel: str) -> str:
    with open(os.path.join(root, rel), encoding="utf-8") as f:
        return f.read()


def pictures(root: str) -> tuple[dict[str, str], dict[str, str], str]:
    """The files, the words for a reader who sees no picture, and the version that was recorded."""
    bug, sound = (Run(read(root, RUNS[k])) for k in ("bug", "sound"))
    if bug.version != sound.version:
        raise ValueError(f"the two recorded runs are of {bug.version} and {sound.version}")
    drawn = {"402": big_402(bug, sound), "receipt": receipt(bug, sound)}
    files = {**{f"{k}.svg": v.svg() for k, v in drawn.items()}, "flow.svg": flow(),
             "title-light.svg": title(RED, INK, GREEN),   # on black the same three, lighter
             "title-dark.svg": title("#e8695a", "#e4e8ec", "#4fae7d")}
    return files, {**{k: v.title for k, v in drawn.items()}, "flow": FLOW}, bug.version


def page(old: str, alt: dict[str, str], version: str) -> str:
    """README.md with the head and the three pictures in; `old` may have them already."""
    cut = old.index(BODY)
    head, body = old[:cut], old[cut:]
    badges = [ln for ln in head.split("\n") if ln.startswith("[![")]
    links = [ln for ln in head.split("\n") if ln.startswith("**[Conformance matrix]")]
    if len(links) != 1 or not badges or body.count(FAMILIES) != 1 or body.count(AGENTS) != 1:
        raise ValueError("README.md lacks its badges, the line under them or the heading 'What it checks' or 'For agents'")
    flat = " ".join(badges)
    img = SITE + os.path.basename(PICTURES) + "/"
    top = (f'<h1 align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="{img}title-dark.svg">'
           f'<img src="{img}title-light.svg" width="560" alt="x402 Conformance"></picture></h1>'
           '<p align="center"><strong>Find out what your paid API does when a payment goes wrong, before a buyer does.'
           '</strong></p>')
    machines = (f"**Machine-readable:** [index.json]({SITE}agent/index.json) · [catalog.json]({SITE}agent/catalog.json) · "
                f"[adopt-2.json]({SITE}agent/adopt-2.json) · [fixes]({REPO}docs/FIXES.md) · "
                f"[result bundle]({REPO}docs/RESULT-BUNDLE.md) · "
                "MCP server and GitHub Action below")
    slip = (f'<p align="center"><img src="{img}receipt.svg" width="100%" alt="{html.escape(alt["receipt"])}"><br>'
            f"<sub>Two recorded runs of version {version} on one receipt: our test shop with the bug, and without it."
            "</sub></p>\n\n")
    way = (f'<p align="center"><img src="{img}flow.svg" width="100%" alt="{html.escape(alt["flow"])}"><br>'
           f'<sub>Custom runs and advisory <a href="{SITE}legal/support/">by arrangement</a>.</sub></p>\n\n')
    for heading, name, new in ((FAMILIES, "receipt", slip), (AGENTS, "flow", way)):
        body = re.sub(re.escape(heading) + rf'\n?(<p align="center"><img src="{re.escape(img)}{name}\.svg".*?</p>\n\n)?',
                      lambda _, h=heading, n=new: h + n, body, count=1, flags=re.S)
    big = f'<p align="center"><img src="{img}402.svg" width="100%" alt="{html.escape(alt["402"])}"></p>'
    return "\n".join([top, '<div align="center">', "", flat, "", links[0], "", "</div>", big, "", machines, "", body])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    what = ap.add_mutually_exclusive_group(required=True)
    what.add_argument("--write", action="store_true")
    what.add_argument("--check", action="store_true")
    ap.add_argument("--root", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    a = ap.parse_args(argv)
    files, alt, version = pictures(a.root)
    want = {f"{PICTURES}/{name}": s for name, s in files.items()}
    want["README.md"] = page(read(a.root, "README.md"), alt, version)
    stale = [rel for rel, s in want.items() if not os.path.isfile(os.path.join(a.root, rel)) or read(a.root, rel) != s]
    if a.check:
        for rel in stale:
            print(f"readme-page: {rel} is not what the recorded runs and the program make: "
                  "python3 tools/readme_page.py --write", file=sys.stderr)
        return 1 if stale else 0
    for rel in stale:
        os.makedirs(os.path.dirname(os.path.join(a.root, rel)) or ".", exist_ok=True)
        with open(os.path.join(a.root, rel), "w", encoding="utf-8") as f:
            f.write(want[rel])
    print(f"readme-page: {len(stale)} file(s) written, README.md has {len(want['README.md'].splitlines())} lines")
    return 0


if __name__ == "__main__":
    sys.exit(main())
