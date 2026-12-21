#!/usr/bin/env python3
"""XC-307: the square mark and its icon set.

docs/site/brand/mark.svg is the mark. docs/site/brand/approval.json records the owner's approval of its exact bytes.
This tool renders icon-512.png, icon-192.png and icon-48.png from the mark, and only from an approved one.

    python3 tools/brand_icons.py           render the icons
    python3 tools/brand_icons.py --check   exit 1 when the mark is not the approved one or an icon is not its rendering

The renderer is plain Python, so CI needs nothing installed. It draws what the mark uses, a rounded rectangle and a
stroked line path with round caps and joins, and refuses any other shape or attribute. --check compares pixels, not
file bytes: the same picture may be compressed differently by another zlib.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import struct
import sys
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BRAND = Path("docs/site/brand")
SIZES = (512, 192, 48)
SVG = "{http://www.w3.org/2000/svg}"
RECT = {"width", "height", "rx", "fill"}
PATH = {"d", "fill", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin"}


class Refused(Exception):
    pass


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def approved_mark(root: Path) -> bytes:
    """The mark's bytes, when approval.json names exactly them and who approved them, and when."""
    mark = (root / BRAND / "mark.svg").read_bytes()
    try:
        a = json.loads((root / BRAND / "approval.json").read_text(encoding="utf-8"))["mark.svg"]
    except (OSError, ValueError, KeyError, TypeError):
        raise Refused("docs/site/brand/approval.json records no approval of mark.svg") from None
    if not (isinstance(a, dict) and a.get("approved_by") and a.get("approved_at")):
        raise Refused("the approval does not say who approved the mark, and when")
    if a.get("sha256") != sha256(mark):
        raise Refused(f"mark.svg is not the approved one: its sha256 is {sha256(mark)}")
    return mark


def colour(value: str) -> tuple[int, int, int]:
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", value or ""):
        raise Refused(f"a colour this renderer does not draw: {value!r}")
    return int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16)


def shapes(svg: bytes) -> tuple[float, dict, dict]:
    """The canvas side, the rectangle and the stroked path of the mark; anything else is refused."""
    top = ET.fromstring(svg)
    box = [float(x) for x in top.get("viewBox", "").split()]
    if top.tag != SVG + "svg" or len(box) != 4 or box[:2] != [0, 0] or box[2] != box[3]:
        raise Refused("the mark needs a square viewBox from 0 0")
    kids = list(top)
    if [k.tag for k in kids] != [SVG + "rect", SVG + "path"]:
        raise Refused("the mark is one rect, then one path")
    r, p = kids
    if set(r.attrib) - RECT or set(p.attrib) - PATH or p.get("fill") != "none":
        raise Refused("an attribute this renderer does not draw")
    if p.get("stroke-linecap") != "round" or p.get("stroke-linejoin") != "round":
        raise Refused("the stroke needs round caps and joins")
    if not re.fullmatch(r"M[\d. ]+(L[\d. ]+)+", (p.get("d") or "").strip()):
        raise Refused("the path is M, then L")
    nums = [float(x) for x in re.findall(r"[\d.]+", p.get("d") or "")]
    points = list(zip(nums[::2], nums[1::2], strict=True))
    rect = {"w": float(r.get("width", 0)), "h": float(r.get("height", 0)), "r": float(r.get("rx", 0)),
            "fill": colour(r.get("fill", ""))}
    line = {"points": points, "half": float(p.get("stroke-width", 1)) / 2, "stroke": colour(p.get("stroke", ""))}
    return box[2], rect, line


def render(svg: bytes, size: int) -> bytes:
    """RGBA rows, size by size. Each pixel's edge coverage comes from its distance to the shape."""
    side, rect, line = shapes(svg)
    scale = side / size
    segs = list(zip(line["points"], line["points"][1:], strict=False))
    hw, hh, rad = rect["w"] / 2, rect["h"] / 2, rect["r"]
    out = bytearray()
    for j in range(size):
        y = (j + 0.5) * scale
        for i in range(size):
            x = (i + 0.5) * scale
            qx, qy = abs(x - hw) - hw + rad, abs(y - hh) - hh + rad
            d = math.hypot(max(qx, 0.0), max(qy, 0.0)) + min(max(qx, qy), 0.0) - rad
            alpha = min(max(0.5 - d / scale, 0.0), 1.0)
            best = math.inf
            for (ax, ay), (bx, by) in segs:
                vx, vy = bx - ax, by - ay
                t = min(max(((x - ax) * vx + (y - ay) * vy) / (vx * vx + vy * vy), 0.0), 1.0)
                best = min(best, math.hypot(x - ax - t * vx, y - ay - t * vy))
            ink = min(max(0.5 - (best - line["half"]) / scale, 0.0), 1.0)
            out += bytes(round(a + (b - a) * ink) for a, b in zip(rect["fill"], line["stroke"], strict=True))
            out.append(round(alpha * 255))
    return bytes(out)


def png(pixels: bytes, size: int) -> bytes:
    rows = b"".join(b"\0" + pixels[k * size * 4:(k + 1) * size * 4] for k in range(size))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))


def read_png(data: bytes) -> tuple[int, int, bytes]:
    """Width, height and RGBA pixels of a PNG this tool wrote (8-bit RGBA, no filter)."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise Refused("not a PNG")
    pos, body, head = 8, b"", b""
    while pos < len(data):
        n, kind = struct.unpack(">I4s", data[pos:pos + 8])
        part = data[pos + 8:pos + 8 + n]
        head, body = (part if kind == b"IHDR" else head), (body + part if kind == b"IDAT" else body)
        pos += 12 + n
    w, h, depth, ctype = struct.unpack(">IIBB", head[:10])
    rows = zlib.decompress(body)
    step = w * 4 + 1
    if (depth, ctype) != (8, 6) or len(rows) != step * h or any(rows[k * step] for k in range(h)):
        raise Refused("not an icon this tool wrote")
    return w, h, b"".join(rows[k * step + 1:(k + 1) * step] for k in range(h))


def write(root: Path) -> list[str]:
    mark = approved_mark(root)
    names = []
    for size in SIZES:
        name = f"icon-{size}.png"
        (root / BRAND / name).write_bytes(png(render(mark, size), size))
        names.append(name)
    return names


def problems(root: Path) -> list[str]:
    try:
        mark = approved_mark(root)
    except (Refused, OSError) as e:
        return [str(e)]
    out = []
    for size in SIZES:
        name = f"icon-{size}.png"
        try:
            w, h, pixels = read_png((root / BRAND / name).read_bytes())
        except (OSError, Refused, zlib.error, struct.error) as e:
            out.append(f"{name}: {e if isinstance(e, Refused) else 'missing or unreadable'}")
            continue
        if (w, h) != (size, size):
            out.append(f"{name} is {w} by {h}")
        elif pixels != render(mark, size):
            out.append(f"{name} is stale: it is not the approved mark's rendering")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--check", action="store_true", help="exit 1 on a stale or unapproved icon set")
    ap.add_argument("--root", default=str(ROOT))
    a = ap.parse_args(argv)
    root = Path(a.root)
    if a.check:
        bad = problems(root)
        for b in bad:
            print(b, file=sys.stderr)
        print("the icon set is current" if not bad else f"{len(bad)} problem(s)")
        return 1 if bad else 0
    try:
        print("wrote " + ", ".join(write(root)))
    except Refused as e:
        print(f"nothing rendered: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
