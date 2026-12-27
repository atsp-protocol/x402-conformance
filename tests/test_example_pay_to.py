"""Our example shops are paid at the reader's own address. They were paid at the address the x402 specification prints in its
examples, and on Solana at addresses nobody holds or at a program's: whoever copied one sold for somebody else. Now each takes
PAY_TO_EVM or PAY_TO_SOLANA; without it, it makes a key, keeps it in a file and names both, or it stops and asks.

ts/test/pay-to.test.ts holds the same for the TypeScript examples (ts/example/pay-to.ts), and tests/test_payment_record.py for
the two shops of examples/payment-record. Each address is computed here a second time from the kept key (test_kit_pay_to.py)."""
from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path

import yaml

from x402conf import harness

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))

from test_kit_pay_to import base58, ed25519_public, evm_address  # noqa: E402

SEPOLIA, DEVNET = "eip155:84532", "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1"
# 9xQe... is the program id of the Serum DEX on Solana's main network, by its makers' own list ("Program Deployments" in
# https://github.com/project-serum/serum-dex/blob/master/README.md, read on 24 December 2026):
# a program, and no wallet of a shop.
NOT_A_SHOPS = {"9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin", "1" * 31 + "2", "1" * 31 + "3", "1" * 32, "0x" + "0" * 40,
               *(a for listed in (harness.DEAD_PAY_TO, harness.SPEC_EXAMPLE_PAY_TO) for v in listed.values() for a in v)}
# The harnesses of `x402conf parity`: no shops, they answer the suite's own vectors.
HARNESSES = ("examples/python/parity_harness.py", "examples/go/parity/")
LINE = re.compile(r"pay-to: (\S+), a new address made for this run\. Its key is in (\S+)\. To be paid at your own address, set "
                  r"(PAY_TO_\w+)=<your address>\.\n")


def example_files() -> list[Path]:
    out = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "ts/example", "examples"], cwd=ROOT, check=True,
                         capture_output=True, text=True).stdout.split()
    return [ROOT / p for p in out if not p.startswith(HARNESSES) and not p.endswith(("package-lock.json", "go.sum"))]


