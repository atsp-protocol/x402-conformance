#!/usr/bin/env python3
"""XC-311: the walkthrough's captions and manifest, built only from tools/walkthrough/script.json.

    python3 tools/walkthrough/record.py            write docs/site/walkthrough/captions.vtt and manifest.json
    python3 tools/walkthrough/record.py --check    exit 1 unless both are current

Every step names its host by a key of deploy/cloudflare/hosts.json (range_base, mcp_base); a step with any other host
is refused. The captions are generated from the script alone. The manifest records the script's sha256, the captions'
sha256, and the state of the video. The video itself (the terminal and headless-browser recording) is not built here:
it needs ffmpeg and a browser, and this tool says so rather than writing a file it did not make.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SECONDS_PER_STEP = 6


def load(path: Path) -> Any:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def hosts(root: Path) -> set[str]:
    return {k for k in load(root / "deploy" / "cloudflare" / "hosts.json") if k.endswith("_base")}


def step_problems(script: dict[str, Any], allowed: set[str]) -> list[str]:
    out = []
    for i, s in enumerate(script.get("steps", [])):
        if not str(s.get("caption", "")).strip():
            out.append(f"step {i} ({s.get('id')}): no caption")
        if s.get("host") not in allowed:
            out.append(f"step {i} ({s.get('id')}): host {s.get('host')!r} is not a key of hosts.json")
    return out


def vtt(script: dict[str, Any]) -> str:
    lines = ["WEBVTT", ""]
    for i, s in enumerate(script["steps"]):
        start, end = i * SECONDS_PER_STEP, (i + 1) * SECONDS_PER_STEP

        def ts(sec: int) -> str:
            return f"00:{sec // 60:02d}:{sec % 60:02d}.000"

        lines += [str(i + 1), f"{ts(start)} --> {ts(end)}", s["caption"], ""]
    return "\n".join(lines)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build(root: Path) -> tuple[str, str]:
    raw = (root / "tools" / "walkthrough" / "script.json").read_bytes()
    script = json.loads(raw)
    problems = step_problems(script, hosts(root))
    if problems:
        raise SystemExit("; ".join(problems))
    captions = vtt(script).encode("utf-8")
    manifest = {
        "schema": "x402-conformance.walkthrough-manifest/1",
        "script": "tools/walkthrough/script.json",
        "script_sha256": sha(raw),
        "captions": "docs/site/walkthrough/captions.vtt",
        "captions_sha256": sha(captions),
        "video": None,
        "video_status": "not built: the terminal and headless-browser recording needs ffmpeg and a browser",
    }
    return captions.decode("utf-8"), json.dumps(manifest, indent=2, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--root", default=str(ROOT))
    a = ap.parse_args(argv)
    root = Path(a.root)
    cap, man = build(root)
    out = root / "docs" / "site" / "walkthrough"
    if a.check:
        ok = (out / "captions.vtt").is_file() and (out / "captions.vtt").read_text(encoding="utf-8") == cap \
            and (out / "manifest.json").is_file() and (out / "manifest.json").read_text(encoding="utf-8") == man
        print("walkthrough captions and manifest are current" if ok else
              "walkthrough is stale: run python3 tools/walkthrough/record.py", file=sys.stderr if not ok else sys.stdout)
        return 0 if ok else 1
    out.mkdir(parents=True, exist_ok=True)
    (out / "captions.vtt").write_text(cap, encoding="utf-8")
    (out / "manifest.json").write_text(man, encoding="utf-8")
    print(f"wrote {os.path.relpath(out, root)}/captions.vtt and manifest.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
