"""The two tiers of the matrix (XC-98) and the signed attestation of a self-hosted full run.

Tier 1, External-verified: the subset of the catalogue that runs from outside the project's stack against its public
testnet endpoint with no spend. The x402-conformance run queue runs it on each new release (the notify hook or the
weekly release check). That is `x402conf resource --well-known --malformed-header --unpaid-head`: P1 to P7, P9 and P10
from unpaid GETs, R24 from five unpaid GETs with a malformed PAYMENT-SIGNATURE, and R16a from one unpaid HEAD, which is
sent only when the row's operator allowed it (XC-110); without that permission R16a needs the self-hosted run.
Paid checks against a live endpoint are never run by the queue while its spend caps are zero; with the rest of the
catalogue they need the self-hosted run.

Tier 2, Full suite (self-hosted): runs only in the project's own CI through the reusable Action, on each release. With
`attest: true` the Action writes x402-conformance-attestation.json (this module's attestation()): the suite's
repository, ref and version, the project's repository, ref and commit, one entry per catalogue check with its status
and, for a check that does not apply, the reason, and the time. It is signed with GitHub artifact attestations
(Sigstore, the job's OIDC identity) and submitted to the queue, which verifies it and never runs anything
(tools/attestation.py).
"""
from __future__ import annotations

import datetime
import json
import os
import re
from typing import Any, Final

from . import __version__
from . import spec as S

ATTESTATION_FORMAT: Final = "x402-conformance.attestation/1"
ATTESTATION_FILE: Final = "x402-conformance-attestation.json"
TIER1: Final = "external-verified"
TIER2: Final = "full-suite-self-hosted"
# Maintainer runs (XC-166): by the suite's maintainer, Optitransfer, by arrangement with the project, started only by
# the owner's account from .github/workflows/maintainer-run.yml (tools/maintainer_run.py). 'live' runs the external
# checks against the row's own testnet endpoint; 'package' runs the project's published release in a container.
TIER_MLIVE: Final = "maintainer-live"
TIER_MPACKAGE: Final = "maintainer-package"
# 'facilitator' (XC-171, XC-255) sends one GET /supported and the unpaid F15 fault bodies to the row's own devnet or
# testnet facilitator, with its operator's written permission (src/x402conf/unpaid_facilitator.py).
TIER_MFACILITATOR: Final = "maintainer-facilitator"
MAINTAINER_TIERS: Final = (TIER_MLIVE, TIER_MPACKAGE, TIER_MFACILITATOR)
TIER_LABEL: Final = {TIER1: "External-verified", TIER2: "Full suite (self-hosted)",
                     TIER_MLIVE: "Maintainer-verified (live)", TIER_MPACKAGE: "Maintainer-verified (package)",
                     TIER_MFACILITATOR: "Maintainer-verified (facilitator)"}
# What the facilitator kind grades, and how its badge says so. Every other facilitator check needs the self-hosted
# run; resource-server and client checks do not apply to a facilitator.
FACILITATOR_GRADED: Final = ("S0", "S1", "S2", "S3", "S4", "F15")
MAY_SEE_NOTHING: Final = ("S2", "S3", "S4")   # the version-2 kinds, and the Solana ones among them
FACILITATOR_COVERS: Final = "S0-S4, F15"   # F16 needs a signed payload: the self-hosted run (XC-255)
SELF_HOSTED: Final = "needs the self-hosted run"
NO_SOLANA: Final = "no Solana kind of x402 version 2 for this check was advertised, so there was nothing to grade"
# The checks that can pass with nothing to look at, and why a row doesn't count them then (XC-171, XC-433).
NOTHING: Final = {"S2": "no kind of x402 version 2 was advertised, so there was nothing to grade",
                  "S3": NO_SOLANA, "S4": NO_SOLANA,
                  "P5": "no 'exact' offer on an EVM or Solana network, so there was nothing to grade"}
