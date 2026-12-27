"""The example a kit starts is paid at an address whose key exists. The kits named the System Program for Solana and the burn
address for EVM; nobody can be paid at either, so a kit run as written ended with a warning and earned no badge. Now a
step of the kit makes a fresh key for each run, keeps it in a file of the job's temporary folder, and passes on its address.

The step is taken out of the generated file and run here, and each address is computed a second time from the kept key, by the
arithmetic below and not by the library the step used. What is not on this machine is run in the kit's own pinned image by
test_each_kits_key_step_runs_in_its_pinned_image in tests/test_adoption_kits.py, which uses the same checks."""
from __future__ import annotations

import base64
import hashlib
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
from typing import Any

import yaml
from tests.our_files import our_files

from x402conf import harness
from x402conf.eip712 import keccak256
from x402conf.range import PAY_TO_EVM, PAY_TO_SVM
from x402conf.spec import b58decode

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import adoption_kits as AK  # noqa: E402

SEPOLIA, DEVNET = "eip155:84532", "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1"
IN_IMAGE = "tests.test_adoption_kits.AdoptionKits.test_each_kits_key_step_runs_in_its_pinned_image runs it in the kit's image"
LINE = re.compile(r"a throwaway key made for this run, kept in (\S+) until the job ends: (\S+)")
Point = tuple[int, int]


# ---------------- an address from its key, a second way ----------------
def base58(raw: bytes) -> str:
    n, out = int.from_bytes(raw, "big"), ""
    while n:
        n, r = divmod(n, 58)
        out = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"[r] + out
    return "1" * (len(raw) - len(raw.lstrip(b"\0"))) + out


def ed25519_public(seed: bytes) -> bytes:
    """RFC 8032, 5.1.5."""
    p = 2**255 - 19
    d = -121665 * pow(121666, -1, p) % p

    def add(a: Point, b: Point) -> Point:
        (x1, y1), (x2, y2) = a, b
        k = d * x1 * x2 * y1 * y2
        return ((x1 * y2 + x2 * y1) * pow(1 + k, -1, p) % p, (y1 * y2 + x1 * x2) * pow(1 - k, -1, p) % p)
    raw = bytearray(hashlib.sha512(seed).digest()[:32])
    raw[0] &= 248
    raw[31] = raw[31] & 127 | 64
    n, q = int.from_bytes(raw, "little"), (0, 1)
    at = (15112221349535400772501151409588531511454012693041857206046113283949847762202,
          46316835694926478169428394003475163141307993866256225615783033603165251855960)
    while n:
        if n & 1:
            q = add(q, at)
        at, n = add(at, at), n >> 1
    return (q[1] | (q[0] & 1) << 255).to_bytes(32, "little")


def evm_address(key: bytes) -> str:
    """The last 20 bytes of keccak-256 over the secp256k1 public key, in lower case."""
    p = 2**256 - 2**32 - 977

    def add(a: Point | None, b: Point) -> Point:
        if a is None:
            return b
        slope = (3 * a[0] ** 2 * pow(2 * a[1], -1, p) if a == b else (b[1] - a[1]) * pow(b[0] - a[0], -1, p)) % p
        x = (slope * slope - a[0] - b[0]) % p
        return x, (slope * (a[0] - x) - a[1]) % p
    n, q = int.from_bytes(key, "big"), None
    at = (0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798,
          0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8)
    while n:
        if n & 1:
            q = add(q, at)
        at, n = add(at, at), n >> 1
    assert q
    return "0x" + keccak256(q[0].to_bytes(32, "big") + q[1].to_bytes(32, "big"))[-20:].hex()


# ---------------- the kit's file ----------------
def steps(slug: str) -> list[dict[str, Any]]:
    text = (ROOT / "kits" / slug / "ci.yml").read_text(encoding="utf-8")
    return list(yaml.safe_load(text)["jobs"]["x402"]["steps"])


