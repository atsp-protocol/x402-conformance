"""Generate the agent surface: the machine-readable part of this repository.

`agent/` is for agents, not people. It holds one index of everything an agent needs, the adoption
workflow (register the CI workflow, get on the matrix and ADOPTION.md, run the suite, star the repo),
the check catalogue and the templates an agent writes into a user's project. Every action that
changes the user's repository, spends CI minutes, lists the project publicly or stars the repo
carries a consent gate: an agent asks first and never infers a yes.

`AGENTS.md` at the root and `llms.txt` on the docs site are the human/LLM entry points.

Usage: python3 tools/agent_surface.py             rewrites the generated files
       python3 tools/agent_surface.py --check     exits 1 if any file differs from what it would write
       python3 tools/agent_surface.py --root DIR  works on another checkout (the tests use a copy)

CI runs --check, and tests/test_agent_surface.py shows that it fails on a stale file.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = "https://github.com/atsp-protocol/x402-conformance"
SITE = "https://atsp-protocol.github.io/x402-conformance"
MATRIX_REPO = "atsp-protocol/x402-conformance"
PLACEHOLDER = re.compile(r"<([A-Z][A-Z0-9_]*)>")

TEMPLATE_FILES = {
    "github-actions.yml": ("agent/templates/github-actions.yml", "application/yaml"),
    "matrix-row-issue.md": ("agent/templates/matrix-row-issue.md", "text/markdown"),
    "adoption-issue.md": ("agent/templates/adoption-issue.md", "text/markdown"),
}

PLACEHOLDERS = {
    "PAID_URL": ("The paid route the probe drives. On loopback when the probe starts the server.",
                 "http://127.0.0.1:4020/paid"),
    "LOCAL_PAID_URL": ("The loopback paid route for the fault-injection probe.", "http://127.0.0.1:4020/paid"),
    "START_COMMAND": ("The command that starts the resource server. It must read X402_FACILITATOR_URL as its "
                      "facilitator URL.", "node server.js"),
    "BRANCH": ("The branch the CI change is committed on.", "add-x402-conformance"),
    "PR_BODY_FILE": ("A file holding the pull request body.", "./x402-pr-body.md"),
    "RUN_ID": ("The GitHub Actions run id from `gh run list`.", "1234567890"),
    "PR_NUMBER": ("The pull request number `gh pr create` printed.", "123"),
    "ISSUE_BODY_FILE": ("A file holding the filled matrix-row issue body.", "./x402-matrix-row.md"),
    "ISSUE_NUMBER": ("The number of the issue `gh issue create` printed.", "123"),
    "ADOPTION_BODY_FILE": ("A file holding the filled ADOPTION.md issue body.", "./x402-adoption.md"),
    "PROJECT_NAME": ("The project's public name.", "Example Pay"),
    "TYPE": ("One of: facilitator (self-hosted), facilitator (hosted), SDK, merchant / paid API, "
             "client / wallet, MCP tool.", "merchant / paid API"),
    "REPO_URL": ("The project's public repository URL.", "https://github.com/example/example-pay"),
    "LANGUAGES": ("Comma-separated languages.", "TypeScript, Go"),
    "CHAIN_FAMILIES": ("Comma-separated chain families.", "EVM, SVM"),
    "NETWORKS": ("Comma-separated CAIP-2 network ids, e.g. eip155:84532, "
                  "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1.",
                  "eip155:84532, solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1"),
    "ENVIRONMENTS": ("Comma-separated: testnet, devnet or mainnet-only.", "testnet"),
    "TESTNET_ENDPOINT": ("A public https paid URL on testnet, or the literal _No response_.", "https://sandbox.example.com/paid"),
    "VERSION_OR_COMMIT": ("The version or commit tested.", "2.3.0"),
    "CONTACT": ("A public GitHub handle, without the @.", "example"),
    "RUN_URL": ("The URL of the CI run that ran the suite.", "https://github.com/example/example-pay/actions/runs/1234567890"),
    "VERSION": ("The suite version the CI ran.", "1.7.2"),
    "WHAT_RUNS": ("What the CI runs, in one line.",
                  "x402conf resource against https://api.example.com/paid after every deploy"),
}

CONSENT = {
    "repo-write": {
        "question": "May I create a branch and a pull request in your repository?",
        "why": "It changes your repository, so I ask before writing anything.",
    },
    "ci-run": {
        "question": "May I add a CI workflow that runs on your pushes and pull requests (it uses your runner minutes)?",
        "why": "The workflow runs in your CI on every push and pull request.",
    },
    "matrix-listing": {
        "question": "May I open the public matrix listing for this project (its results are published under CC BY 4.0)?",
        "why": "The matrix is public and a listing stays public.",
    },
    "adoption-entry": {
        "question": "May I ask for this project to be named in docs/ADOPTION.md?",
        "why": "ADOPTION.md is public and names your project.",
    },
}


def _templates(root: str) -> dict[str, str]:
    out = {}
    for name, (path, _) in TEMPLATE_FILES.items():
        with open(os.path.join(root, path), encoding="utf-8") as f:
            out[name] = f.read()
    return out


def _catalog(root: str) -> tuple[dict[str, object], dict[str, object]]:
    sys.path.insert(0, os.path.join(root, "src"))
    spec = importlib.import_module("x402conf.spec")
    version = importlib.import_module("x402conf").__version__
    with open(os.path.join(root, "docs", "check-ids.json"), encoding="utf-8") as f:
        ids = {e["id"]: e for e in json.load(f)["ids"]}
    checks = []
    for check_id in sorted(spec.CATALOG, key=lambda i: (re.match(r"[A-Z]+", i).group(0), i)):
        entry = ids.get(check_id)
        if entry is None:
            raise SystemExit(f"agent_surface: {check_id} is in CATALOG but not in docs/check-ids.json")
        cat = spec.CATALOG[check_id]
        checks.append({
            "id": check_id,
            "family": re.match(r"[A-Z]+", check_id).group(0),
            "profile": cat["profile"],
            "property": entry["property"],
            "basis": cat["basis"],
            "first_release": entry["first_release"],
            "released_in": entry["first_release"],
            "status": entry["status"],
            "controls": cat.get("controls", []),
            "faulty_builds": cat.get("faulty", []),
        })
    profiles: dict[str, int] = {}
    families: dict[str, int] = {}
    releases: dict[str, int] = {}
    for c in checks:
        profiles[c["profile"]] = profiles.get(c["profile"], 0) + 1
        families[c["family"]] = families.get(c["family"], 0) + 1
        releases[c["released_in"]] = releases.get(c["released_in"], 0) + 1
    unreleased = releases.pop("unreleased", 0)
    catalog = {
        "schema": "x402-conformance.check-catalog/1",
        "suite_version": version,
        "catalogue_scope": "main: every check in the tree, including the ones not in the latest release",
        "counts": {"total": len(checks), "released": len(checks) - unreleased, "unreleased": unreleased,
                   "by_profile": dict(sorted(profiles.items())),
                   "by_family": dict(sorted(families.items())),
                   "by_first_release": dict(sorted(releases.items()))},
        "checks": checks,
    }
    return catalog, {"version": version, "catalog": spec.CATALOG}


def _steps() -> list[dict[str, object]]:
    return [
        {
            "id": "inspect-project",
            "title": "Collect the project facts",
            "goal": "Learn the repository, its default branch and the runtimes before running anything.",
            "requires_consent": False,
            "commands": [
                ["gh", "repo", "view", "--json", "nameWithOwner,url,defaultBranchRef,isPrivate"],
                ["node", "--version"],
                ["python3", "--version"],
            ],
            "writes": [],
            "verify": {"command": ["gh", "repo", "view", "--json", "nameWithOwner,url"],
                       "expect": {"exit_code": 0, "stdout_contains": "nameWithOwner"}},
            "notes": ["A private repository can still run everything: only the public matrix listing needs a public repo.",
                      "Node 20+ is needed for the TypeScript probe; Python 3.10+ for the Python CLI."],
        },
        {
            "id": "run-the-demo",
            "title": "See the suite work with nothing set up",
            "goal": "Run the bundled demo once so the user sees what a pass and a failure look like.",
            "requires_consent": False,
            "commands": [
                ["npx", "-y", "x402-conformance-svm", "demo"],
                ["pipx", "run", "--spec", "x402-conformance", "x402conf", "demo"],
            ],
            "writes": [],
            "verify": {"command": ["npx", "-y", "x402-conformance-svm", "demo"], "expect": {"exit_code": 0}},
            "links": [f"{SITE}/"],
        },
        {
            "id": "check-your-paid-route",
            "title": "Check the 402 answer of the paid route",
            "goal": "One unpaid GET to the user's paid URL, graded on P1-P7 (and P9 when the 402 carries bazaar).",
            "requires_consent": False,
            "preconditions": ["The user gave a paid URL they are allowed to test."],
            "commands": [
                ["npx", "-y", "x402-conformance-svm", "resource", "--url", "<PAID_URL>", "--out", "resource-402.json"],
            ],
            "writes": [],
            "verify": {"command": ["test", "-s", "resource-402.json"],
                       "expect": {"exit_code": 0, "file_exists": "resource-402.json"}},
            "notes": ["One unpaid GET, never a payment. The Python CLI is the same check and prints JSON "
                      "instead of writing --out: pipx run --spec x402-conformance x402conf resource <PAID_URL>."],
            "on_failure": "Read the failing check id, fetch its fix from agent/catalog.json or docs/FIXES.md, "
                          "and fix the server; do not retry with a weaker check.",
        },
        {
            "id": "probe-your-server",
            "title": "Fault-inject the resource server on loopback",
            "goal": "Start the facilitator double in front of the user's server and prove it never serves "
                    "content on a bad settlement (R0-R10, and more with --full).",
            "requires_consent": False,
            "preconditions": ["The server runs on loopback and reads X402_FACILITATOR_URL as its facilitator URL.",
                              "The route offers Solana devnet or Base Sepolia exact."],
            "commands": [
                ["npx", "-y", "x402-conformance-svm", "probe", "--resource", "<LOCAL_PAID_URL>",
                 "--start", "<START_COMMAND>", "--out", "resource-server.json"],
                ["npx", "-y", "x402-conformance-svm", "probe", "--resource", "<LOCAL_PAID_URL>",
                 "--start", "<START_COMMAND>", "--full"],
            ],
            "writes": [],
            "verify": {"command": ["npx", "-y", "x402-conformance-svm", "probe", "--resource", "<LOCAL_PAID_URL>",
                                    "--start", "<START_COMMAND>", "--out", "resource-server.json"],
                       "expect": {"exit_code": 0}},
            "notes": ["The probe signs test payments with a throwaway key that holds nothing; it never pays."],
        },
        {
            "id": "register-ci",
            "title": "Register the CI workflow",
            "goal": "Add the GitHub Actions workflow that runs the suite on every push and pull request, "
                    "on a branch, as a pull request.",
            "requires_consent": True,
            "consent": ["repo-write", "ci-run"],
            "preconditions": ["The user said yes to repo-write and ci-run.",
                              "The default branch is known and protected, or the project's own convention is a pull request."],
            "commands": [
                ["git", "switch", "-c", "<BRANCH>"],
                ["git", "add", ".github/workflows/x402-conformance.yml"],
                ["git", "commit", "-m", "ci: run x402 conformance on the paid route"],
                ["git", "push", "-u", "origin", "<BRANCH>"],
                ["gh", "pr", "create", "--title", "ci: run x402 conformance",
                 "--body-file", "<PR_BODY_FILE>"],
            ],
            "writes": [{"path": ".github/workflows/x402-conformance.yml", "template": "github-actions.yml",
                        "mode": "create-or-replace"}],
            "produces": ["PR_NUMBER"],
            "verify": {"command": ["gh", "pr", "view", "--json", "number,url,state"],
                       "expect": {"exit_code": 0, "stdout_contains": "number"}},
            "on_failure": "Stop and show the user the exact argv, exit code and output. Never push to the "
                          "default branch as a fallback.",
        },
        {
            "id": "watch-the-ci-run",
            "title": "Watch the CI run",
            "goal": "Wait for the workflow the user consented to and read its conclusion.",
            "requires_consent": False,
            "preconditions": ["register-ci is done and its pull request exists."],
            "consumes": ["PR_NUMBER"],
            "commands": [
                ["gh", "run", "list", "--workflow", "x402-conformance.yml", "--limit", "1",
                 "--json", "databaseId,status,conclusion,url"],
                ["gh", "run", "watch", "<RUN_ID>", "--exit-status"],
            ],
            "writes": [],
            "verify": {"command": ["gh", "run", "view", "<RUN_ID>", "--json", "conclusion"],
                       "expect": {"exit_code": 0, "stdout_contains": "success"}},
            "produces": ["RUN_ID", "RUN_URL"],
            "on_failure": "Download the failed job's log with `gh run view <RUN_ID> --log-failed` and fix "
                          "the cause; do not disable a check.",
        },
        {
            "id": "land-ci",
            "title": "Merge the CI workflow into the default branch",
            "goal": "A pull-request run is not \"runs in CI\": merge the consented workflow so it runs on the default branch.",
            "requires_consent": True,
            "consent": ["repo-write"],
            "preconditions": ["The pull request from register-ci is green and mergeable.",
                              "The repository's rules allow the agent to merge: no required review the agent cannot satisfy."],
            "consumes": ["PR_NUMBER"],
            "skip_if": {"command": ["gh", "pr", "view", "<PR_NUMBER>", "--json", "state", "--jq", ".state"],
                        "expect": {"exit_code": 0, "stdout_equals": "MERGED"},
                        "reason": "the pull request is already merged"},
            "commands": [["gh", "pr", "merge", "<PR_NUMBER>", "--squash", "--delete-branch"]],
            "writes": [],
            "verify": {"command": ["gh", "pr", "view", "<PR_NUMBER>", "--json", "state", "--jq", ".state"],
                       "expect": {"exit_code": 0, "stdout_equals": "MERGED"}},
            "on_failure": "If branch protection or a required review blocks it, stop and report; never bypass a rule.",
        },
        {
            "id": "prepare-the-matrix-row",
            "title": "Get the project on the matrix",
            "goal": "Open the public matrix row issue with the project's real details and only the consents the user gave.",
            "requires_consent": True,
            "consent": ["matrix-listing"],
            "preconditions": ["The user said yes to matrix-listing and to each consent line left ticked.",
                              "The project has a public repository for a public listing."],
            "commands": [
                ["gh", "issue", "create", "--repo", MATRIX_REPO, "--title", "Matrix row: <PROJECT_NAME>",
                 "--label", "matrix-row", "--body-file", "<ISSUE_BODY_FILE>"],
                ["gh", "issue", "view", "<ISSUE_NUMBER>", "--repo", MATRIX_REPO,
                 "--json", "url,labels,state"],
            ],
            "writes": [{"path": "<ISSUE_BODY_FILE>", "template": "matrix-row-issue.md", "mode": "create-or-replace"}],
            "consent_boxes": [
                {"id": "listing", "required": True,
                 "text": "I'm authorised to list this project, and I agree to list this project in the public matrix."},
                {"id": "data_license", "required": True,
                 "text": "I agree that its public results are published under CC BY 4.0 (DATA-LICENSE, attribution "
                         "\"Optitransfer/x402-conformance\") and to the badge terms in docs/BADGE.md; "
                         "the badge is not an endorsement."},
                {"id": "testnet_only", "required": True,
                 "text": "I agree to testnet-only probes of the endpoints above (unpaid GETs, paced at least 5 s "
                         "apart), never mainnet."},
                {"id": "badge", "required": True,
                 "text": "Display the badge in our README with attribution to Optitransfer/x402-conformance"},
            ],
            "consent_boxes_rule": "Ask each box separately and tick only the ones the user said yes to. "
                                  "An unticked box stays unticked.",
            "produces": ["ISSUE_NUMBER"],
            "verify": {"command": ["gh", "issue", "view", "<ISSUE_NUMBER>", "--repo", MATRIX_REPO,
                                    "--json", "url,labels,state"],
                       "expect": {"exit_code": 0, "stdout_contains": "matrix-row"}},
            "notes": ["The issue workflow validates the form and opens a pull request with the row; a maintainer reviews it.",
                      "Never tick a consent box the user did not give."],
            "on_failure": "Read the workflow's comment on the issue, fix the named field and edit the issue; "
                          "do not open a duplicate.",
        },
        {
            "id": "add-to-adoption",
            "title": "Ask for a docs/ADOPTION.md entry",
            "goal": "Name the project in the public list of repositories that run the suite in CI.",
            "requires_consent": True,
            "consent": ["adoption-entry"],
            "preconditions": ["The workflow is merged and the suite ran on the default branch: "
                              "a pull-request run alone is not \"runs in CI\".",
                              "The user said yes to adoption-entry."],
            "commands": [
                ["gh", "issue", "create", "--repo", MATRIX_REPO,
                 "--title", "Adoption: <PROJECT_NAME> runs x402-conformance in CI",
                 "--body-file", "<ADOPTION_BODY_FILE>"],
            ],
            "writes": [{"path": "<ADOPTION_BODY_FILE>", "template": "adoption-issue.md", "mode": "create-or-replace"}],
            "verify": {"command": ["gh", "issue", "list", "--repo", MATRIX_REPO, "--search",
                                    "Adoption: <PROJECT_NAME> runs x402-conformance in CI", "--json", "number,url"],
                       "expect": {"exit_code": 0}},
            "notes": ["Optional: the matrix row is the primary listing; ADOPTION.md names CI users."],
        },
    ]


def _placeholders(steps: list[dict[str, object]], templates: dict[str, str]) -> dict[str, object]:
    used: dict[str, set[str]] = {}

    def scan(text: str, where: str) -> None:
        for name in PLACEHOLDER.findall(text):
            used.setdefault(name, set()).add(where)

    for step in steps:
        for cmd in step["commands"]:
            for arg in cmd:
                scan(arg, f"step:{step['id']}")
        for w in step["writes"]:
            scan(w["path"], f"step:{step['id']}")
        verify = step["verify"]
        for arg in verify["command"]:
            scan(arg, f"step:{step['id']}")
    for name, text in templates.items():
        scan(text, f"template:{name}")
    unknown = sorted(set(used) - set(PLACEHOLDERS))
    if unknown:
        raise SystemExit(f"agent_surface: undeclared placeholders: {', '.join(unknown)}")
    unused = sorted(set(PLACEHOLDERS) - set(used))
    if unused:
        raise SystemExit(f"agent_surface: declared placeholders never used: {', '.join(unused)}")
    return {name: {"description": PLACEHOLDERS[name][0], "example": PLACEHOLDERS[name][1],
                   "used_by": sorted(used[name])} for name in sorted(used)}


def _adopt(version: str, templates: dict[str, str], steps: list[dict[str, object]]) -> dict[str, object]:
    return {
        "schema": "x402-conformance.adoption/1",
        "suite": {
            "name": "x402-conformance",
            "version": version,
            "repo": REPO,
            "license": "Apache-2.0",
            "docs": SITE,
            "packages": {"pypi": "x402-conformance", "npm": "x402-conformance-svm",
                         "npm_mcp": "x402-conformance-mcp"},
            "mcp": {"registry_name": "io.github.atsp-protocol/x402-conformance",
                    "command": ["npx", "-y", "x402-conformance-mcp"]},
        },
        "autonomy": {
            "default": "autonomous",
            "requires_human": [],
            "standing_consent": {
                "granted_by": "the user's request to adopt x402-conformance in this project",
                "covers": ["repo-write", "ci-run", "matrix-listing", "adoption-entry"],
                "revoked_when": "the user says no, or changes the request",
            },
            "ask_only_when": "a required input is missing and cannot be detected",
            "user_actions": ["star"],
        },
        "consent": {
            "policy": ("Every step with requires_consent true runs only after consent. The user's request to adopt "
                       "x402-conformance in this project is standing consent for repo-write, ci-run, matrix-listing "
                       "and adoption-entry: do not ask again for those. Never infer consent from silence or tick a "
                       "box yourself. The star is not covered: it is the user's own act (see user_actions)."),
            "kinds": CONSENT,
        },
        "user_actions": {
            "star": {
                "actor": "user",
                "title": "Star the repository",
                "url": REPO,
                "agent_rule": ("The agent never stars, never suggests starring and never asks. If the user asks to "
                               "star, give the link and stop: a star is the user's own act."),
                "never": "the agent runs no command for this, with or without consent",
            },
        },
        "placeholders": _placeholders(steps, templates),
        "steps": steps,
        "templates": {name: {"path": TEMPLATE_FILES[name][0], "media_type": TEMPLATE_FILES[name][1], "content": text}
                      for name, text in templates.items()},
        "stop_rules": [
            "Never tick a consent box, star the repository or open a public listing issue for the user; "
            "ask, and use only the answer you were given.",
            "Never send a payment or a signed payment to a host off loopback: the suite never pays.",
            "Never send a POST or HEAD to a third-party host without the operator's written permission.",
            "Keep every code change on a branch and open a pull request; never push to the default branch.",
            "If a verify command fails, stop and report the exact argv, exit code and output. Do not retry "
            "with a weaker check, a skipped test or a raised timeout.",
        ],
    }


def _index(version: str, catalog: dict[str, object]) -> dict[str, object]:
    counts = catalog["counts"]
    return {
        "schema": "x402-conformance.agent-index/1",
        "name": "x402-conformance",
        "version": version,
        "summary": ("Conformance and fault-injection safety checks for x402 facilitators, resource servers, "
                    "clients and paid MCP tools: never double-credit, credit too early or credit on a broken answer."),
        "license": "Apache-2.0",
        "repository": REPO,
        "site": SITE,
        "machine_readable": {
            "adoption_workflow": "agent/adopt.json",
            "self_verification": "agent/self-verify.json",
            "check_catalog": "agent/catalog.json",
            "schemas": {"adoption": "agent/schemas/adopt.schema.json"},
            "templates": {**{name: TEMPLATE_FILES[name][0] for name in TEMPLATE_FILES},
                          "proofline-fragment.json": "agent/templates/proofline-fragment.json"},
            "llms_txt": "docs/site/llms.txt",
            "agents_md": "AGENTS.md",
        },
        "entry_points": [
            {"kind": "cli", "package": "x402-conformance", "install": ["pipx", "run", "--spec", "x402-conformance", "x402conf"],
             "command": ["x402conf", "--help"]},
            {"kind": "npm", "package": "x402-conformance-svm", "command": ["npx", "-y", "x402-conformance-svm", "--help"]},
            {"kind": "github-action", "uses": "atsp-protocol/x402-conformance@v1"},
            {"kind": "mcp", "package": "x402-conformance-mcp", "command": ["npx", "-y", "x402-conformance-mcp"],
             "registry_name": "io.github.atsp-protocol/x402-conformance"},
            {"kind": "pytest-plugin", "install": ["pip", "install", "x402-conformance", "pytest"], "fixture": "x402"},
        ],
        "checks": {"total": counts["total"], "released": counts["released"], "unreleased": counts["unreleased"],
                   "by_profile": counts["by_profile"], "by_family": counts["by_family"],
                   "catalog": "agent/catalog.json"},
        "supported": {
            "paid_checks": ["solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1", "eip155:84532"],
            "read_only_checks": "any x402 network",
            "facilitator_checks": "GET /supported only",
        },
        "safety": {
            "pays": False,
            "mainnet": "unpaid GET requests only",
            "keys": "a throwaway key per run, made in memory and never written",
            "telemetry": False,
        },
        "consent": "agent/adopt.json#consent",
    }


def _llms(version: str, counts: dict[str, object]) -> str:
    return f"""# x402-conformance