NA_FACILITATOR: Final = "the row is a facilitator: resource-server checks do not apply"
NA_CLIENT: Final = "client checks apply to clients and wallets, not to this row"
# What the queue runs from outside, unpaid, paced >= 5 s apart: one GET of the paid URL and one of /.well-known/x402
# (P1-P7, P9, P10), five GETs with a malformed PAYMENT-SIGNATURE (R24) and, with the operator's permission, one HEAD
# (R16a). At most eight requests a run.
EXTERNAL: Final = frozenset({"P1", "P2", "P3", "P4", "P5", "P6", "P7", "P9", "P10", "R16a", "R24"})
# External checks that send something other than a GET, and so run only with the operator's permission.
NEEDS_PERMISSION: Final = {"R16a": "the operator did not allow an unpaid HEAD; the self-hosted run covers it"}
MAX_EXTERNAL_REQUESTS: Final = 8
STATUSES: Final = ("pass", "fail", "warn", "not_applicable", "not_run")
REASON: Final = re.compile(r"^[^<>`|\n\r]{3,200}$")
# An external check the run emits nothing for when the endpoint offers nothing to grade.
EXTERNAL_NA: Final = {"P9": "the 402 carries no bazaar extension", "P10": "the origin serves no /.well-known/x402"}
SELF_TEST: Final = "offline.json"  # the suite's own self-test against its doubles; it checks the suite, not the project


def catalogue() -> list[str]:
    return list(S.CATALOG)


# XC-345. A check id decides no listing while its catalogue entry says "listing": False. Every id added after 1.8.0
# carries that mark until the owner takes it off, after a notice to the listed projects: a project is listed, kept and
# counted by the checks it agreed to. Every path that makes, refreshes or judges a row reads the mark HERE and nowhere
# else. A marked check is still run, shown and named to the project; it is only never a reason for or against a row.
LAST_UNMARKED_RELEASE: Final = (1, 8, 0)


def decides_listing(cid: object) -> bool:
    """False for a check id whose catalogue entry carries the mark; True for every other id, known or not."""
    entry = S.CATALOG.get(str(cid))
    return not (isinstance(entry, dict) and entry.get("listing") is False)


def for_listing(results: Any) -> dict[str, Any]:
    """The results that may decide a listing: a mapping of check id to result, without the marked ids."""
    return {k: v for k, v in results.items() if decides_listing(k)} if isinstance(results, dict) else {}