def key_step(slug: str) -> str:
    """The script of the step that makes the key: the one between the install and the suite's Action."""
    found = steps(slug)
    at = next(i for i, s in enumerate(found) if str(s.get("uses", "")).startswith("atsp-protocol/x402-conformance@"))
    inst = next(i for i, s in enumerate(found) if s.get("run") == AK.install_command(slug))
    own = [s["run"] for s in found[inst + 1:at] if "run" in s]
    if len(own) != 1:
        raise AssertionError(f"{slug}: {len(own)} steps between the install and the suite's step, not the one that makes a key")
    return str(own[0])


def start_line(slug: str) -> str:
    return str(steps(slug)[-1]["with"]["start"])


def passed_on(env_file: str) -> dict[str, str]:
    return dict(line.split("=", 1) for line in env_file.splitlines())


def check_run(t: unittest.TestCase, said: str, errors: str, env_file: str, files: dict[str, tuple[int, str]]) -> dict[str, str]:
    """One run of a key step, wherever it was run: files are the key files by path, each with its mode and its text.
    Returns the address by its chain."""
    lines = [LINE.fullmatch(x) for x in said.splitlines()]
    t.assertTrue(lines and all(lines), f"a line that is not the one it may print: {said}{errors}")
    printed = {m[1]: m[2] for m in lines if m}
    t.assertEqual(set(printed), set(files), "each key file is named, and no other file is left")
    out, secrets = {}, []
    for path, (mode, text) in files.items():
        t.assertEqual(mode, 0o600, path)
        if text.startswith("["):                      # the form the Solana command line keeps a key in: seed, public key
            raw = bytes(json.loads(text))
            t.assertEqual(len(raw), 64, path)
            t.assertEqual(raw[32:], ed25519_public(raw[:32]), path)
            chain, address, key = "solana", base58(raw[32:]), raw[:32]
            t.assertEqual(printed[path], address)
            secrets.append(base58(raw))
        else:
            t.assertRegex(text, r"\A0x[0-9a-f]{64}\Z")
            key = bytes.fromhex(text[2:])
            chain, address = "evm", printed[path]
            t.assertEqual(address.lower(), evm_address(key))
        secrets += [text, key.hex(), base58(key), base64.b64encode(key).decode().rstrip("="),
                    base64.urlsafe_b64encode(key).decode().rstrip("="), ", ".join(map(str, key)), ",".join(map(str, key))]
        out[chain] = address
    t.assertEqual(set(out), {"evm", "solana"})
    t.assertEqual(passed_on(env_file), {"PAY_TO_EVM": out["evm"], "PAY_TO_SOLANA": out["solana"]})
    for secret in secrets:
        t.assertNotIn(secret.lower(), (said + errors + env_file).lower(), "the key was shown")
    t.assertIsNone(harness._pay_to_warning({"scheme": "exact", "network": SEPOLIA, "payTo": out["evm"]}))
    t.assertIsNone(harness._pay_to_warning({"scheme": "exact", "network": DEVNET, "payTo": out["solana"]}))
    return out


# ---------------- in a kit's own image, for tests/test_adoption_kits.py ----------------
# The two run in the image as the job runs them: from the repository's root, the step with bash -e, the start line with sh.
STEP_IN_IMAGE = """export RUNNER_TEMP=/tmp/runner GITHUB_ENV=/tmp/env
mkdir /tmp/runner
bash -e -c "$STEP" > /tmp/out 2> /tmp/err || { cat /tmp/err >&2; exit 1; }
for f in /tmp/out /tmp/err /tmp/env /tmp/runner/*; do echo "$f $(stat -c %a "$f") $(base64 -w0 "$f")"; done"""
APP_IN_IMAGE = """export RUNNER_TEMP=/tmp/runner GITHUB_ENV=/tmp/env
mkdir /tmp/runner
bash -e -c "$STEP" || exit 1
set -a; . /tmp/env; set +a
exec sh -c "$START"
"""


