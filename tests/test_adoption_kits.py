"""The adoption kits: one per SDK, generated from the agent templates, outward-safe, and never opened upstream."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "tests"))

import adoption_kits as AK  # noqa: E402
import test_kit_pay_to as KP  # noqa: E402

# Kits whose upstream example, at the pinned commit, offers nothing the probe can grade, and why (read in the pinned
# image, 20 Dec 2026). The offline test requires exactly that finding for them, and a graded run for every other kit.
OFFERS_NOTHING = {
    "core": ("examples/typescript/servers/custom/index.ts line 118 calls createPaymentRequiredResponse, which is async in "
             "@x402/core, without await, so the PAYMENT-REQUIRED header is base64 of {} and the 402 offers nothing"),
}


def container_names(slug: str, run: int | None = None) -> tuple[str, str]:
    """The probe's container and the example's, with this process in the name: two runs on one machine keep apart."""
    of = f"x402c-kit-{run or os.getpid()}-{slug}"
    return f"{of}-probe", f"{of}-app"


class AdoptionKits(unittest.TestCase):
    def test_one_kit_for_each_named_sdk(self) -> None:
        # The signed description names six SDKs. This slice builds Express only, so this FAILS until c adds the
        # other five: it never passes on a partial set.
        built = {k["sdk"] for k in AK.KITS.values()} | {k["sdk"] for k in AK.CLIENT_KITS.values()}
        self.assertEqual(set(AK.PENDING), set(AK.NAMED_SDKS) - built)
        self.assertEqual(built, set(AK.NAMED_SDKS))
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
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import yaml  # noqa: PLC0415

        import agent_surface  # noqa: PLC0415
        path = agent_surface.KIT_TEMPLATE_FILES["github-actions-probe.yml"][0]
        ci = AK._read(path)
        tag = agent_surface.major_tag(agent_surface.tree_version())
        for slug in AK.KITS:
            files = AK.kit_files(slug)
            kit = files[f"kits/{slug}/ci.yml"]
            pr = files[f"kits/{slug}/PULL-REQUEST.md"]
            self.assertEqual(kit.splitlines()[0], ci.splitlines()[0], slug)
            self.assertEqual(kit.count("<"), 0, slug)
            self.assertEqual(pr.count("<"), 0, slug)
            steps = yaml.safe_load(kit)["jobs"]["x402"]["steps"]
            probe = [s for s in steps if str(s.get("uses", "")).startswith("atsp-protocol/x402-conformance@")]
            self.assertEqual(len(probe), 1, slug)
            self.assertEqual(probe[0]["uses"], f"atsp-protocol/x402-conformance@{tag}", "the kit calls the tree's major")
            start = probe[0]["with"]["start"]
            self.assertIn("FACILITATOR_URL=$X402_FACILITATOR_URL", start, slug)
            self.assertNotRegex(kit, r"https?://(?!127[.]0[.]0[.]1|github[.]com/atsp-protocol)", slug)
            self.assertNotIn("consent", kit, "probe mode lists nothing")
            self.assertIn("It lists nothing", pr)
            self.assertIn("docs/GET-LISTED.md", pr)
            self.assertNotIn("Merging this pull request is your yes", pr)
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
        # Each server kit's example app, in the image kits/images.json pins by digest, runs with the network off against
        # the suite's facilitator double: container A runs the probe (which starts the double on loopback and waits
        # for the resource) with --network none; the pinned image joins A's network namespace, so the two share only
        # loopback. The probe must grade the example, and a connection to an outside address must fail from inside.
        # The probe is the Action's prebuilt bundle (action-dist, XC-294), the same CLI the kits' CI runs, so nothing
        # is built here. The kits run side by side (each pair has its own network namespace), to fit the CI job.
        # Docker and a pull of each pinned image are needed: a missing one fails, never skips.
        import shutil  # noqa: PLC0415
        import subprocess  # noqa: PLC0415
        import time  # noqa: PLC0415
        from concurrent.futures import ThreadPoolExecutor  # noqa: PLC0415
        docker = shutil.which("docker")
        self.assertTrue(docker, "docker is needed to run the kit images: a missing tool fails, never skips")
        bundle = os.path.join(ROOT, "action-dist")
        self.assertTrue(os.path.isfile(os.path.join(bundle, "dist", "src", "probe.mjs")),
                        "action-dist/dist/src/probe.mjs is missing: python3 tools/build_action.py")
        images = json.load(open(os.path.join(ROOT, "kits", "images.json"), encoding="utf-8"))
        node = "node:22-bookworm-slim@" + AK.NODE_BASE.split("@")[1]
        run = lambda *a, **k: subprocess.run([docker, *a], capture_output=True, text=True, **k)  # noqa: E731

        def one(slug: str) -> dict:
            k, pinned = AK.KITS[slug], images[slug]
            ref = f"{pinned['image']}@{pinned['digest']}"
            out: dict = {"ref": ref}
            pulled = run("pull", "--platform", pinned.get("platform", "linux/amd64"), ref, timeout=900)
            if pulled.returncode:
                out["error"] = f"cannot pull {ref}: {pulled.stderr[-300:]}"
                return out
            a, b = container_names(slug)
            run("rm", "-f", a, b)
            try:
                started = run("run", "-d", "--name", a, "--network", "none", "-v", f"{bundle}:/suite:ro", node, "node",
                              "/suite/dist/src/probe.mjs", "probe", "--resource",
                              f"http://127.0.0.1:{k['port']}{k['route']}", "--port", "4402")
                if started.returncode:
                    out["error"] = f"the probe did not start: {started.stderr[-300:]}"
                    return out
                time.sleep(3)
                app = run("run", "-d", "--name", b, "--network", f"container:{a}", "--platform",
                          pinned.get("platform", "linux/amd64"), "-w", "/src", "-e", f"STEP={KP.key_step(slug)}",
                          "-e", f"START={KP.start_line(slug)}", "-e", "X402_FACILITATOR_URL=http://127.0.0.1:4402", ref,
                          "bash", "-c", KP.APP_IN_IMAGE)
                if app.returncode:
                    out["error"] = f"the example did not start: {app.stderr[-300:]}"
                    return out
                run("wait", a, timeout=300)
                out["logs"] = run("logs", a).stdout
                shown = run("logs", b)
                out["app"] = shown.stdout + shown.stderr
                out["net_rc"] = run("run", "--rm", "--network", f"container:{b}", node, "node", "-e",
                                    "const s=require('net').connect({host:'1.1.1.1',port:443,timeout:3000});"
                                    "s.on('connect',()=>{console.log('reached');process.exit(1)});"
                                    "s.on('error',()=>process.exit(0));s.on('timeout',()=>process.exit(0))",
                                    timeout=60).returncode
                return out
            finally:
                run("rm", "-f", a, b)

        with ThreadPoolExecutor(max_workers=len(AK.KITS)) as pool:
            ran = dict(zip(AK.KITS, pool.map(one, AK.KITS), strict=False))
        for slug, out in ran.items():
            with self.subTest(kit=slug):
                self.assertNotIn("error", out, f"{slug}: {out.get('error')}")
                logs = out["logs"]
                doc = json.loads(logs[logs.index("{"):])
                summary = doc.get("summary") or {}
                self.assertIn("R0", json.dumps(doc), f"{slug}: no R0 result")
                if slug in OFFERS_NOTHING:
                    # The example's own defect, found by the probe: R0 sees an empty offer and grades nothing.
                    # Should upstream fix it, this fails and the kit moves to the graded set.
                    r0 = next(r for r in doc["results"] if r["check"].startswith("R0"))
                    self.assertEqual((r0.get("status"), r0["detail"].get("accepts")), ("unsupported", []),
                                     f"{slug}: {OFFERS_NOTHING[slug]}; the probe now sees: {r0}")
                    self.assertEqual(summary.get("passed", 0) + summary.get("failed", 0), 0, slug)
                else:
                    self.assertGreater(summary.get("passed", 0) + summary.get("failed", 0), 0,
                                       f"{slug}: the probe graded nothing: {logs[-400:]}\n{out['app'][-800:]}")
                self.assertIn("a throwaway key made for this run", out["app"], slug)
                self.assertNotRegex(logs, r"payTo \S+ is (the|Solana|no address)", f"{slug}: its pay-to is warned of")
                self.assertEqual(out["net_rc"], 0, f"{slug}: an outside address was reachable")

    def test_each_kits_key_step_runs_in_its_pinned_image(self) -> None:
        # The image holds what the kit's install step installs and nothing more, so a step that calls anything else fails
        # here. Run twice, with no network: two runs never share an address.
        import shutil  # noqa: PLC0415
        docker = shutil.which("docker")
        self.assertTrue(docker, "docker is needed to run the kit images: a missing tool fails, never skips")
        with open(os.path.join(ROOT, "kits", "images.json"), encoding="utf-8") as f:
            images = json.load(f)
        for slug in AK.KITS:
            with self.subTest(kit=slug):
                i, seen = images[slug], []
                for _ in range(2):
                    r = subprocess.run([str(docker), "run", "--rm", "--network", "none", "--platform", i["platform"], "-w",
                                        "/src", "-e", f"STEP={KP.key_step(slug)}", f"{i['image']}@{i['digest']}", "bash",
                                        "-c", KP.STEP_IN_IMAGE], capture_output=True, text=True, timeout=900)
                    self.assertEqual(r.returncode, 0, r.stderr[-300:])
                    seen += KP.check_image_run(self, r.stdout).values()
                self.assertEqual(len(set(seen)), 4, slug)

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


    def test_the_fetch_kit_runs_in_client_mode_through_the_client_run_contract(self) -> None:
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import yaml  # noqa: PLC0415

        import agent_surface  # noqa: PLC0415
        files = AK.client_kit_files("fetch")
        job = yaml.safe_load(files["kits/fetch/ci.yml"])["jobs"]["x402"]
        tag = agent_surface.major_tag(agent_surface.tree_version())
        want = f"atsp-protocol/x402-conformance/.github/workflows/conformance.yml@{tag}"
        self.assertEqual(job["uses"], want)
        self.assertEqual((job["with"]["type"], job["with"]["start"]), ("client", AK.CLIENT_BIN))
        self.assertNotIn("consent", job["with"], "a client kit lists nothing")
        run = files["kits/fetch/run.mjs"]
        for want in ('from "@x402/fetch"', "wrapFetchWithPayment", "process.env.X402_CLIENT_KEY",
                     "process.env.X402_CLIENT_NETWORK", "process.argv[process.argv.length - 1]", "JSON.stringify({ response"):
            self.assertIn(want, run)
        self.assertNotRegex(run, r"https?://", "the run command names no host: the harness gives the URL")
        pkg = json.loads(files["kits/fetch/package.json"])
        self.assertEqual(pkg["dependencies"]["@x402/fetch"], AK.CLIENT_KITS["fetch"]["version"])
        self.assertEqual(pkg["bin"], {AK.CLIENT_BIN: "run.mjs"}, "the run installs the package; its command is a bin")
        self.assertTrue(run.startswith("#!/usr/bin/env node\n"))
        self.assertIn("docs/GET-LISTED.md", files["kits/fetch/PULL-REQUEST.md"])
        import shutil  # noqa: PLC0415
        import tempfile  # noqa: PLC0415
        node = shutil.which("node")
        self.assertTrue(node, "node is needed to check run.mjs parses: a missing tool fails, never skips")
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "run.mjs")
            open(p, "w", encoding="utf-8").write(run)
            r = subprocess.run([node, "--check", p], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