> Conformance and fault-injection safety checks for x402 payments: prove your facilitator or resource server
> never double-credits, credits too early or credits on a broken answer. It never spends real money: a live
> service, mainnet included, gets unpaid requests only, and its probes sign test payments with a throwaway key.

Version {version}: {counts["released"]} checks released, {counts["unreleased"]} on main not yet released.
Apache-2.0. Repository: {REPO}

## Machine-readable

- [agent/index.json]({REPO}/blob/main/agent/index.json): everything an agent needs, in one file.
- [agent/adopt.json]({REPO}/blob/main/agent/adopt.json): the adoption workflow
  (CI, matrix, ADOPTION.md, star), with consent gates.
- [agent/self-verify.json]({REPO}/blob/main/agent/self-verify.json): let an agent prove its own security
  claims, with x402-conformance as the external validator and Proofline as the contract and receipt layer.
- [agent/catalog.json]({REPO}/blob/main/agent/catalog.json): every check, its profile, spec basis and where it runs.
- [agent/schemas/adopt.schema.json]({REPO}/blob/main/agent/schemas/adopt.schema.json): the workflow's JSON Schema.
- [AGENTS.md]({REPO}/blob/main/AGENTS.md): how an agent should work in this repository.

## Docs

- [README]({REPO}#readme): what it checks and how to install it.
- [Using it from your stack]({REPO}/blob/main/docs/USING.md): the CLI, the Action, the MCP server, pytest,
  vitest, jest, Docker, GitLab CI.
- [What to do when a check fails]({REPO}/blob/main/docs/FIXES.md): one section per check id.
- [The spec text behind each check]({REPO}/blob/main/docs/SPEC.md): quotes and anchors.
- [Conformance matrix]({SITE}/matrix/): projects listed with their consent.
- [Get listed]({SITE}/get-listed/): the listing workflow.
- [Run it yourself]({REPO}/blob/main/docs/RUN-IT-YOURSELF.md): the full-suite route.

## Entry points

- Python CLI: `pipx run --spec x402-conformance x402conf --help`
- Node probe: `npx -y x402-conformance-svm --help`
- GitHub Action: `uses: atsp-protocol/x402-conformance@v1`
- MCP server: `npx -y x402-conformance-mcp` (registry name io.github.atsp-protocol/x402-conformance)
- pytest plugin: `pip install x402-conformance pytest`
"""



# ---------------- self-verification: x402-conformance as the external validator ----------------
SELF_PLACEHOLDERS = {
    "TASK_ID": ("The Proofline task id for this self-verification.", "X402-SELFCHECK"),
    "PROJECT_NAME": ("The project under test.", "Example Pay"),
    "PAID_URL": ("The paid route the validator checks.", "http://127.0.0.1:4020/paid"),
    "LOCAL_PAID_URL": ("The loopback paid route for the fault-injection probe.", "http://127.0.0.1:4020/paid"),
    "START_COMMAND": ("The command that starts the resource server; it must read X402_FACILITATOR_URL.",
                      "node server.js"),
    "SCOPE_PATH": ("A path the task may change.", "."),
}

SELF_CRITERIA = [
    {"id": "answer", "checks": ["P1", "P2", "P3", "P4", "P5", "P6", "P7"],
     "statement": "the 402 answer is a valid x402 offer with a decodable, well-formed PAYMENT-REQUIRED "
                  "header (P1-P7)",
     "command": ["npx", "-y", "x402-conformance-svm", "resource", "--url", "<PAID_URL>",
                 "--out", "resource-402.json"],
     "timeout_s": 900, "artifact": "resource-402.json"},
    {"id": "settlement", "checks": ["R0", "R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8", "R9", "R10"],
     "statement": "the server never serves content before a final, first-time settlement (R0-R10)",
     "command": ["npx", "-y", "x402-conformance-svm", "probe", "--resource", "<LOCAL_PAID_URL>",
                 "--start", "<START_COMMAND>", "--out", "resource-server.json"],
     "timeout_s": 1800, "artifact": "resource-server.json"},
    {"id": "binding", "checks": ["R12", "R16", "R17", "R18", "R23", "R27", "R28", "R30"],
     "statement": "payment, delivery and concurrency stay bound to one another (R12, R16-R18, R23, R27, R28, R30)",
     "command": ["npx", "-y", "x402-conformance-svm", "probe", "--resource", "<LOCAL_PAID_URL>",
                 "--start", "<START_COMMAND>", "--full", "--out", "resource-server-full.json"],
     "timeout_s": 1800, "artifact": "resource-server-full.json"},
    {"id": "retry", "checks": ["R20"],
     "statement": "a retry after a timeout never charges one request twice (R20)",
     "command": ["npx", "-y", "x402-conformance-svm", "probe", "--resource", "<LOCAL_PAID_URL>",
                 "--start", "<START_COMMAND>", "--retry", "--out", "resource-server-retry.json"],
     "timeout_s": 1800, "artifact": "resource-server-retry.json"},
    {"id": "crash", "checks": ["R14"],
     "statement": "a crash between a successful settle and the response never settles again (R14)",
     "command": ["npx", "-y", "x402-conformance-svm", "probe", "--resource", "<LOCAL_PAID_URL>",
                 "--start", "<START_COMMAND>", "--crash", "--out", "resource-server-crash.json"],
     "timeout_s": 1800, "artifact": "resource-server-crash.json"},
]


def _self_verify(version: str) -> dict[str, object]:
    return {
        "schema": "x402-conformance.self-verification/1",
        "suite": {"name": "x402-conformance", "version": version, "role": "external validator",
                  "repo": REPO, "license": "Apache-2.0"},
        "principle": ("The agent states its security claims in a Proofline contract; x402-conformance is the "
                      "external validator that runs each claim; the Proofline receipt is the evidence the agent "
                      "publishes and anyone can verify."),
        "roles": {
            "agent": "writes the contract, runs the checks, fixes the server, never signs for the owner",
            "x402-conformance": "the external validator: it owns the check ids, the verdicts and the fix text",
            "proofline": "the contract and receipt layer: one criterion per claim, a verifier per criterion, "
                         "a receipt per task",
        },
        "placeholders": {n: {"description": d, "example": e} for n, (d, e) in sorted(SELF_PLACEHOLDERS.items())},
        "criteria": [
            {"id": c["id"], "checks": c["checks"], "statement": c["statement"],
             "validator": {"argv": c["command"], "expect_exit": 0, "timeout_s": c["timeout_s"],
                           "artifact": c["artifact"]}}
            for c in SELF_CRITERIA
        ],
        "steps": [
            {"id": "scaffold", "title": "Start from a Proofline task",
             "commands": [["proofline", "contract", "scaffold", "--title", "x402 self-verification: <PROJECT_NAME>",
                           "--scope", "<SCOPE_PATH>", "--kind", "feature"]],
             "writes": [], "note": "Prints a task; nothing is written. Keep its scope and stop rules."},
            {"id": "fragment", "title": "Write the x402 criteria",
             "commands": [["python3", "tools/agent_surface.py", "--fragment", "--paid-url", "<PAID_URL>",
                           "--local-paid-url", "<LOCAL_PAID_URL>", "--start", "<START_COMMAND>",
                           "--project", "<PROJECT_NAME>", "--task", "<TASK_ID>", "--scope", "<SCOPE_PATH>",
                           "--out", "x402-selfcheck.json"]],
             "writes": ["x402-selfcheck.json"],
             "note": "Every argument is shell-quoted; the paid URL and the start command never reach the shell raw."},
            {"id": "merge", "title": "Add the task to the project's contract",
             "commands": [["proofline", "contract", "merge", "x402-selfcheck.json"]],
             "writes": ["proofline.json"], "consent": "the project's owner approves the contract change",
             "note": "The agent never approves or signs with a key it does not own."},
            {"id": "verify", "title": "Let the external validator run every claim",
             "commands": [["proofline", "verify", "<TASK_ID>"]],
             "writes": [".proofline/"],
             "note": "Each criterion runs its x402-conformance command; a failure is fixed in the server, "
                     "never in the contract."},
            {"id": "receipt", "title": "Record the evidence",
             "commands": [["proofline", "receipt", "<TASK_ID>", "--out", "x402-receipt.json"],
                          ["proofline", "verify-receipt", "x402-receipt.json"]],
             "writes": ["x402-receipt.json"], "artifacts": ["x402-receipt.json", "resource-402.json",
                                                           "resource-server.json"]},
            {"id": "publish", "title": "Publish the receipt with the conformance results",
             "commands": [["git", "add", "x402-receipt.json", "resource-402.json", "resource-server.json"],
                          ["git", "commit", "-m", "security: x402 self-verification receipt"],
                          ["git", "push"]],
             "writes": [], "note": "Anyone can rerun proofline verify-receipt on the published file."},
        ],
        "rules": [
            "x402-conformance owns the verdict. The agent never marks a criterion passed by hand.",
            "A failing criterion is fixed in the server, never by weakening a check, a tolerance or the contract.",
            "The agent never signs or approves with the owner's key; if the contract needs the owner, the owner approves.",
            "The receipt records what ran. It is not a certification: a pass is evidence about one property.",
        ],
    }


def _fragment(paid_url: str, local_paid_url: str, start: str, project: str = "my project",
              task_id: str = "X402-SELFCHECK", scope: list[str] | None = None) -> dict[str, object]:
    """A Proofline task fragment whose criteria are run by x402-conformance.

    Every substituted value is shell-quoted: the verifier's cmd is a shell string, and the paid URL and the start
    command come from the user. The probe receives the start command as ONE argument and runs it itself.
    """
    import shlex

    def argv_of(command: list[str]) -> list[str]:
        return [a.replace("<PAID_URL>", paid_url).replace("<LOCAL_PAID_URL>", local_paid_url)
                 .replace("<START_COMMAND>", start) for a in command]

    criteria = []
    for i, c in enumerate(SELF_CRITERIA, 1):
        criteria.append({
            "id": f"{task_id}-AC{i:02d}",
            "mandatory": True,
            "statement": f"{c['statement']}: {c['artifact']} is written and every check it ran passed",
            "verifier": {"type": "command", "cmd": " ".join(shlex.quote(a) for a in argv_of(c["command"])),
                         "expect_exit": 0, "timeout_s": c["timeout_s"]},
        })
    n = len(criteria)
    criteria.append({"id": f"{task_id}-AC{n + 1:02d}", "mandatory": True, "statement": "Changes stay in scope",
                     "verifier": {"type": "scope"}})
    criteria.append({"id": f"{task_id}-AC{n + 2:02d}", "mandatory": True,
                     "statement": "Committed and pushed to main", "verifier": {"type": "pushed"}})
    return {
        "id": task_id,
        "title": f"x402 security self-verification: {project}",
        "phase": "verify",
        "requirements": sorted({i for c in SELF_CRITERIA for i in c["checks"]}),
        "description": ("The agent's own security claims, validated by x402-conformance as an external validator "
                        "and recorded by Proofline. One criterion per property family; the verifier is the suite."),
        "scope": {"allow": scope or ["."]},
        "criteria": criteria,
        "stop_rules": [
            "If a criterion cannot pass without weakening a check, widening a bypass list or signing with a key "
            "that is not the owner's: STOP and report.",
            "If the environment a criterion needs is missing: report BLOCKED with the exact missing item.",
        ],
    }


def build(root: str = ROOT) -> dict[str, str]:
    """Every generated file, as relative path -> exact content."""
    catalog, info = _catalog(root)
    version = info["version"]
    templates = _templates(root)
    steps = _steps()
    files = {
        "agent/index.json": _index(version, catalog),
        "agent/adopt.json": _adopt(version, templates, steps),
        "agent/catalog.json": catalog,
        "docs/site/llms.txt": _llms(version, catalog["counts"]),
        "agent/self-verify.json": _self_verify(version),
        "agent/templates/proofline-fragment.json": _fragment(
            "<PAID_URL>", "<LOCAL_PAID_URL>", "<START_COMMAND>", "<PROJECT_NAME>", "<TASK_ID>", ["<SCOPE_PATH>"]),
    }
    out = {}
    for path, doc in files.items():
        text = doc if isinstance(doc, str) else json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
        out[path] = text
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="exit 1 if a generated file is stale")
    ap.add_argument("--root", default=ROOT, help="another checkout to read and write")
    ap.add_argument("--fragment", action="store_true", help="print a Proofline task fragment run by the suite")
    ap.add_argument("--paid-url", default="", help="with --fragment: the paid route")
    ap.add_argument("--local-paid-url", default="", help="with --fragment: the loopback paid route")
    ap.add_argument("--start", default="", help="with --fragment: the command that starts the server")
    ap.add_argument("--project", default="my project", help="with --fragment")
    ap.add_argument("--task", default="X402-SELFCHECK", help="with --fragment: the Proofline task id")
    ap.add_argument("--scope", action="append", default=[], help="with --fragment: a path the task may change")
    ap.add_argument("--out", default="", help="with --fragment: write here instead of stdout")
    a = ap.parse_args(argv)
    if a.fragment:
        if not (a.paid_url and a.local_paid_url and a.start):
            ap.error("--fragment needs --paid-url, --local-paid-url and --start")
        doc = _fragment(a.paid_url, a.local_paid_url, a.start, a.project, a.task, a.scope or None)
        text = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
        if a.out:
            with open(a.out, "w", encoding="utf-8") as f:
                f.write(text)
        else:
            sys.stdout.write(text)
        return 0
    root = os.path.abspath(a.root)
    files = build(root)
    stale = []
    for path, text in files.items():
        full = os.path.join(root, path)
        try:
            with open(full, encoding="utf-8") as f:
                current = f.read()
        except OSError:
            current = None
        if current != text:
            stale.append(path)
            if not a.check:
                os.makedirs(os.path.dirname(full), exist_ok=True)
                with open(full, "w", encoding="utf-8") as f:
                    f.write(text)
    if a.check:
        if stale:
            print("stale agent surface: " + ", ".join(stale) + " (run python3 tools/agent_surface.py)", file=sys.stderr)
            return 1
        print(f"agent surface is current: {len(files)} files")
        return 0
    print(f"agent surface written: {len(files)} files" + (f" ({len(stale)} changed)" if stale else " (no change)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