def check_image_run(t: unittest.TestCase, said: str) -> dict[str, str]:
    """What STEP_IN_IMAGE printed, held to the same rules as a run on this machine."""
    rows = (r.split(" ") for r in said.splitlines())
    files = {p: (int(mode, 8), base64.b64decode(text).decode()) for p, mode, text in rows}
    out, err = files.pop("/tmp/out")[1], files.pop("/tmp/err")[1]
    return check_run(t, out, err, files.pop("/tmp/env")[1], files)


class KitPayTo(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="x402-kit-pay-to-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_the_second_way_gives_the_published_addresses(self) -> None:
        # RFC 8032, 7.1, test 1, and the address of the EVM key 1
        seed = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
        self.assertEqual(ed25519_public(seed).hex(), "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
        self.assertEqual(evm_address((1).to_bytes(32, "big")), "0x7e5f4552091a69125d5dfcb7b8c2659029395bdf")
        self.assertEqual(base58(bytes(32)), PAY_TO_SVM)
        self.assertEqual(b58decode(base58(b"\0" + seed)), b"\0" + seed)

    def test_no_kit_names_an_address_nobody_can_be_paid_at(self) -> None:
        dead = {PAY_TO_EVM.lower(), PAY_TO_SVM, "0x" + "0" * 40, *(a for v in harness.DEAD_PAY_TO.values() for a in v)}
        self.assertEqual(len(dead), 4)
        found = []
        for path in our_files(ROOT / "kits"):
            if path.is_file():
                text = path.read_text(encoding="utf-8")
                found += [f"{path.relative_to(ROOT)}: {a}" for a in sorted(dead) if a in text or a in text.lower()]
                self.assertNotIn("unspendable", text, str(path))
        self.assertEqual(found, [])

    def test_the_step_calls_only_what_its_kit_has_installed(self) -> None:
        for slug, k in AK.KITS.items():
            with self.subTest(kit=slug):
                script, example = key_step(slug), AK.IMAGES[slug]["example"]
                node = k["runtime"] == "node"
                first, call = script.split("\n")[:2]
                self.assertEqual(first, f"cd {example}")
                self.assertEqual(call, "node --input-type=commonjs -e '" if node else ".venv/bin/python -c '")
                self.assertEqual(script.count("'"), 2, "one program in one pair of quotes, and nothing after it")
                self.assertTrue(script.rstrip().endswith("'"))
                body = script.split("'")[1]
                if node:                              # Node's own modules, and viem from where @x402/evm has it
                    self.assertEqual(set(re.findall(r'(?:require|require\.resolve|\))\("([^"]+)"\)', body)),
                                     {"node:crypto", "node:fs", "node:module", "node:path", "@x402/evm", "viem/accounts"})
                else:                                 # in the example's uv.lock: x402[evm] and x402[svm] bring the two
                    compile(body, slug, "exec")
                    self.assertEqual(set(re.findall(r"(?m)^\s*(?:from|import) (\w+)", body)), {"os", "eth_account", "solders"})
                    self.assertTrue(AK.install_command(slug).endswith(f"cd {example} && uv sync --frozen --no-dev"))

    def test_the_start_line_reads_the_addresses_the_step_passes_on(self) -> None:
        for slug, k in AK.KITS.items():
            with self.subTest(kit=slug):
                (self.tmp / slug / AK.IMAGES[slug]["example"]).mkdir(parents=True)
                line = start_line(slug)
                command = "npm run dev" if k["runtime"] == "node" else ".venv/bin/python main.py"
                self.assertTrue(line.endswith(command), line)
                self.assertEqual(set(re.findall(r"\$(PAY_TO_[A-Z]+)", line)), set(re.findall(r"PAY_TO_[A-Z]+", key_step(slug))))
                r = subprocess.run(["/bin/sh", "-c", line[:-len(command)] + "/usr/bin/env"], capture_output=True, text=True,
                                   cwd=self.tmp / slug, env={"PAY_TO_EVM": "0xe", "PAY_TO_SOLANA": "s",
                                                             "X402_FACILITATOR_URL": "http://127.0.0.1:1"})
                self.assertEqual(r.returncode, 0, r.stderr)
                got = passed_on(r.stdout)
                self.assertEqual((got.get("EVM_ADDRESS"), got.get("SVM_ADDRESS"), got.get("FACILITATOR_URL")),
                                 ("0xe", "s", "http://127.0.0.1:1"))

    # -------- the step, run --------
    def one_run(self, slug: str, work: Path, path: str) -> dict[str, str]:
        temp = Path(tempfile.mkdtemp(prefix="runner-", dir=self.tmp))
        env_file = self.tmp / f"{temp.name}.env"
        script = self.tmp / f"{slug}.sh"
        script.write_text(key_step(slug), encoding="utf-8")
        r = subprocess.run(["/bin/bash", "-e", str(script)], capture_output=True, text=True, cwd=work, timeout=120,
                           env={"PATH": path, "RUNNER_TEMP": str(temp), "GITHUB_ENV": str(env_file)})
        self.assertEqual(r.returncode, 0, r.stderr)
        files = {str(p): (stat.S_IMODE(p.stat().st_mode), p.read_text(encoding="utf-8")) for p in temp.iterdir()}
        return check_run(self, r.stdout, r.stderr, env_file.read_text(encoding="utf-8"), files)

    def two_runs(self, slug: str, work: Path, path: str) -> None:
        one, two = self.one_run(slug, work, path), self.one_run(slug, work, path)
        for chain in one:
            self.assertNotEqual(one[chain], two[chain], f"{slug}: the same {chain} address on two runs")

    def test_the_step_of_the_node_kits_makes_a_key_that_owns_its_address(self) -> None:
        scripts = {s: key_step(s) for s, k in AK.KITS.items() if k["runtime"] == "node"}
        self.assertEqual(set(scripts), {"express", "hono", "core"})
        node, evm = shutil.which("node"), ROOT / "ts/node_modules/@x402/evm"
        self.assertTrue(node, "node is needed: a missing tool fails, never skips")
        if not evm.exists():
            self.skipTest(f"ts/node_modules is not installed here; {IN_IMAGE}")
        only = self.tmp / "bin"                       # nothing else can be called: this folder is the whole PATH
        only.mkdir()
        (only / "node").symlink_to(os.path.realpath(str(node)))
        for slug in scripts:
            with self.subTest(kit=slug):
                at = self.tmp / slug / AK.IMAGES[slug]["example"]
                (at / "node_modules/@x402").mkdir(parents=True)
                (at / "package.json").write_text('{"type": "module"}', encoding="utf-8")   # as each example's is
                (at / "node_modules/@x402/evm").symlink_to(evm.resolve())   # and viem is not beside it, as with pnpm
                self.two_runs(slug, self.tmp / slug, str(only))

    def test_the_step_of_the_python_kits_makes_a_key_that_owns_its_address(self) -> None:
        scripts = {s: key_step(s) for s, k in AK.KITS.items() if k["runtime"] == "python"}
        self.assertEqual(set(scripts), {"python", "fastapi"})
        absent = [m for m in ("eth_account", "solders") if find_spec(m) is None]
        if absent:
            self.skipTest(f"{' and '.join(absent)} not installed here; {IN_IMAGE}")
        for slug in scripts:
            with self.subTest(kit=slug):
                own = self.tmp / slug / AK.IMAGES[slug]["example"] / ".venv/bin/python"
                own.parent.mkdir(parents=True)
                own.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n', encoding="utf-8")
                own.chmod(0o755)
                self.two_runs(slug, self.tmp / slug, "/nowhere")


if __name__ == "__main__":
    unittest.main()
