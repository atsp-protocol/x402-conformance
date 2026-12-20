"""The adoption kits: one per SDK, generated from the agent templates, outward-safe, and never opened upstream."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import adoption_kits as AK  # noqa: E402


class AdoptionKits(unittest.TestCase):
    def test_one_kit_for_each_named_sdk(self) -> None:
        # The signed description names six SDKs. This slice builds Express only, so this FAILS until c adds the
        # other five: it never passes on a partial set.
        self.assertEqual(set(AK.PENDING), set(AK.NAMED_SDKS) - {k["sdk"] for k in AK.KITS.values()})
        self.assertEqual({k["sdk"] for k in AK.KITS.values()}, set(AK.NAMED_SDKS))
        for slug, k in AK.KITS.items():
            self.assertIn(k["sdk"], AK.NAMED_SDKS, slug)
            for name in ("ci.yml", "README-badge.md", "PULL-REQUEST.md"):
                self.assertIn(f"kits/{slug}/{name}", AK.build())

    def test_check_fails_on_a_planted_stale_kit(self) -> None:
        import shutil
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree(os.path.join(ROOT, "agent", "templates"), os.path.join(tmp, "agent", "templates"))
            shutil.copytree(os.path.join(ROOT, "kits"), os.path.join(tmp, "kits"))
            with open(os.path.join(tmp, "kits", "express", "ci.yml"), "a", encoding="utf-8") as f:
                f.write("# planted\n")
            r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "adoption_kits.py"), "--check",
                                "--root", tmp], capture_output=True, text=True)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("kits/express/ci.yml", r.stderr)

    def test_every_kit_is_generated_from_the_agent_templates(self) -> None:
        ci = AK._read("agent/templates/github-actions.yml")
        for slug in AK.KITS:
            files = AK.kit_files(slug)
            self.assertEqual(files[f"kits/{slug}/ci.yml"].splitlines()[0], ci.splitlines()[0], slug)
            self.assertIn("atsp-protocol/x402-conformance/.github/workflows/conformance.yml@v1",
                          files[f"kits/{slug}/ci.yml"])
            self.assertIn("Merging this pull request is your yes to four things",
                          files[f"kits/{slug}/PULL-REQUEST.md"])
            self.assertEqual(files[f"kits/{slug}/PULL-REQUEST.md"].count("<"), 0, slug)
            self.assertEqual(files[f"kits/{slug}/ci.yml"].count("<"), 0, slug)
            self.assertIn("Merging this file is the project owner's yes", ci)
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "adoption_kits.py"), "--check"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("pending", r.stdout)

    def test_the_kit_text_passes_the_outward_text_and_attribution_gates(self) -> None:
        for rel, text in AK.build().items():
            self.assertEqual(AK.gate(text), [], rel)

    def test_nothing_is_opened_upstream(self) -> None:
        forbidden = ("gh pr create", "gh issue create", "curl ", "subprocess", "urllib.request", "fetch(")
        tool = AK._read("tools/adoption_kits.py")
        for f in forbidden:
            self.assertNotIn(f, tool)
        for rel, text in AK.build().items():
            for f in forbidden:
                self.assertNotIn(f, text, rel)

    def test_each_kit_runs_offline_in_a_pinned_image_against_its_example_app(self) -> None:
        # The remaining half of this slice: an image that already holds the example app at the pinned commit, run
        # with --network none, the example started inside it and the probe pointed at it. Until kits/images.json
        # pins that image by digest, this cannot run, and it fails rather than skipping.
        path = os.path.join(ROOT, "kits", "images.json")
        images = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}
        for slug in AK.KITS:
            pinned = images.get(slug) or {}
            self.assertTrue(pinned.get("image") and pinned.get("digest"),
                            f"kits/images.json must pin {slug}'s example app image and digest; then this test runs it "
                            "with --network none against the example app")


    def test_every_kit_image_is_pinned_labelled_and_carries_its_licence(self) -> None:
        import re
        files = AK.build()
        self.assertEqual(set(AK.IMAGES), set(AK.KITS) | {"fetch"}, "one image per kit, the fetch client's included")
        for slug, i in AK.IMAGES.items():
            d = files[f"kits/{slug}/Dockerfile"]
            self.assertRegex(d, r"(?m)^FROM [a-z0-9.:/-]+@sha256:[0-9a-f]{64}$", slug)
            self.assertIn(f"ADD --keep-git-dir=false {AK.REPO}.git#{AK.COMMIT} /src", d)
            self.assertRegex(AK.COMMIT, r"^[0-9a-f]{40}$")
            for label in ("source", "description", "licenses", "revision"):
                self.assertIn(f"org.opencontainers.image.{label}=", d, (slug, label))
            self.assertIn('org.opencontainers.image.source="https://github.com/atsp-protocol/x402-conformance"', d)
            self.assertIn(f"example app of {i['sdk']} built for our offline test", d)
            self.assertIn("cp /src/LICENSE /licenses/x402-LICENSE", d)
            self.assertNotRegex(d, r"(?i)latest|:main\b", slug)
            self.assertEqual(len(re.findall(r"(?m)^FROM ", d)), 1, slug)
            users = re.findall(r"(?m)^USER (\S+)$", d)
            self.assertEqual(len(users), 1, (slug, "one USER line"))
            self.assertNotIn(users[0], ("root", "0"), slug)
            last_step = max(d.rfind("RUN "), d.rfind("ADD "))
            self.assertGreater(d.index("USER "), last_step, (slug, "USER after the last build step"))


if __name__ == "__main__":
    unittest.main()