class ExamplePayTo(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="x402-example-"))
        self.addCleanup(shutil.rmtree, self.dir, True)

    def start(self, argv: list[str], **env: str) -> subprocess.CompletedProcess[str]:
        kept = self.dir / "kept"
        kept.mkdir(exist_ok=True)
        clean = {k: v for k, v in os.environ.items() if not k.startswith("PAY_TO_")}
        return subprocess.run(argv, cwd=self.dir, env={**clean, "TMPDIR": str(kept), **env}, capture_output=True, text=True,
                              timeout=120)

    def test_no_example_is_paid_at_an_address_that_is_not_the_readers(self) -> None:
        files, found = example_files(), []
        self.assertGreater(len(files), 60)
        for path in files:
            text = path.read_text(encoding="utf-8")
            for a in re.findall(r"""(?:payTo|PayTo|pay_to|PAY_TO|PAYTO)\w*["']?\s*(?::=|[:=])([^;\n]*)""", text):
                found += [f"{path.relative_to(ROOT)}: {b}" for b in re.findall(r"[1-9A-HJ-NP-Za-km-z0]{32,44}", a)
                          if b in NOT_A_SHOPS or b.lower() in NOT_A_SHOPS]
        self.assertEqual(found, [])

    def check(self, network: str, argv: list[str]) -> None:
        """Your own address is taken as it is; without one the line, the file and its key belong together."""
        name = "PAY_TO_EVM" if network == SEPOLIA else "PAY_TO_SOLANA"
        p = self.start(argv, **{name: "yours"})
        self.assertEqual((p.returncode, p.stdout.split(), p.stderr), (0, ["yours", "yours"], ""))
        self.assertEqual(list((self.dir / "kept").iterdir()), [])
        p = self.start(argv)
        self.assertEqual(p.returncode, 0, p.stderr)
        said = LINE.fullmatch(p.stderr)
        assert said, p.stderr
        (path,) = (self.dir / "kept").iterdir()
        self.assertEqual((said[1], os.path.realpath(said[2]), said[3]), (p.stdout.split()[0], os.path.realpath(path), name))
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        kept = path.read_text(encoding="utf-8")
        self.assertNotIn(kept, p.stdout + p.stderr)
        if network == SEPOLIA:
            self.assertRegex(kept, r"\A0x[0-9a-f]{64}\Z")
            self.assertEqual(evm_address(bytes.fromhex(kept[2:])), said[1].lower())
        else:
            numbers = bytes(json.loads(kept))
            self.assertEqual((len(numbers), numbers[32:]), (64, ed25519_public(numbers[:32])))
            self.assertEqual(base58(numbers[32:]), said[1])
        self.assertIsNone(harness._pay_to_warning({"scheme": "exact", "network": network, "payTo": said[1]}))
        path.unlink()

    @unittest.skipUnless(shutil.which("node") and (ROOT / "ts/node_modules/viem").exists(), "node or its packages are missing")
    def test_express_and_hono_make_an_address_whose_key_is_kept(self) -> None:
        copies = [(ROOT / f"examples/{k}/pay-to.mjs").read_bytes() for k in ("express", "hono")]
        self.assertEqual(copies[0], copies[1], "each folder is copied alone, so each has the file, and it is the same")
        (self.dir / "pay-to.mjs").write_bytes(copies[0])
        (self.dir / "node_modules").symlink_to(ROOT / "ts" / "node_modules")
        for network in (SEPOLIA, DEVNET):
            with self.subTest(network=network):
                self.check(network, ["node", "--input-type=module", "-e", "const { payToFor } = await import('./pay-to.mjs');"
                                     f"const a = payToFor('{network}'); console.log(a); console.log(a);"])

    def test_the_python_examples_have_the_same_file(self) -> None:
        self.assertEqual(len({(ROOT / f"examples/{k}/pay_to.py").read_bytes() for k in ("fastapi", "flask", "python")}), 1)

    @unittest.skipUnless(find_spec("eth_account") and find_spec("solders"), "the packages of the examples are missing")
    def test_the_python_examples_make_an_address_whose_key_is_kept(self) -> None:
        shutil.copy(ROOT / "examples/python/pay_to.py", self.dir)
        for network in (SEPOLIA, DEVNET):
            with self.subTest(network=network):
                self.check(network, [sys.executable, "-c", "import sys; sys.path.insert(0, '.'); from pay_to import pay_to_for;"
                                     f"print(pay_to_for('{network}')); print(pay_to_for('{network}'))"])

    @unittest.skipUnless(shutil.which("node"), "node is missing")
    def test_next_stops_at_the_start_without_an_address(self) -> None:
        for name in ("pay-to.mjs", "next.config.mjs"):
            shutil.copy(ROOT / "examples/next" / name, self.dir)
        load = ["node", "--input-type=module", "-e", "await import('./next.config.mjs');"
                "console.log((await import('./pay-to.mjs')).payTo)"]
        for network, name, where in ((DEVNET, "PAY_TO_SOLANA", "Solana devnet"), (SEPOLIA, "PAY_TO_EVM", "Base Sepolia")):
            with self.subTest(network=network):
                p = self.start(load, EXAMPLE_NETWORK=network)
                self.assertNotEqual(p.returncode, 0)
                self.assertIn(f"Set {name} to your own address on {where}: this shop is paid there.", p.stderr)
                p = self.start(load, EXAMPLE_NETWORK=network, **{name: "yours"})
                self.assertEqual((p.returncode, p.stdout.strip()), (0, "yours"), p.stderr)
        route = (ROOT / "examples/next/app/api/paid/route.js").read_text(encoding="utf-8")
        self.assertIn('import { payTo } from "../../../pay-to.mjs";', route)

    def test_every_job_that_starts_an_example_gives_it_an_address(self) -> None:
        starts = re.compile(r"dist/example/[\w-]+\.js|_server\.py|quickstart\.sh|check_pytest_plugin\.py")
        seen = 0
        for path in sorted((ROOT / ".github/workflows").glob("*.yml")):
            for name, job in yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"].items():
                for step in job.get("steps", []):
                    text = str(step.get("run", "")) + "\n" + str((step.get("with") or {}).get("start", ""))
                    text = re.sub(r"(?m)^\s*cp .*$", "", text)
                    if not starts.search(text):
                        continue
                    seen += 1
                    env = {**(job.get("env") or {}), **(step.get("env") or {})}
                    with self.subTest(workflow=path.name, job=name, step=step.get("name")):
                        self.assertTrue({"PAY_TO_EVM", "PAY_TO_SOLANA"} <= set(env))
                        for run in re.findall(r"docker run(?:.*\\\n)*.*", text):
                            self.assertIn("-e PAY_TO_SOLANA ", run)
        self.assertGreater(seen, 15)

    def test_a_workflow_that_copies_an_example_copies_its_pay_to_beside_it(self) -> None:
        # pay-to.js is copied away from ts/node_modules, so its packages stand by name in that project's install: npm may lay
        # one that only @x402/evm asks for under @x402/evm, where the copy can't find it.
        source = (ROOT / "ts/example/pay-to.ts").read_text(encoding="utf-8")
        pinned = json.loads((ROOT / "ts/package.json").read_text(encoding="utf-8"))["devDependencies"]
        needs = {f"{m}@{pinned[m]}" for m in re.findall(r'(?m)^import .* from "(?!node:|\.)((?:@[^/"]+/)?[^/"]+)', source)}
        self.assertTrue(needs)
        for name in ("impl-matrix.yml", "compat-matrix.yml"):
            text = (ROOT / ".github/workflows" / name).read_text(encoding="utf-8")
            copies = re.findall(r'cp "\S+/\w+-server\.js" \w+-server\.mjs\n\s*(.*)', text)
            self.assertEqual(copies, ['cp "$GITHUB_WORKSPACE/ts/dist/example/pay-to.js" pay-to.js'] * 5, name)
            self.assertEqual(text.count("npm init -y >/dev/null && npm pkg set type=module\n"), 5, name)
            installs = re.findall(r"(?m)^ *npm install (.*@x402/.*)$", text)
            self.assertEqual(len(installs), 5, name)
            for line in installs:
                self.assertLessEqual(needs, set(line.split()), name)

    def test_the_advertised_example_and_its_list_name_one_address_and_p4_says_nothing_of_it(self) -> None:
        rows = json.loads((ROOT / "examples/advertised/advertised.json").read_text(encoding="utf-8"))["rows"]
        server = (ROOT / "examples/advertised/server.py").read_text(encoding="utf-8")
        (address,) = {r["payTo"] for r in rows}
        self.assertIn(f'PAY_TO = "{address}"', server)
        self.assertIsNone(harness._pay_to_warning({"scheme": "exact", "network": SEPOLIA, "payTo": address}))


if __name__ == "__main__":
    unittest.main()
