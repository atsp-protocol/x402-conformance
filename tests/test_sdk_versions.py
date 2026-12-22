"""XC-316: the suite's TypeScript packages use one @x402/* version, in both manifests and both lock files, and the texts
that name the tested baseline name that version. A text that records an earlier run keeps the version of that run."""

from __future__ import annotations

import copy
import json
import re
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
PACKAGES = ("ts", "ts/mcp")
FILES = [f"{p}/{f}" for p in PACKAGES for f in ("package.json", "package-lock.json")]
LEAST = (2, 34, 0)


def load() -> dict[str, dict[str, Any]]:
    return {f: json.loads((ROOT / f).read_text("utf-8")) for f in FILES}


def versions(files: dict[str, dict[str, Any]]) -> dict[str, str]:
    """Every version of an @x402/* package these files declare or install, by where it stands."""
    out: dict[str, str] = {}
    for name, doc in files.items():
        if name.endswith("package.json"):
            for kind in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies", "overrides"):
                out |= {f"{name} {kind} {k}": v for k, v in doc.get(kind, {}).items() if k.startswith("@x402/")}
            continue
        for path, entry in doc["packages"].items():
            if re.search(r"(^|/)node_modules/@x402/[^/]+$", path):   # nested copies too: a second version hides there
                out[f"{name} {path}"] = entry["version"]
            if path in ("", ".."):                     # what the lock says its own package and the linked one ask for
                for kind in ("dependencies", "devDependencies", "peerDependencies"):
                    out |= {f"{name} [{path}] {kind} {k}": v for k, v in entry.get(kind, {}).items() if k.startswith("@x402/")}
    return out


def pinned() -> str:
    return str(load()["ts/package.json"]["dependencies"]["@x402/core"])


class SdkVersions(unittest.TestCase):
    def assert_one_version(self, files: dict[str, dict[str, Any]]) -> None:
        found = versions(files)
        self.assertEqual({f.split(" ")[0] for f in found}, set(FILES), "a file without any @x402 package")
        version = files["ts/package.json"]["dependencies"]["@x402/core"]
        self.assertRegex(version, r"^\d+\.\d+\.\d+$", "an exact pin, not a range")
        self.assertEqual({k: v for k, v in found.items() if v != version}, {})

    def test_every_x402_package_in_both_manifests_and_locks_is_one_version(self) -> None:
        self.assert_one_version(load())

    def test_the_pinned_version_is_2_34_0_or_later(self) -> None:
        self.assertGreaterEqual(tuple(int(n) for n in pinned().split(".")), LEAST)

    def test_the_documented_baseline_equals_the_pinned_version(self) -> None:
        coverage = (ROOT / "docs/COVERAGE.md").read_text("utf-8")
        stacks = coverage.split("## Stacks the controls and faulty builds run on", 1)[1].split("\n## ", 1)[0]
        named = dict(re.findall(r"^\| `(@x402/(?:express|hono))` (\S+) \|", stacks, re.M))
        self.assertEqual(named, {"@x402/express": pinned(), "@x402/hono": pinned()})
        # the quickstarts have manifests of their own: the guide and each title name what they install
        using = (ROOT / "docs/USING.md").read_text("utf-8")
        said = re.findall(r"Hono and Next on `@x402/\*` (\d+\.\d+\.\d+)", using)
        for name in ("express", "hono", "next"):
            installs = json.loads((ROOT / f"examples/{name}/package.json").read_text("utf-8"))["dependencies"][f"@x402/{name}"]
            title = (ROOT / f"examples/{name}/README.md").read_text("utf-8").splitlines()[0]
            self.assertIn(f"@x402/{name} {installs}", title)
            self.assertEqual(said, [installs])

    def test_a_planted_mixed_version_fails(self) -> None:
        good = load()
        self.assert_one_version(good)   # else a plant would fail for what was wrong already
        nested = "node_modules/@x402/evm/node_modules/@x402/core"
        plants: list[tuple[str, Any]] = [
            ("one manifest pin", lambda f: f["ts/mcp/package.json"]["dependencies"].update({"@x402/svm": "2.28.0"})),
            ("a range", lambda f: f["ts/package.json"]["dependencies"].update({"@x402/core": "^" + pinned()})),
            ("an installed copy", lambda f: f["ts/package-lock.json"]["packages"]["node_modules/@x402/core"].update(
                version="2.28.0")),
            ("a nested copy", lambda f: f["ts/mcp/package-lock.json"]["packages"].update({nested: {"version": "2.28.0"}})),
        ]
        for what, plant in plants:
            with self.subTest(what):
                files = copy.deepcopy(good)
                plant(files)
                with self.assertRaises(AssertionError):
                    self.assert_one_version(files)


if __name__ == "__main__":
    unittest.main()