def release_key(tag: object) -> tuple[int, int, int] | None:
    """(major, minor, patch) of a release tag such as v1.8.0; None for anything else ('unreleased', a missing value)."""
    m = re.fullmatch(r"v?([0-9]{1,4})\.([0-9]{1,4})\.([0-9]{1,4})", str(tag))
    return (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


def unmarked_new_ids(catalog: dict[str, Any], registry_ids: list[dict[str, Any]]) -> list[str]:
    """The ids that came after 1.8.0 by the registry (docs/check-ids.json: first_release) and lack the mark. An id the
    registry does not know, or whose first release is not a release yet, is new. Empty in a sound tree."""
    first = {str(e.get("id")): release_key(e.get("first_release")) for e in registry_ids if isinstance(e, dict)}
    out = []
    for cid, entry in catalog.items():
        k = first.get(cid)
        if (k is None or k > LAST_UNMARKED_RELEASE) and not (isinstance(entry, dict) and entry.get("listing") is False):
            out.append(cid)
    return out


def ids_of_release(ids: list[str], tag: object, registry_ids: list[dict[str, Any]]) -> list[str]:
    """Of ids, those a run signed at release `tag` can hold: the ones first released at or before it. A release adds
    ids, and a run signed at the release before the pinned one (accepted for 30 days) never had them. With a tag that
    is no release the list is returned as it is."""
    at = release_key(tag)
    if at is None:
        return list(ids)
    first = {str(e.get("id")): release_key(e.get("first_release")) for e in registry_ids if isinstance(e, dict)}
    return [i for i in ids if first.get(i) is not None and first[i] <= at]  # type: ignore[operator]


def pinned_checks() -> list[str]:
    """The release pin's check list, when it is a non-empty subset of the live catalogue.

    A tier-1 row is counted against that pin. An unreleased check is not in the denominator until the pin lists it.
    """
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    path = os.path.join(root, "matrix", "queue", "suite.json")
    try:
        with open(path, encoding="utf-8") as fh:
            raw = json.load(fh).get("checks")
    except (OSError, json.JSONDecodeError):
        return catalogue()
    if isinstance(raw, list) and raw and set(raw) <= set(S.CATALOG):
        return [str(c) for c in raw]
    return catalogue()


def denominator(results: dict[str, dict[str, Any]], tier: str) -> dict[str, int]:
    """Counts for one row: passed, failed, applicable (= exercised), not applicable, and the checks that need the
    self-hosted run. In tier 1 every pinned-suite check outside EXTERNAL needs the self-hosted run (which of them
    apply is settled by that run), and so does an external check the run did not reach (R16a without the operator's
    permission); in tier 2 nothing does."""
    if tier == TIER_MFACILITATOR:
        return _facilitator_counts(results)
    # XC-345: a marked check is in no count. A deprecated one keeps its place: the counts of a row add up to the pinned checks
    # that decide a listing (XC-225), and no listed project's numbers move because a check was deprecated. It is never a pass
    # or a failure there (XC-451): where it ran it reads "not applicable", as in every report.
    ids = [i for i in pinned_checks() if decides_listing(i)]
    scope = [i for i in ids if i in EXTERNAL] if tier == TIER1 else ids
    st = {i: str((results.get(i) or {}).get("status") or "not_run") for i in scope}
    st = {i: "not_applicable" if S.retired_for(i) is not None and s != "not_run" else s for i, s in st.items()}
    passed = sum(1 for s in st.values() if s in ("pass", "warn"))
    failed = sum(1 for s in st.values() if s == "fail")
    na = sum(1 for s in st.values() if s == "not_applicable")
    not_run = sum(1 for s in st.values() if s == "not_run")
    return {"passed": passed, "failed": failed, "applicable": passed + failed, "exercised": passed + failed,
            "not_applicable": na, "not_run": not_run,
            "needs_self_hosted": (len(ids) - len(scope) + not_run) if tier == TIER1 else 0, "catalogue": len(ids)}


def _facilitator_counts(results: dict[str, dict[str, Any]]) -> dict[str, int]:
    """The facilitator kind: S0-S4 and F15 are graded; every other facilitator check needs the self-hosted run.
    The graded checks count even before the release pin lists them: the run that graded them is the record."""
    pinned = set(pinned_checks())
    ids = [i for i in catalogue() if (i in pinned or i in FACILITATOR_GRADED) and decides_listing(i)]
    st = {i: str((results.get(i) or {}).get("status") or "not_run") for i in FACILITATOR_GRADED}
    passed = sum(1 for s in st.values() if s == "pass")
    # Fail-closed (XC-165): a warning is not a pass, and a graded check left unrun (F15 with no answer graded, XC-255)
    # is not a pass either. S2 to S4 alone may have had nothing to grade; any other one so marked is no pass.
    nothing = sum(1 for i, s in st.items() if s == "not_applicable" and i in MAY_SEE_NOTHING)
    failed = len(st) - passed - nothing
    not_run = sum(1 for s in st.values() if s == "not_run")
    other = [i for i in ids if i not in FACILITATOR_GRADED]
    na = sum(1 for i in other if not _facilitator_family(i))
    not_applicable = na + nothing
    return {"passed": passed, "failed": failed, "applicable": passed + failed, "exercised": passed + failed,
            "not_applicable": not_applicable, "not_run": not_run,
            "needs_self_hosted": len(other) - na + not_run, "catalogue": len(ids)}


def _facilitator_family(cid: str) -> bool:
    return bool(re.match(r"[SF][0-9]", cid))


def saw_nothing(cid: str, detail: Any) -> bool:
    """Whether a check passed with nothing to look at, by what the run wrote down (XC-171, XC-433). A record that doesn't
    say so is counted as graded."""
    d = detail if isinstance(detail, dict) else {}
    if cid == "S3":
        return d.get("solana_v2_kinds") == [] and d.get("v1_names_in_v2") == []
    if cid == "P5":
        return d.get("graded") == []
    n = d.get({"S2": "v2_kinds", "S4": "solana_exact_kinds"}.get(cid, ""))
    return type(n) is int and n == 0


def nothing_to_grade(run: Any) -> set[str]:
    """The checks of a run.json that passed and saw nothing, wherever the run graded them."""
    seen: dict[str, bool] = {}
    for r in (run.get("results") if isinstance(run, dict) else None) or []:
        for c in (r.get("checks") if isinstance(r, dict) else None) or []:
            if isinstance(c, dict):
                cid = str(c.get("check", "")).split(" ")[0]
                seen[cid] = seen.get(cid, True) and c.get("pass") is True and saw_nothing(cid, c.get("detail"))
    return {cid for cid, empty in seen.items() if empty}


def without_p5(results: dict[str, dict[str, Any]], networks: Any, schemes: Any = None, graded: Any = None
               ) -> dict[str, dict[str, Any]]:
    """The results with P5 as not applicable where it passed and had no offer to hold a rule against: by the run's own
    record (graded), and for a run from before that record by the networks and the schemes it names. Without any of them
    P5 stays as it was."""
    if (results.get("P5") or {}).get("status") != "pass":
        return results
    if isinstance(graded, list):
        empty = not graded
    else:
        nets = [str(n) for n in networks] if isinstance(networks, list) else []
        ruled = [n for n in nets if n.startswith(("eip155:", "solana:")) or n in S.EVM_V1_NAMES or n in S.SOLANA_V1_NAMES]
        empty = bool(nets) and not ruled or isinstance(schemes, list) and bool(schemes) and "exact" not in schemes
    return {**results, "P5": {"status": "not_applicable", "reason": NOTHING["P5"]}} if empty else results


def nothing_note(reasons: Any) -> str:
    """What stands beside a count when checks had nothing to grade, and nothing when none had. reasons: a row's checks that
    are not applicable, each with its reason."""
    by: dict[str, list[str]] = {}
    for cid, why in sorted(reasons.items()) if isinstance(reasons, dict) else []:
        if why == NOTHING.get(cid):
            by.setdefault(why, []).append(cid)
    said = "; ".join(", ".join(ids) + f" not applicable: {why}" for why, ids in by.items())
    return f" ({said})" if by else ""


def facilitator_covers(status: dict[str, str]) -> str:
    """The graded checks as the badge names them: 'S0-S4, F15', and fewer where some had nothing to grade."""
    if all(status.get(i) != "not_applicable" for i in MAY_SEE_NOTHING):
        return FACILITATOR_COVERS
    left = [i for i in FACILITATOR_GRADED if i not in MAY_SEE_NOTHING or status.get(i) != "not_applicable"]
    n = next((k for k, i in enumerate(left) if i != f"S{k}"), len(left))   # S0 to S(n-1) without a gap
    first = [f"S0-S{n - 1}"] if n > 2 else left[:n]
    return ", ".join([*first, *left[n:]])


def facilitator_results(results: dict[str, dict[str, Any]], not_run: dict[str, str] | None = None,
                        nothing: set[str] | None = None) -> dict[str, dict[str, Any]]:
    """The facilitator kind's listing: S0-S4 and F15 as the run graded them (a check it did not run keeps the
    run's reason; S2 to S4 are not applicable where they saw nothing), every other facilitator check not_run because
    it needs the self-hosted run, and every other check not applicable to a facilitator."""
    out: dict[str, dict[str, Any]] = {}
    for cid in catalogue():
        if cid in FACILITATOR_GRADED:
            e = dict(results.get(cid) or {"status": "not_run"})
            if e.get("status") == "not_run":
                e = {"status": "not_run", "reason": (not_run or {}).get(cid) or SELF_HOSTED}
            elif e.get("status") == "pass" and cid in MAY_SEE_NOTHING and cid in (nothing or ()):
                e = {"status": "not_applicable", "reason": NOTHING[cid]}
        elif _facilitator_family(cid):
            e = {"status": "not_run", "reason": SELF_HOSTED}
        else:
            e = {"status": "not_applicable",
                 "reason": NA_CLIENT if cid.startswith("C") or cid == "R23" else NA_FACILITATOR}
        out[cid] = e
    return out


def results_from_dir(d: str, declared_na: dict[str, str] | None = None) -> dict[str, dict[str, Any]]:
    """One entry per catalogue check from the Action's results files in d. The suite's offline self-test is left out
    (it grades the suite's doubles, not the project). A check the run did not reach is not_run, unless the project
    declared it not applicable with a reason."""
    from .cli import collect  # the Action's own reader of its results files
    out: dict[str, dict[str, Any]] = {}
    for r in collect(d) if os.path.isdir(d) else []:
        if r.get("source") == SELF_TEST or r["id"] not in S.CATALOG:
            continue
        raw = r.get("detail")
        det: dict[str, Any] = raw if isinstance(raw, dict) else {}
        if r.get("status") == "not_applicable":
            e: dict[str, Any] = {"status": "not_applicable", "reason": _reason(r.get("detail")) or "reported by the probe"}
        elif det.get("incomplete") is True and r["id"] == "R24":
            # XC-133: an R24 cut short by --max-requests. A failed case sent is a fail; otherwise the values not sent
            # were not checked, so it is not_run, with the request budget as the reason.
            sent_failed = any(isinstance(c, dict) and c.get("pass") is False for c in det.get("cases") or [])
            e = ({"status": "fail"} if sent_failed else
                 {"status": "not_run", "reason": f"--max-requests reached: {det.get('not_sent')} malformed values "
                                                 "were not sent, so R24 was not checked in full"})
        elif r["pass"]:
            e = {"status": "pass"}
        else:
            e = {"status": "fail" if r["severity"] == "error" else "warn"}
        prev = out.get(r["id"])
        if prev is None or prev["status"] in ("pass", "not_applicable", "warn") and e["status"] == "fail":
            out[r["id"]] = e
    for cid in catalogue():
        if cid in out:
            continue
        why = (declared_na or {}).get(cid)
        out[cid] = ({"status": "not_applicable", "reason": why, "declared": True} if why
                    else {"status": "not_run", "reason": "not requested in this workflow"})
    return {cid: out[cid] for cid in catalogue()}


def results_from_run(path: str) -> dict[str, dict[str, Any]]:
    """Per-check results of one committed run.json (a resource-402.json, resource-server.json or live.json written by
    the suite), read the way the Action reads its results files."""
    import shutil
    import tempfile
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    name = ("resource-server.json" if isinstance(doc, dict) and "resource" in doc and "results" in doc
            and not any(isinstance(r, dict) and "checks" in r for r in doc.get("results", [])) else "resource-402.json")
    d = tempfile.mkdtemp()
    try:
        shutil.copyfile(path, os.path.join(d, name))
        return results_from_dir(d)
    finally:
        shutil.rmtree(d, True)


def tier1_results(results: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Tier 1: the external checks only. P9 and P10 have nothing to grade when the endpoint offers no bazaar extension
    or no manifest, and are not applicable then, with that reason."""
    out = {}
    for cid in catalogue():
        if cid not in EXTERNAL:
            continue
        e = dict(results.get(cid) or {"status": "not_run"})
        if e["status"] == "not_run" and cid in EXTERNAL_NA:
            e = {"status": "not_applicable", "reason": EXTERNAL_NA[cid]}
        elif e["status"] == "not_run" and cid in NEEDS_PERMISSION:
            e = {"status": "not_run", "reason": NEEDS_PERMISSION[cid]}
        out[cid] = e
    return out


def _reason(detail: Any) -> str:
    text = detail if isinstance(detail, str) else (detail or {}).get("reason") if isinstance(detail, dict) else ""
    text = re.sub(r"[<>`|\r\n]+", " ", str(text or "")).strip()[:200]
    return text if len(text) >= 3 else ""


def parse_declared(text: str) -> tuple[dict[str, str], list[str]]:
    """The Action's not-applicable input: 'U1: no upto scheme; X1: no MCP tools' (one check id and a reason each)."""
    out, bad = {}, []
    for part in [p.strip() for p in re.split(r"[;\n]", text or "") if p.strip()]:
        m = re.match(r"^([A-Z][0-9]{1,2}[a-z]?)\s*[:=]\s*(.+)$", part)
        if not m or m.group(1) not in S.CATALOG:
            bad.append(f"not-applicable: {part!r} is not '<check id>: <reason>' for a catalogue check")
        elif not REASON.match(m.group(2).strip()):
            bad.append(f"not-applicable: the reason for {m.group(1)} must be 3 to 200 characters, no markup")
        else:
            out[m.group(1)] = m.group(2).strip()
    return out, bad


def attestation(d: str, env: dict[str, str], declared_na: dict[str, str]) -> dict[str, Any]:
    """The document the Action signs. Everything in it is public: no endpoint secrets, no keys, no request bodies."""
    results = results_from_dir(d, declared_na)
    return {
        "schema": ATTESTATION_FORMAT,
        "row": env.get("X402C_ROW", ""),
        "suite": {"repository": env.get("X402C_SUITE_REPOSITORY") or "atsp-protocol/x402-conformance",
                  "ref": env.get("X402C_SUITE_REF", ""), "version": __version__},
        "vendor": {"repository": env.get("GITHUB_REPOSITORY", ""), "ref": env.get("GITHUB_REF_NAME", ""),
                   "ref_type": env.get("GITHUB_REF_TYPE", ""), "commit": env.get("GITHUB_SHA", ""),
                   "workflow_ref": env.get("GITHUB_WORKFLOW_REF", ""), "run_id": env.get("GITHUB_RUN_ID", ""),
                   "run_attempt": env.get("GITHUB_RUN_ATTEMPT", "")},
        "generated_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "results": results,
        "summary": denominator(results, TIER2),
    }


def action_attestation(env: dict[str, str] | None = None) -> int:
    """The Action's attest step: write the attestation next to the results, for actions/attest-build-provenance."""
    e = dict(os.environ if env is None else env)
    d = e.get("X402C_DIR", "x402-conformance")
    declared, bad = parse_declared(e.get("X402C_NOT_APPLICABLE", ""))
    if not re.match(r"^[a-z0-9][a-z0-9._-]{0,79}$", e.get("X402C_ROW", "")):
        bad.append("attest: true needs row: <your row's slug>")
    for b in bad:
        print(f"::error title=x402 Conformance::{b}")
    if bad:
        return 1
    doc = attestation(d, e, declared)
    out = os.path.join(d, "attestation")
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, ATTESTATION_FILE)
    with open(path, "w") as f:
        json.dump(doc, f, indent=1, sort_keys=True)
        f.write("\n")
    s = doc["summary"]
    print(f"x402 Conformance: attestation for {doc['row']}: {s['passed']}/{s['applicable']} applicable checks passed, "
          f"{s['not_applicable']} not applicable, {s['not_run']} not run")
    if e.get("GITHUB_OUTPUT"):
        with open(e["GITHUB_OUTPUT"], "a") as f:
            f.write(f"attestation={path}\n")
    return 0
