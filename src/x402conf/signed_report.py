"""XC-396: a report signed by the project that ran it, with its own CI's identity, and the check of such a signature.

The Action's input `sign-report` signs each results file of the run as it is (GitHub artifact attestations, Sigstore): the
job's identity, a key made for that one signature and dropped with it. `to_sign` says which files, and refuses one without
the evidence block (XC-387), because nobody could tell what produced it.
`verify_signature` asks GitHub's own `gh` tool about a report somebody was given. gh does the cryptography; what it answers is
read back here field by field, so that a pass never rests on an exit code alone. No signature is a certification."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from . import evidence as EV

# Each results file with the Action's word that this run was asked for it; offline.json is the suite's test of itself.
RESULTS = {"live.json": "X402C_WANT_LIVE", "resource-402.json": "X402C_WANT_402", "resource-server.json": "X402C_WANT_PROBE"}
ISSUER = "https://token.actions.githubusercontent.com"
REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+")
SHA = re.compile(r"[0-9a-f]{40}")
NOT_PROVEN = ("What a signature does not prove: that the results were not altered inside the project's own CI before they were "
              "signed, or that the service behaves the same today. It says who made this file, not that the run passed, and it "
              "is no certification.")


# ---------------- what is signed ----------------
def block_problems(doc: Any) -> list[str]:
    found = EV.blocks(doc)
    if not found:
        return ["it has no evidence block, so nobody could tell what produced it"]
    out = [f"its evidence block has no {m}" for b in found for m in EV.MEMBERS if m not in b]
    return list(dict.fromkeys(out + EV.without(doc)))


def to_sign(folder: str, asked: Mapping[str, str]) -> tuple[list[str], list[str]]:
    """The results files of this run that may be signed, and what is wrong. One wrong file and none is signed. A folder can
    be used again: a file this run was not asked for is another run's, and is never signed."""
    files, bad = [], []
    for name, word in RESULTS.items():
        path = os.path.join(folder, name)
        if asked.get(word) != "true":
            continue
        if not os.path.exists(path):
            bad.append(f"{name}: this run was asked for it and left none")
            continue
        try:
            doc = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            bad.append(f"{name}: it is not JSON, so the run that wrote it did not finish")
            continue
        bad += [f"{name}: {p}" for p in block_problems(doc)]
        files.append(path)
    if not files and not bad:
        bad.append("this run was asked for no report: set resource-url, resources, advertised or facilitators")
    return ([] if bad else files), bad


def action_sign(env: Mapping[str, str] | None = None) -> int:
    """The Action's step before the signature: the files to sign as the output `reports`, or an error that says why not."""
    e = os.environ if env is None else env
    files, bad = to_sign(e.get("X402C_DIR", "x402-conformance"), e)
    for b in bad:
        print(f"::error title=x402 Conformance::sign-report: not signed: {b}")
    if bad:
        return 1
    folder = e.get("X402C_DIR", "x402-conformance")
    for name, word in RESULTS.items():
        if e.get(word) != "true" and os.path.exists(os.path.join(folder, name)):
            print(f"::warning title=x402 Conformance::sign-report: {name} is not of this run, so it is not signed")
    if e.get("GITHUB_OUTPUT"):
        with open(e["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write("reports<<X402C_REPORTS\n" + "\n".join(files) + "\nX402C_REPORTS\n")
    print("sign-report: signed as they are, whatever they found: " + ", ".join(files))
    return 0


# ---------------- the check of a signature ----------------
def _said(text: str) -> str:
    """gh's own last line, for a person: one line, no control characters."""
    lines = [" ".join(re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", ln).split()) for ln in text.splitlines()]
    return next((ln[:300] for ln in reversed(lines) if ln), "nothing")


def _signer(answer: Any, digest: str, repo: str) -> list[dict[str, str]]:
    """Who signed exactly this file, from each certificate gh verified: only one of that repository, issued to a GitHub
    workflow, on a runner that GitHub hosts."""
    out = []
    for x in answer if isinstance(answer, list) else []:
        r = x.get("verificationResult") if isinstance(x, dict) else None
        r = r if isinstance(r, dict) else {}
        cert = (r.get("signature") or {}).get("certificate") or {}
        subjects = (r.get("statement") or {}).get("subject") or []
        uri = str(cert.get("buildSignerURI") or "")
        if (any(isinstance(s, dict) and (s.get("digest") or {}).get("sha256") == digest for s in subjects)
                and cert.get("issuer") == ISSUER and cert.get("runnerEnvironment") == "github-hosted"
                and str(cert.get("sourceRepositoryURI")).lower() == f"https://github.com/{repo}".lower()
                and SHA.fullmatch(str(cert.get("sourceRepositoryDigest"))) and uri.startswith("https://github.com/")):
            out.append({"repository": str(cert["sourceRepositoryURI"])[len("https://github.com/"):],
                        "commit": str(cert["sourceRepositoryDigest"]), "workflow": uri[len("https://github.com/"):]})
    return out


def verify_signature(path: str, repo: str, commit: str | None = None) -> tuple[int, list[str]]:
    """The exit code (0 only when the signature holds, 1 not verified, 2 a wrong question) and the lines to print."""
    if not REPO.fullmatch(repo) or (commit is not None and not SHA.fullmatch(commit)):
        return 2, ["not verified: give --repo OWNER/NAME and, when a commit is expected, its 40 hexadecimal digits"]
    try:
        raw = Path(path).read_bytes()
    except OSError as e:
        return 2, [f"not verified: {path} could not be read ({e.strerror})"]

    def no(why: str) -> tuple[int, list[str]]:
        return 1, [f"not verified: {why}", NOT_PROVEN]

    try:
        bad = block_problems(json.loads(raw))
    except ValueError:
        bad = ["it is not JSON"]
    if bad:
        return no(f"this file is no report as the suite writes one: {bad[0]}")
    full = os.path.abspath(path)   # so that a file name that starts with - is no option of gh
    args = ["gh", "attestation", "verify", full, "--repo", repo, "--deny-self-hosted-runners", "--format", "json"]
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=180, check=False)
    except FileNotFoundError:
        return no("GitHub's gh tool is not installed here, and it is what checks the signature (https://cli.github.com)")
    except (OSError, subprocess.SubprocessError) as e:
        return no(f"gh gave no answer ({type(e).__name__})")
    if p.returncode:
        return no(f"gh found no signature over exactly this file from {repo} on a runner that GitHub hosts. It says: "
                  + _said(p.stderr))
    try:
        found = _signer(json.loads(p.stdout), hashlib.sha256(raw).hexdigest(), repo)
    except (ValueError, AttributeError, TypeError):
        found = []
    if not found:
        return no("what gh answered names no signature over this file by that repository on a runner that GitHub hosts")
    held = [s for s in found if commit in (None, s["commit"])]
    if not held:
        return no(f"it is signed at commit {', '.join(sorted({s['commit'] for s in found}))}, not at {commit}")
    s = held[0]
    return 0, ["verified: exactly this file was signed",
               f"  by the repository  {s['repository']}", f"  at the commit      {s['commit']}",
               f"  with the workflow  {s['workflow']}",
               "The commit is the signature's word: the report itself names no commit of the project"
               + (", and it is the one you gave." if commit else ". If you expect one, give it with --commit."),
               NOT_PROVEN]
