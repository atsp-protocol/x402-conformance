#!/usr/bin/env python3
"""Verify a tier-2 attestation (XC-98): the queue verifies a project's own full-suite run, it never runs it.

    python3 tools/attestation.py verify --file ATTESTATION.json --slug SLUG --gh-json VERIFY.json
                                        [--now ISO] [--root DIR] [--apply]
    python3 tools/attestation.py verify --suite (--file RUN.json | --file-env VAR) (--slug SLUG | --row-file ROW.json)
                                        [--expect-commit SHA] [--out VERIFIED.json] [--now ISO] [--root DIR] [--apply]
    python3 tools/attestation.py output --file RUN.json
    python3 tools/attestation.py check [--root DIR]

--suite verifies a run.json signed by the suite's own reusable workflow (.github/workflows/conformance.yml, XC-168):
it runs gh attestation verify with --repo <the row's repository>, --signer-workflow <the suite's workflow>,
--signer-digest <the pinned commit> and --deny-self-hosted-runners, and records the signer as 'suite-workflow' only
when that passes; anything else is recorded as 'project-workflow'. --file-env reads the run.json base64-encoded from
an environment variable (the reusable workflow's run_json output, written by output). --expect-commit stands in for
the pinned commit until a release is pinned; tools/auto_listing.py's label and merge paths never pass it. With --out
the verified record is written there; with --apply it goes to matrix/attestations/<slug>.json and the row links it.
Passing only (XC-165) holds here too: a run.json with a check that did not pass (fail, warn or any other status, not
run excepted) is refused first with NOT_LISTED and exit code 3, and nothing is written; check asks for its withdrawal.
output appends run_json=<base64 of RUN.json> to the file $GITHUB_OUTPUT names, and prints nothing of it.

ATTESTATION.json is what the Action writes with `attest: true` (src/x402conf/tiers.py) in the project's own CI, on a
release. VERIFY.json is the output of
`gh attestation verify ATTESTATION.json --repo <row repo> --source-digest <commit> --format json`, which checks the
Sigstore signature (GitHub artifact attestations, the job's OIDC identity) against the transparency log. On top of
it this tool refuses, and writes nothing, unless:

  - the attestation is for this row, and its vendor repository is the row's repository
  - it was made on a release tag (ref_type tag). There is no end date: a project's own signed run is verified and
    listed after its free program as inside it (XC-409)
  - the signed subject is this exact file (sha256), and the signing identity is GitHub Actions OIDC for a workflow in
    the row's repository at the attested commit, tag and run
  - every check of the pinned suite (matrix/queue/suite.json) is present with pass, fail, warn or not_applicable, and
    each not_applicable has a reason; a not_run check is an applicable check that is missing
  - nothing in it looks like an email or a secret
  - passing only (XC-165): every check it ran passed. A fail, a warning or any other status refuses it first, with
    the single line NOT_LISTED and exit code 3, before any other message, so no check id or count is printed; with
    no passing check at all it refuses with NO_RUN. The results go to the project privately.

The suite must be the pinned release: its version, and its tag, commit or major tag (v1) as the ref. When it is
not, the attestation is still recorded and the row shows the suite version it was tested with (suite_status
'earlier'; XC-213, never shamed). With --apply the verified
attestation is written to matrix/attestations/<slug>.json, the row becomes tier 2 (Full suite (self-hosted)) and the
matrix is regenerated; a pull request then goes up for review. check validates the committed attestations against their rows.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
from x402conf import tiers as T  # noqa: E402

ROWS = "matrix/rows"
OUT = "matrix/attestations"
PIN = "matrix/queue/suite.json"
NUMBERS = "matrix/repository-numbers.json"
VERIFIED = "x402-conformance.verified-attestation/1"
ISSUER = "https://token.actions.githubusercontent.com"
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
SECRET = re.compile(r"(?i)\b[0-9a-f]{64}\b|-----BEGIN|\bmnemonic\b|\bseed phrase\b|\bprivate key\b|\bsk_live_")
SHA = re.compile(r"^[0-9a-f]{40}$")
NOT_LISTED = "not listed: a check failed; results go to the project privately"
NO_RUN = "not listed: no check ran"
REFUSED_NOT_PASSING = 3
SUITE_RUN = "x402-conformance.suite-run/1"
SIGNER_WORKFLOW = "atsp-protocol/x402-conformance/.github/workflows/conformance.yml"
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
MAX_RUN = 1 << 20


def load(path: str) -> object:
    return json.load(open(path, encoding="utf-8"))


def repo_of(row: dict[str, object]) -> str:
    return str(row.get("repo") or "").rstrip("/").removeprefix("https://github.com/")


def number_problem(row: dict[str, object], number: object, owner: object, root: str) -> str | None:
    """XC-446: why a repository with these numbers is not the row's, or None. A row the bot made holds its number itself
    (repo_id, and its owner's, owner_id); every other one has an entry in matrix/repository-numbers.json, and without one no
    program touches it."""
    slug, given = str(row.get("slug")), (str(number or ""), str(owner or ""))
    if isinstance(row.get("repo_id"), int):
        if given[0] != str(row["repo_id"]):
            return f"{slug}: another repository than the row's (its number differs)"
        if isinstance(row.get("owner_id"), int) and given[1] != str(row["owner_id"]):
            return f"{slug}: the repository has moved to another owner, so the row waits for a person"
        return None
    try:
        book = load(os.path.join(root, NUMBERS))
    except (OSError, ValueError):
        return f"{NUMBERS} can't be read, so no run counts for {slug}"
    e = book.get(slug) if isinstance(book, dict) else None
    if not isinstance(e, dict):
        return f"{slug} has no entry in {NUMBERS}, so no program changes the row: a person adds it"
    if given[0] != str(e.get("repository_number")):
        return f"{slug}: another repository than the row's (its number differs)"
    if given[1] != str(e.get("owner_number")):
        return f"{slug}: the repository has moved to another owner, so the row waits for a person"
    return None


def numbers_on_github(repo: str) -> tuple[str, str]:
    """The repository's number and its owner's, as GitHub has them now; empty where it doesn't say."""
    try:
        p = subprocess.run(["gh", "api", f"repos/{repo}"], capture_output=True, text=True, timeout=60)
        d = json.loads(p.stdout) if p.returncode == 0 else {}
        return str(d["id"]), str(d["owner"]["id"])
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
        return "", ""


def has_number(row: dict[str, object], root: str) -> bool:
    """Whether the row is bound to a repository's number: its own (a row the bot made) or its entry's."""
    try:
        book = load(os.path.join(root, NUMBERS))
    except (OSError, ValueError):
        book = {}
    return isinstance(row.get("repo_id"), int) or (isinstance(book, dict) and isinstance(book.get(str(row.get("slug"))), dict))


def hint(row: dict[str, object], root: str) -> str | None:
    """What a tool that made this row says to the person who adds it: the entry, when there is none yet."""
    if has_number(row, root):
        return None
    slug = str(row.get("slug"))
    number, owner = numbers_on_github(repo_of(row))
    if not number:
        return f"{slug} has no entry in {NUMBERS}, and GitHub didn't say its numbers: gh api repos/{repo_of(row)}"
    return entry_to_add(slug, repo_of(row), number, owner)


def entry_to_add(slug: str, repo: str, number: object, owner: object) -> str:
    """The entry for a person to add, printed and never written (XC-446)."""
    e = {"repository": repo, "repository_number": int(str(number)), "owner_number": int(str(owner))}
    return f"add to {NUMBERS}: {json.dumps(slug)}: {json.dumps(e)}"


def suite_status(att: dict[str, object], pin: dict[str, object]) -> str:
    s = att.get("suite") if isinstance(att.get("suite"), dict) else {}
    tag = str(pin.get("tag") or "")
    refs = {tag, str(pin.get("commit") or ""), tag.split(".")[0]} - {""}  # the release, its commit, or its major tag
    ok = (tag and s.get("repository") == pin.get("repository")  # type: ignore[union-attr]
          and s.get("ref") in refs  # type: ignore[union-attr]
          and str(s.get("version")) == str(pin.get("version")))  # type: ignore[union-attr]
    return "current" if ok else "earlier"


def passing(att: object) -> str:
    """'' when every check in the attestation passed or does not apply (a not_run check is left to structure(), which
    counts it as missing), else the one neutral line to print. Fail-closed: any other status, or an entry that is not
    an object, is not a pass."""
    res = att.get("results") if isinstance(att, dict) else None
    if not isinstance(res, dict):
        return ""  # not an attestation: structure() refuses it
    st = [e.get("status") if isinstance(e, dict) else None for e in T.for_listing(res).values()]   # XC-345
    if any(s not in ("pass", "not_applicable", "not_run") for s in st):
        return NOT_LISTED
    return "" if "pass" in st else NO_RUN


def structure(att: object, row: dict[str, object], pin: dict[str, object]) -> tuple[list[str], list[str]]:
    """Problems with the document itself, and the applicable checks it is missing."""
    if not isinstance(att, dict) or att.get("schema") != T.ATTESTATION_FORMAT:
        return [f"not an x402-conformance attestation ({T.ATTESTATION_FORMAT})"], []
    bad: list[str] = []
    v = att.get("vendor") if isinstance(att.get("vendor"), dict) else {}
    if att.get("row") != row.get("slug"):
        bad.append(f"the attestation is for row {att.get('row')!r}, not {row.get('slug')!r}")
    if v.get("repository") != repo_of(row):  # type: ignore[union-attr]
        bad.append(f"the attestation is from {v.get('repository')!r}, not the row's repository {repo_of(row)!r}")  # type: ignore[union-attr]
    if v.get("ref_type") != "tag" or not v.get("ref"):  # type: ignore[union-attr]
        bad.append("the attestation must come from a release (a tag), not a branch")
    if not SHA.match(str(v.get("commit") or "")):  # type: ignore[union-attr]
        bad.append("the attestation has no 40-hex vendor commit")
    if not str(v.get("run_id") or "").isdigit():  # type: ignore[union-attr]
        bad.append("the attestation has no run id")
    text = json.dumps(att)
    if EMAIL.search(text) or SECRET.search(text.replace(str(v.get("commit") or "-"), "")):  # type: ignore[union-attr]
        bad.append("the attestation has an email address or something that looks like a secret")
    res = att.get("results") if isinstance(att.get("results"), dict) else {}
    missing: list[str] = []
    for cid in pin.get("checks") or []:  # type: ignore[union-attr]
        if not T.decides_listing(cid):
            continue  # XC-345: an attestation made before the id existed lacks it, and a later one is not judged by it
        e = res.get(cid)  # type: ignore[union-attr]
        st = e.get("status") if isinstance(e, dict) else None
        if st not in T.STATUSES or st == "not_run":
            missing.append(str(cid))
        elif st == "not_applicable" and not T.REASON.match(str(e.get("reason") or "")):  # type: ignore[union-attr]
            bad.append(f"{cid} is not applicable without a reason")
    extra = sorted(set(res) - set(pin.get("checks") or []))  # type: ignore[arg-type]
    if extra and suite_status(att, pin) == "current":
        bad.append(f"checks the pinned suite does not have: {', '.join(extra)}")
    return bad, missing


def identity(gh: object, att_path: str, att: dict[str, object], row: dict[str, object], root: str) -> list[str]:
    """The Sigstore verification gh made, read back: this file, GitHub's OIDC issuer, the row's repository, the
    attested commit, tag and run."""
    digest = hashlib.sha256(open(att_path, "rb").read()).hexdigest()
    v = att["vendor"]  # type: ignore[index]
    repo, commit, ref, run = v["repository"], v["commit"], v["ref"], str(v["run_id"])  # type: ignore[index]
    entries = gh if isinstance(gh, list) else []
    for e in entries:
        r = e.get("verificationResult") if isinstance(e, dict) else None
        if not isinstance(r, dict):
            continue
        cert = ((r.get("signature") or {}).get("certificate") or {})
        subj = ((r.get("statement") or {}).get("subject") or [])
        if not any(isinstance(s, dict) and (s.get("digest") or {}).get("sha256") == digest for s in subj):
            continue
        checks = {
            "issuer": cert.get("issuer") == ISSUER,
            "repository": cert.get("sourceRepositoryURI") == f"https://github.com/{repo}",
            "commit": cert.get("sourceRepositoryDigest") == commit,
            "tag": cert.get("sourceRepositoryRef") == f"refs/tags/{ref}",
            "run": re.search(rf"/{re.escape(repo)}/actions/runs/{re.escape(run)}(/|$)", str(cert.get("runInvocationURI") or ""))
            is not None,
        }
        failed = [k for k, ok in checks.items() if not ok]
        if not failed:   # XC-446: the name is the row's; now the numbers GitHub wrote into the certificate
            why = number_problem(row, cert.get("sourceRepositoryIdentifier"), cert.get("sourceRepositoryOwnerIdentifier"), root)
            return [why] if why else []
        return [f"the signing identity does not match the attestation: {', '.join(failed)}"]
    return ["no verified signature over this file: run gh attestation verify on it (GitHub artifact attestations)"]


def verify(opt: dict[str, str], root: str) -> tuple[dict[str, object] | None, list[str]]:
    slug = opt.get("--slug", "")
    rp = os.path.join(root, ROWS, f"{slug}.json")
    if not re.match(r"^[a-z0-9][a-z0-9-]{0,62}$", slug) or not os.path.isfile(rp):
        return None, [f"no listed row {slug!r}"]
    row = load(rp)
    pin = load(os.path.join(root, PIN))
    assert isinstance(row, dict) and isinstance(pin, dict)
    if not pin.get("tag"):
        return None, ["no suite release is pinned yet (matrix/queue/suite.json): nothing can be verified"]
    now = opt.get("--now", "")[:10]
    try:
        att = load(opt["--file"])
    except (OSError, ValueError, KeyError):
        return None, ["the attestation is missing or not JSON"]
    bad, missing = structure(att, row, pin)
    if missing:
        bad.append(f"incomplete: {len(missing)} applicable check(s) not run: {', '.join(missing[:20])}"
                   + (" ..." if len(missing) > 20 else "") + "; run them, or declare them not applicable with a reason")
    if not bad:
        try:
            gh = load(opt["--gh-json"])
        except (OSError, ValueError, KeyError):
            gh = None
        bad += identity(gh, opt["--file"], att, row, root)  # type: ignore[arg-type]
    if bad:
        return None, bad
    assert isinstance(att, dict)
    v = att["vendor"]
    doc: dict[str, object] = {
        "schema": VERIFIED, "slug": slug, "verified_at": now or None, "suite_status": suite_status(att, pin),
        "pinned": {k: pin.get(k) for k in ("tag", "commit", "version")},
        "identity": {"repository": v["repository"], "ref": v["ref"], "commit": v["commit"],
                     "workflow_ref": v.get("workflow_ref"),
                     "run": f"https://github.com/{v['repository']}/actions/runs/{v['run_id']}"},
        "summary": T.denominator(att["results"], T.TIER2),  # type: ignore[arg-type]
        "attestation": att,
    }
    return doc, []


def apply(doc: dict[str, object], root: str) -> int:
    slug = str(doc["slug"])
    os.makedirs(os.path.join(root, OUT), exist_ok=True)
    with open(os.path.join(root, OUT, f"{slug}.json"), "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1, sort_keys=True)
        f.write("\n")
    rp = os.path.join(root, ROWS, f"{slug}.json")
    row = load(rp)
    assert isinstance(row, dict)
    row["attestation"] = f"{OUT}/{slug}.json"
    row["tier"] = T.TIER2
    row["version"] = str(doc["identity"]["ref"]).lstrip("v")[:40]  # type: ignore[index]
    with open(rp, "w", encoding="utf-8") as f:
        json.dump(row, f, indent=1, ensure_ascii=False)
        f.write("\n")
    return subprocess.run([sys.executable, os.path.join(ROOT, "tools", "matrix_rows.py"), "--write", "--root", root]).returncode


def gh_verify(path: str, repo: str, commit: str) -> object:
    """gh attestation verify, pinned to the suite's workflow at one commit on a GitHub-hosted runner. Its output is
    parsed, never printed: None when it did not pass or could not run."""
    args = ["gh", "attestation", "verify", path, "--repo", repo, "--signer-workflow", SIGNER_WORKFLOW,
            "--signer-digest", commit, "--deny-self-hosted-runners", "--format", "json"]
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=180, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if p.returncode != 0:
        return None
    try:
        return json.loads(p.stdout)
    except ValueError:
        return None


def today_utc() -> str:
    from datetime import datetime, timezone  # noqa: PLC0415
    return datetime.now(timezone.utc).date().isoformat()


def accepted_entries(pin: dict[str, object], day: str, expect: str | None = None) -> list[dict[str, object]]:
    """The suite releases a run may be signed at (XC-210): the unexpired entries of suite.json's 'accepted' list, the
    pin first. With --expect-commit (the end-to-end workflow, before a pin), that one commit and any ref. A pin written
    before XC-210 has no list: its tag and commit stand alone, with no tag object."""
    if expect is not None:
        return [{"tag": None, "commit": expect, "tag_object": None, "v1_tag_object": None, "any_ref": True}]
    acc = pin.get("accepted")
    first = acc[0] if isinstance(acc, list) and acc and isinstance(acc[0], dict) else None
    if first is None or first.get("tag") != pin.get("tag") or first.get("commit") != pin.get("commit"):
        # No list, or one that is not about this pin (tools/pin_suite.py --check refuses that in the repository):
        # the pin's own commit stands alone, as before XC-210.
        c = pin.get("commit")
        return ([{"tag": pin.get("tag"), "commit": c, "tag_object": None, "v1_tag_object": None}]
                if isinstance(c, str) and SHA.match(c) else [])
    out = []
    for e in acc:
        if not isinstance(e, dict) or not isinstance(e.get("commit"), str) or not SHA.match(str(e["commit"])):
            continue
        until = e.get("until")
        if until is None or (isinstance(until, str) and until >= day):
            out.append(e)
    return out


def entry_digests(e: dict[str, object]) -> list[tuple[str, set[str] | None]]:
    """The signer digests one accepted release may carry, each with the refs a caller may have used to get it: the
    commit (a lightweight tag, the major tag or the full sha), the release tag object (that tag only) and the major
    tag's object (the major tag only). A branch ref is never in the set. None means any ref (--expect-commit only)."""
    commit = str(e["commit"])
    tag = e.get("tag") if isinstance(e.get("tag"), str) else None
    if e.get("any_ref"):
        return [(commit, None)]
    major = str(tag).split(".")[0] if tag else None
    refs_commit = {commit} | ({f"refs/tags/{tag}", f"refs/tags/{major}"} if tag else set())
    out: list[tuple[str, set[str] | None]] = [(commit, refs_commit)]
    if isinstance(e.get("tag_object"), str) and SHA.match(str(e["tag_object"])) and tag:
        out.append((str(e["tag_object"]), {f"refs/tags/{tag}"}))
    if isinstance(e.get("v1_tag_object"), str) and SHA.match(str(e["v1_tag_object"])) and major:
        out.append((str(e["v1_tag_object"]), {f"refs/tags/{major}"}))
    return out


def signer_facts(path: str, repo: str, entries: list[dict[str, object]], root: str) -> dict[str, object]:
    """Who signed this file, read back from the certificate gh verified: 'suite-workflow' only when gh passed with the
    suite's signer workflow at one of the accepted digests (XC-210: the commit, or the release's or the major tag's
    annotated tag object, since a caller at an annotated tag is signed with the tag object), the certificate's ref is
    one that digest allows, the subject is this file, the runner is GitHub-hosted and the source repository is repo;
    'project-workflow' otherwise. The matched release is returned as 'accepted'."""
    del root
    other: dict[str, object] = {"signer": "project-workflow"}
    if not re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", repo):
        return other
    try:
        digest = hashlib.sha256(open(path, "rb").read()).hexdigest()
    except OSError:
        return other
    prefix = f"https://github.com/{SIGNER_WORKFLOW}@"
    for e in entries:
        for dg, refs in entry_digests(e):
            found = gh_verify(path, repo, dg)
            for x in found if isinstance(found, list) else []:
                r = x.get("verificationResult") if isinstance(x, dict) else None
                if not isinstance(r, dict):
                    continue
                cert = (r.get("signature") or {}).get("certificate") or {}
                subj = (r.get("statement") or {}).get("subject") or []
                if not isinstance(cert, dict) or not any(
                        isinstance(sv, dict) and (sv.get("digest") or {}).get("sha256") == digest for sv in subj):
                    continue
                uri = str(cert.get("buildSignerURI") or "")
                ref = uri[len(prefix):] if uri.startswith(prefix) else None
                run = str(cert.get("runInvocationURI") or "")
                if (cert.get("issuer") == ISSUER and ref is not None and (refs is None or ref in refs)
                        and cert.get("buildSignerDigest") == dg
                        and cert.get("runnerEnvironment") == "github-hosted"
                        and cert.get("sourceRepositoryURI") == f"https://github.com/{repo}"):
                    ok_run = re.fullmatch(rf"https://github\.com/{re.escape(repo)}/actions/runs/[0-9]+(/attempts/[0-9]+)?", run)
                    return {"signer": "suite-workflow", "signer_digest": dg, "runner": "github-hosted",
                            "source_repository": repo, "run": run if ok_run else None,
                            "source_repository_number": str(cert.get("sourceRepositoryIdentifier") or "") or None,
                            "source_owner_number": str(cert.get("sourceRepositoryOwnerIdentifier") or "") or None,
                            "accepted": {"tag": e.get("tag"), "commit": e["commit"]}}
    return other


def read_run(opt: dict[str, str]) -> tuple[bytes | None, str]:
    """The run.json bytes, from --file or base64 from the variable --file-env names; never echoes the value."""
    if "--file-env" in opt:
        var = opt["--file-env"]
        if not re.fullmatch(r"X402_[A-Z0-9_]+", var):
            return None, "--file-env takes an X402_* variable name"
        try:
            data = base64.b64decode(os.environ.get(var, ""), validate=True)
        except (binascii.Error, ValueError):
            return None, f"{var} is not base64"
        return (data or None), f"{var} is empty"
    try:
        with open(opt.get("--file", ""), "rb") as f:
            return f.read(MAX_RUN + 1), ""
    except OSError:
        return None, "the run.json is missing"


def expected_version(root: str, pin: dict[str, object], commit: str, expect: str | None) -> str | None:
    if expect is None:
        return str(pin.get("version")) if pin.get("version") else None
    import pin_suite as P  # noqa: PLC0415
    return P.version_at(root, commit)


def verify_suite(run_path: str, slug: str, root: str, expect: str | None,
                 row: dict[str, object] | None = None, now: str = "") -> tuple[dict[str, object] | None, list[str]]:
    """Verify a run.json the suite's reusable workflow signed. The record keeps the signer facts, the suite status and
    the signed bytes; eligibility is tools/auto_listing.py's to decide."""
    if row is None:
        rp = os.path.join(root, ROWS, f"{slug}.json")
        if not SLUG.match(slug) or not os.path.isfile(rp):
            return None, [f"no listed row {slug!r}"]
        loaded = load(rp)
        row = loaded if isinstance(loaded, dict) else None
    if not isinstance(row, dict) or row.get("slug") != slug or not SLUG.match(slug):
        return None, ["the row file is not the row named"]
    pin = load(os.path.join(root, PIN))
    assert isinstance(pin, dict)
    if expect is not None and not SHA.match(expect):
        return None, ["--expect-commit takes a 40-hex commit"]
    commit = expect if expect is not None else str(pin.get("commit") or "")
    if not SHA.match(commit):
        return None, ["no suite release is pinned yet (matrix/queue/suite.json): nothing can be verified"]
    try:
        data = open(run_path, "rb").read(MAX_RUN + 1)
    except OSError:
        return None, ["the run.json is missing"]
    if len(data) > MAX_RUN:
        return None, ["the run.json is larger than 1 MiB"]
    try:
        text = data.decode("utf-8")
        run = json.loads(text)
    except ValueError:
        return None, ["the run.json is not JSON"]
    if not isinstance(run, dict):
        return None, ["the run.json is not an object"]
    gate = passing(run)
    if gate:
        return None, [gate]  # XC-165: one neutral line, no check id or count
    if EMAIL.search(text) or SECRET.search(text.replace(commit, "")):
        return None, ["the run.json has an email address or something that looks like a secret"]
    day = now[:10] or today_utc()
    entries = accepted_entries(pin, day, expect)
    facts = signer_facts(run_path, repo_of(row), entries, root)
    matched = facts.get("accepted") if isinstance(facts.get("accepted"), dict) else None
    if matched:  # XC-210: the run is judged against the release it was signed at, the pin or the one before it
        commit = str(matched["commit"])  # type: ignore[index]
    tag = matched.get("tag") if matched else pin.get("tag")  # type: ignore[union-attr]
    s = run.get("suite") if isinstance(run.get("suite"), dict) else {}
    version = (expected_version(root, pin, commit, expect) if expect is not None or tag == pin.get("tag")
               else str(tag)[1:] if isinstance(tag, str) and tag.startswith("v") else None)
    current = (s.get("repository") == pin.get("repository") and s.get("commit") == commit  # type: ignore[union-attr]
               and version is not None and str(s.get("version")) == version)  # type: ignore[union-attr]
    doc: dict[str, object] = {
        "schema": SUITE_RUN, "slug": slug, "verified_at": day, **facts,
        "suite_status": "current" if current else "earlier",
        "tested_with": tag if isinstance(tag, str) else None,
        "pinned": {"commit": commit, "version": version, "expected": expect is not None},
        "run_sha256": hashlib.sha256(data).hexdigest(), "run_json": text,
    }
    return doc, []


def apply_suite(doc: dict[str, object], root: str) -> int:
    try:
        run = json.loads(str(doc.get("run_json")))
    except ValueError:
        run = None
    gate = passing(run) if isinstance(run, dict) else NOT_LISTED
    if gate:
        print(f"attestation: {gate}")
        return REFUSED_NOT_PASSING
    slug = str(doc["slug"])
    os.makedirs(os.path.join(root, OUT), exist_ok=True)
    with open(os.path.join(root, OUT, f"{slug}.json"), "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1, sort_keys=True)
        f.write("\n")
    rp = os.path.join(root, ROWS, f"{slug}.json")
    row = load(rp)
    assert isinstance(row, dict)
    row["attestation"] = f"{OUT}/{slug}.json"
    row["tier"] = T.TIER1  # the package run grades the tier-1 checks; everything else needs the self-hosted run
    with open(rp, "w", encoding="utf-8") as f:
        json.dump(row, f, indent=1, ensure_ascii=False)
        f.write("\n")
    return subprocess.run([sys.executable, os.path.join(ROOT, "tools", "matrix_rows.py"), "--write", "--root", root]).returncode


def check_suite(name: str, doc: dict[str, object], row: dict[str, object]) -> list[str]:
    bad: list[str] = []
    text = str(doc.get("run_json") or "")
    try:
        run = json.loads(text)
    except ValueError:
        run = None
    if doc.get("slug") != row.get("slug") or not isinstance(run, dict) or run.get("row") != row.get("slug"):
        bad.append(f"{OUT}/{name}: the signed run.json is not this row's")
    gate = passing(run) if isinstance(run, dict) else ""
    if gate:
        bad.append(f"{OUT}/{name}: {gate}; withdraw the row (tools/matrix_withdraw.py)")
    if hashlib.sha256(text.encode("utf-8")).hexdigest() != doc.get("run_sha256"):
        bad.append(f"{OUT}/{name}: run_sha256 is not the hash of the recorded run.json")
    if doc.get("signer") not in ("suite-workflow", "project-workflow"):
        bad.append(f"{OUT}/{name}: no signer recorded")
    if EMAIL.search(text) or SECRET.search(text.replace(str((doc.get("pinned") or {}).get("commit") or "-"), "")):  # type: ignore[union-attr]
        bad.append(f"{OUT}/{name}: the run.json has an email address or something that looks like a secret")
    if row.get("attestation") != f"{OUT}/{name}" or row.get("tier") != T.TIER1:
        bad.append(f"{OUT}/{name}: the row does not link it as its tier-1 suite-workflow run")
    return bad


def output(opt: dict[str, str]) -> int:
    target = os.environ.get("GITHUB_OUTPUT", "")
    data, why = read_run({"--file": opt.get("--file", "")})
    if data is None or len(data) > MAX_RUN:
        print(f"attestation: {why or 'the run.json is larger than 1 MiB'}; no output written")
        return 1
    if not target:
        print("attestation: GITHUB_OUTPUT is not set; no output written")
        return 1
    with open(target, "a", encoding="utf-8") as f:
        f.write("run_json=" + base64.b64encode(data).decode("ascii") + "\n")
    print(f"attestation: run_json output written ({len(data)} bytes)")
    return 0


def main_suite(argv: list[str], opt: dict[str, str], root: str) -> int:
    expect = opt.get("--expect-commit", "") if "--expect-commit" in argv else None
    if expect is not None and "--apply" in argv:
        print("attestation: --expect-commit only verifies; it never applies")
        return 2
    data, why = read_run(opt)
    if data is None:
        print(f"attestation: {why}; refused, nothing written")
        return 1
    try:
        run = json.loads(data.decode("utf-8"))
    except ValueError:
        run = None  # verify_suite refuses it
    gate = passing(run) if isinstance(run, dict) else ""
    if gate:
        print(f"attestation: {gate}")  # XC-165: before any other message, no check id or count
        return REFUSED_NOT_PASSING
    row = None
    slug = opt.get("--slug", "")
    if "--row-file" in opt:
        try:
            r = load(opt["--row-file"])
        except (OSError, ValueError):
            r = None
        row = r if isinstance(r, dict) else {}
        slug = str(row.get("slug") or "")
    import tempfile  # noqa: PLC0415
    d = tempfile.mkdtemp(prefix="x402-att-")
    try:
        f = os.path.join(d, "run.json")
        with open(f, "wb") as fh:
            fh.write(data)
        doc, bad = verify_suite(f, slug, root, expect, row, opt.get("--now", ""))
    finally:
        import shutil  # noqa: PLC0415
        shutil.rmtree(d, ignore_errors=True)
    for b in bad:
        print(f"attestation: {b}")
    if doc is None:
        print("attestation: refused, nothing written")
        return 1
    print(f"attestation: {doc['slug']}: signer {doc['signer']}, suite {doc['suite_status']}")
    if "--out" in opt:
        with open(opt["--out"], "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=1, sort_keys=True)
            fh.write("\n")
    return apply_suite(doc, root) if "--apply" in argv else 0


def check(root: str) -> list[str]:
    bad: list[str] = []
    pin = load(os.path.join(root, PIN))
    assert isinstance(pin, dict)
    d = os.path.join(root, OUT)
    for name in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if not name.endswith(".json"):
            continue
        doc = load(os.path.join(d, name))
        rp = os.path.join(root, ROWS, name)
        if isinstance(doc, dict) and doc.get("schema") == SUITE_RUN and os.path.isfile(rp):
            row = load(rp)
            bad += check_suite(name, doc, row if isinstance(row, dict) else {})
            continue
        if not isinstance(doc, dict) or doc.get("schema") != VERIFIED or not os.path.isfile(rp):
            bad.append(f"{OUT}/{name}: not a verified attestation of a listed row")
            continue
        row = load(rp)
        assert isinstance(row, dict)
        att = doc.get("attestation") if isinstance(doc.get("attestation"), dict) else {}
        if passing(att):
            bad.append(f"{OUT}/{name}: not listed: a check failed; withdraw the row (tools/matrix_withdraw.py)")
            continue
        probs, missing = structure(att, row, {**pin, "checks": list(att.get("results") or {})})
        bad += [f"{OUT}/{name}: {p}" for p in probs + ([f"{len(missing)} check(s) not run"] if missing else [])]
        if row.get("attestation") != f"{OUT}/{name}" or row.get("tier") != T.TIER2:
            bad.append(f"{OUT}/{name}: the row does not link it as its tier-2 attestation")
    return bad


def main_verify(argv: list[str], opt: dict[str, str], root: str) -> int:
    try:
        gate = passing(load(opt["--file"]))
    except (OSError, ValueError, KeyError):
        gate = ""  # verify() refuses a missing or unreadable file
    if gate:
        print(f"attestation: {gate}")
        return REFUSED_NOT_PASSING
    doc, bad = verify(opt, root)
    for b in bad:
        print(f"attestation: {b}")
    if doc is None:
        print("attestation: refused, nothing written")
        return 1
    s = doc["summary"]
    print(f"attestation: verified for {doc['slug']}: {s['passed']}/{s['applicable']} applicable checks passed, "  # type: ignore[index]
          f"{s['not_applicable']} not applicable; suite {doc['suite_status']}")  # type: ignore[index]
    return apply(doc, root) if "--apply" in argv else 0


def main(argv: list[str]) -> int:
    keys = ("--file", "--slug", "--gh-json", "--now", "--root", "--file-env", "--row-file", "--expect-commit", "--out")
    opt = {k: argv[argv.index(k) + 1] for k in keys if k in argv and argv.index(k) + 1 < len(argv)}
    root = os.path.abspath(opt.get("--root", ROOT))
    if argv[:1] == ["output"]:
        return output(opt)
    if argv[:1] == ["verify"] and "--suite" in argv:
        return main_suite(argv, opt, root)
    if argv[:1] == ["verify"] and "--root" in argv:   # another tool of ours reads the lines (matrix_freshness.py)
        return main_verify(argv, opt, root)
    if argv[:1] == ["verify"]:   # a workflow writes them into a comment: a refusal is one block there (XC-430)
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from plain_block import refusals_as_block
        return refusals_as_block(lambda: main_verify(argv, opt, root), as_they_are=(0, REFUSED_NOT_PASSING))
    if argv[:1] == ["check"]:
        bad = check(root)
        for b in bad:
            print(f"attestation: {b}")
        return 1 if bad else 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
