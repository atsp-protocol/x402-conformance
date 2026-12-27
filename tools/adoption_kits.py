"""Generate one adoption kit per x402 SDK under kits/.

A kit is what a project needs to put x402-conformance in its own CI: the workflow file for that repository,
the README badge line, and the pull request text. It is generated from agent/templates, so the wording stays
the same everywhere, and it is outward text: it goes into other people's repositories, so it carries no
internal term and no AI attribution.

Nothing here opens a pull request or an issue anywhere. Each opening is the owner's yes, one by one.

Usage: python3 tools/adoption_kits.py            write kits/
       python3 tools/adoption_kits.py --check    exit 1 when a kit is stale
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BADGE = ("[![Tested with x402-conformance](https://img.shields.io/badge/tested%20with%20x402--conformance-2ea44f)]"
         "(https://github.com/atsp-protocol/x402-conformance)")

# The kits run in probe mode (Sheet C.1): the suite's Action starts the example against its facilitator double on
# loopback and hands the server that double's address as X402_FACILITATOR_URL; the examples read FACILITATOR_URL, so the
# start line maps one to the other, and nothing reaches an outside facilitator. The examples also refuse to start
# without pay-to addresses. The suite warns of one nobody can be paid at, so a step of the kit's template makes a fresh key
# for each run, with what the example has installed, and passes its address on in $GITHUB_ENV under these two names.
ENV = "EVM_ADDRESS=$PAY_TO_EVM SVM_ADDRESS=$PAY_TO_SOLANA FACILITATOR_URL=$X402_FACILITATOR_URL"
REPO = "https://github.com/x402-foundation/x402"
COMMIT = "5a7491165101cfeb52125fed3e7dd364978ed236"


def _kit(sdk: str, project: str, example: str, runtime: str, start: str, row: str) -> dict[str, str]:
    return {"sdk": sdk, "project": project, "repo": REPO, "commit": COMMIT, "example": example, "default_branch": "main",
            "row": row, "runtime": runtime, "start": f"cd {example} && {ENV} {start}", "port": "4021",
            "route": "/weather"}


# One entry per SDK the signed XC-293 names, each an example server in the SDK's own repository at the pinned commit.
KITS: dict[str, dict[str, str]] = {
    "express": _kit("@x402/express", "x402 Express example", "examples/typescript/servers/express", "node", "npm run dev",
                    "express-example"),
    "hono": _kit("@x402/hono", "x402 Hono example", "examples/typescript/servers/hono", "node", "npm run dev",
                 "hono-example"),
    "core": _kit("@x402/core", "x402 core example (a custom server on @x402/core)", "examples/typescript/servers/custom",
                 "node", "npm run dev", "core-custom-example"),
    "python": _kit("x402 (Python SDK)", "x402 Python Flask example", "examples/python/servers/flask", "python",
                   ".venv/bin/python main.py", "python-flask-example"),
    "fastapi": _kit("x402 FastAPI example", "x402 FastAPI example", "examples/python/servers/fastapi", "python",
                    ".venv/bin/python main.py", "fastapi-example"),
}
# One image per kit: the SDK's own example app at the pinned commit, unchanged, built so the kit test can run it with
# the network off. The owner builds and pushes them (private, ghcr.io/atsp-protocol/x402c-kit-<slug>); kits/images.json
# then pins each by digest. Base images are pinned by index digest; the upstream source by commit.
NODE_BASE = "node:22-bookworm-slim@sha256:c88745c2d38bc82ba20d2bdfdb18423b1d2b8968dbcfc6dbae140044ed14b31e"
PYTHON_BASE = "python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2"
PNPM = "11.1.1"   # upstream's packageManager (typescript/package.json)
UV = "0.14.0"     # upstream requires uv >= 0.13.4 (each Python example's pyproject.toml)
LICENSE = "Apache-2.0"   # x402-foundation/x402's LICENSE at the pinned commit
IMAGES: dict[str, dict[str, str]] = {
    "express": {"sdk": "@x402/express", "kind": "node", "example": "examples/typescript/servers/express",
                "package": "@x402/express-server-example", "cmd": '["npm", "run", "dev"]'},
    "hono": {"sdk": "@x402/hono", "kind": "node", "example": "examples/typescript/servers/hono",
             "package": "@x402/hono-server-example", "cmd": '["npm", "run", "dev"]'},
    "core": {"sdk": "@x402/core", "kind": "node", "example": "examples/typescript/servers/custom",
             "package": "@x402/custom-server-example", "cmd": '["npm", "run", "dev"]'},
    "fetch": {"sdk": "@x402/fetch", "kind": "node", "example": "examples/typescript/clients/fetch",
              "package": "@x402/fetch-client-example", "cmd": '["npm", "start"]'},
    "python": {"sdk": "the x402 Python SDK (Flask)", "kind": "python", "example": "examples/python/servers/flask",
               "cmd": '["python3", "main.py"]'},
    "fastapi": {"sdk": "the x402 Python SDK (FastAPI)", "kind": "python", "example": "examples/python/servers/fastapi",
                "cmd": '["python3", "main.py"]'},
}


def dockerfile(slug: str) -> str:
    i = IMAGES[slug]
    base = NODE_BASE if i["kind"] == "node" else PYTHON_BASE
    head = [
        "# syntax=docker/dockerfile:1.7",
        "# Generated by tools/adoption_kits.py from its IMAGES table: edit it there, not here.",
        f"# The example app of {i['sdk']}: {i['example']} of x402-foundation/x402",
        f"# at {COMMIT}, unchanged, built so x402-conformance's kit test can run it with the network off.",
        f"FROM {base}",
        'LABEL org.opencontainers.image.source="https://github.com/atsp-protocol/x402-conformance" \\',
        f'      org.opencontainers.image.description="example app of {i["sdk"]} built for our offline test '
        f'(x402-foundation/x402 {i["example"]} at {COMMIT[:12]}, unchanged)" \\',
        f'      org.opencontainers.image.licenses="{LICENSE}" \\',
        f'      org.opencontainers.image.revision="{COMMIT}" \\',
        f'      org.opencontainers.image.base.name="docker.io/library/{base.split("@")[0]}"',
    ]
    src = [f"ADD --keep-git-dir=false {REPO}.git#{COMMIT} /src",
           "RUN mkdir -p /licenses && cp /src/LICENSE /licenses/x402-LICENSE"]
    if i["kind"] == "node":
        body = [f"RUN corepack enable && corepack prepare pnpm@{PNPM} --activate", *src,
                "WORKDIR /src/examples/typescript",
                f'RUN pnpm install --frozen-lockfile --filter "{i["package"]}..." && '
                f'pnpm --filter "{i["package"]}^..." run build',
                f"WORKDIR /src/{i['example']}",
                "USER node"]
    else:
        body = [f"RUN pip install --no-cache-dir uv=={UV}", *src, f"WORKDIR /src/{i['example']}",
                "RUN uv sync --frozen --no-dev",
                f'ENV PATH="/src/{i["example"]}/.venv/bin:$PATH"',
                "RUN useradd --system --no-create-home --shell /usr/sbin/nologin kit",
                "USER kit"]
    tail = (["EXPOSE 4021"] if "/servers/" in i["example"] else []) + [f"CMD {i['cmd']}"]
    return "\n".join(head + body + tail) + "\n"


# @x402/fetch is a client library: its kit runs in conformance.yml's client mode (XC-298), so it is a client kit below,
# not a probe-mode one. Nothing is pending.
PENDING: tuple[str, ...] = ()
# The six SDKs the signed XC-293 description names, in its order.
NAMED_SDKS: tuple[str, ...] = ("@x402/express", "@x402/hono", "@x402/core", "@x402/fetch", "x402 (Python SDK)",
                               "x402 FastAPI example")

# The gates for text that leaves this repository. Internal terms would leak the machinery; an AI attribution would
# follow the kit into someone else's commits, which the owner forbids.
OUTWARD = ("proofline", "xc-", "oc-7", "seat", "hivevault", "owner key", "internal", "todo", "placeholder",
           "example.com", "lorem ipsum")
# The repository's own attribution pattern, imported from tools/vv.py (its HYGIENE rule "attribution"), not copied: one
# definition, and no product names in this file.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vv as _vv  # noqa: E402

ATTRIBUTION = tuple(p for p, what in _vv.HYGIENE if what == "attribution")


def gate(text: str) -> list[str]:
    """Every forbidden term in text, lowercased and sorted. Empty means it may go outward."""
    low = text.lower()
    return sorted({t for t in OUTWARD if t in low} | {p for p in ATTRIBUTION if re.search(p, low)})


def _read(rel: str, root: str = ROOT) -> str:
    with open(os.path.join(root, rel), encoding="utf-8") as f:
        return f.read()


def _fill(text: str, values: dict[str, str]) -> str:
    for k, v in values.items():
        text = text.replace(f"<{k}>", v)
    return text


SETUP = {"node": ("actions/setup-node@v4", "node-version", "22"),
         "python": ("actions/setup-python@v5", "python-version", "3.12")}


def install_command(slug: str) -> str:
    """The example's own install, as its repository pins it (pnpm in the TypeScript workspace, uv for Python)."""
    i = IMAGES[slug]
    if i["kind"] == "node":
        return (f"corepack enable && corepack prepare pnpm@{PNPM} --activate && cd examples/typescript && "
                f'pnpm install --frozen-lockfile --filter "{i["package"]}..." && '
                f'pnpm --filter "{i["package"]}^..." run build')
    return f"pip install uv=={UV} && cd {i['example']} && uv sync --frozen --no-dev"


def pull_request_text(k: dict[str, str], tag: str) -> str:
    return "\n".join([
        f"Adds `.github/workflows/x402-conformance.yml`, which checks {k['project']} with x402-conformance in this "
        "repository's own CI: on each commit to " + k["default_branch"] + ", on each release, weekly and on demand.",
        "",
        "## What it does",
        "",
        f"It installs the example as this repository does, then runs the suite's Action "
        f"(`atsp-protocol/x402-conformance@{tag}`) in probe mode: the Action starts the example against its own "
        "facilitator double on loopback and checks its paid route (R0-R10 and the 402 answer). The example's start line "
        "points it at that double, so nothing reaches an outside facilitator. It never pays: only the double is paid. The "
        "example is paid at the addresses of throwaway keys, which a step makes for each run and keeps in the job's "
        "temporary folder until the job ends. It reads no secret.",
        "",
        "## What it does not do",
        "",
        "It lists nothing: no row in the x402-conformance matrix, no public result. The results stay in this "
        "repository's CI. To be listed later, see "
        "https://github.com/atsp-protocol/x402-conformance/blob/main/docs/GET-LISTED.md.",
        "",
        "Nothing else in your repository changes.",
        ""])


def kit_files(slug: str, root: str = ROOT) -> dict[str, str]:
    k = KITS[slug]
    # agent_surface and the version come from this tool's own checkout; --root only changes where the templates and
    # kits are read and written (the tests point it at a copy).
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import agent_surface  # noqa: PLC0415  (the one place the major tag and the kit templates are named)
    path = agent_surface.KIT_TEMPLATE_FILES[f"github-actions-probe-{k['runtime']}-example.yml"][0]
    tag = agent_surface.major_tag(agent_surface.tree_version(ROOT))
    action, key, version = SETUP[k["runtime"]]
    ci = _fill(_read(path, root), {
        "DEFAULT_BRANCH": k["default_branch"], "SETUP_ACTION": action, "SETUP_KEY": key, "SETUP_VERSION": version,
        "INSTALL_COMMAND": install_command(slug), "EXAMPLE": k["example"], "MAJOR_TAG": tag,
        "START_COMMAND": k["start"], "PORT": k["port"], "ROUTE": k["route"]})
    return {f"kits/{slug}/ci.yml": ci, f"kits/{slug}/README-badge.md": BADGE + "\n",
            f"kits/{slug}/PULL-REQUEST.md": pull_request_text(k, tag)}


# Client kits (Sheet C.2, XC-298): the reusable workflow's type client grades a client package with no network, against
# the suite's own seller and facilitator doubles. The package is a few lines that use the SDK exactly as its upstream
# example does (examples/typescript/clients/fetch at the pinned commit), mapped to the client run contract
# (docs/MATRIX.md): the URL is the last argument, the throwaway key is X402_CLIENT_KEY, its network X402_CLIENT_NETWORK,
# and the answer is one JSON line on stdout. The kit adds that package to the SDK's repository beside the example.
CLIENT_KITS: dict[str, dict[str, str]] = {
    "fetch": {"sdk": "@x402/fetch", "project": "the x402 fetch client", "default_branch": "main",
              "row": "fetch-client", "path": "examples/typescript/clients/x402-conformance", "version": "2.35.0"},
}
CLIENT_BIN = "x402-conformance-fetch-client"
# The client run installs the package as a dependency (into node_modules) and runs its words with node_modules/.bin on
# PATH, so the package names its run command as a bin, and the kit starts it by that name.
CLIENT_RUN = """#!/usr/bin/env node
// The x402-conformance client run contract (docs/MATRIX.md, 'Client run contract'): the URL to fetch
// is the last argument, the throwaway key is X402_CLIENT_KEY and its network X402_CLIENT_NETWORK, and the answer is
// one JSON line on stdout. The SDK is used as examples/typescript/clients/fetch uses it.
// This is a test: it buys from the suite's own seller with a key that holds nothing. Don't copy it to pay:
// examples/buyer in the x402-conformance repository is made for that.
import { x402Client, wrapFetchWithPayment, x402HTTPClient } from "@x402/fetch";
import { ExactEvmScheme } from "@x402/evm/exact/client";
import { ExactSvmScheme } from "@x402/svm/exact/client";
import { privateKeyToAccount } from "viem/accounts";
import { createKeyPairSignerFromBytes } from "@solana/kit";
import { base58 } from "@scure/base";

const url = process.argv[process.argv.length - 1];
const key = process.env.X402_CLIENT_KEY ?? "";
const network = process.env.X402_CLIENT_NETWORK ?? "";
const client = new x402Client();
client.setSpendControls({ maxAmountPerPayment: "$1" });
if (network.startsWith("eip155:")) {
  client.register("eip155:*", new ExactEvmScheme(privateKeyToAccount(key)));
} else {
  client.register("solana:*", new ExactSvmScheme(await createKeyPairSignerFromBytes(base58.decode(key))));
}
const response = await wrapFetchWithPayment(fetch, client)(url, { method: "GET" });
// as the example does: the HTTP client reads the answer, and refuses one it must not deliver (an error exits non-zero)
await new x402HTTPClient(client).processResponse(response.clone());
const headers = Object.fromEntries(response.headers);
console.log(JSON.stringify({ response: { status: response.status, headers, body: await response.text() } }));
"""


def client_kit_files(slug: str) -> dict[str, str]:
    k = CLIENT_KITS[slug]
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import agent_surface  # noqa: PLC0415
    tag = agent_surface.major_tag(agent_surface.tree_version(ROOT))
    v = k["version"]
    pkg = {"name": CLIENT_BIN, "private": True, "version": "1.0.0", "type": "module", "bin": {CLIENT_BIN: "run.mjs"},
           "dependencies": {"@x402/fetch": v, "@x402/evm": v, "@x402/svm": v, "@scure/base": "^1.2.6",
                            "@solana/kit": "^8.5.0", "viem": "^2.48.11"}}
    ci = "\n".join([
        "# x402-conformance in CI, client mode: the suite's reusable workflow grades this client package with no network,",
        "# against its own seller and facilitator doubles. It lists nothing, pays nothing and reads no secret.",
        "name: x402-conformance", "on:", "  push:", f"    branches: [{k['default_branch']}]", "  release:",
        "    types: [published]", "  schedule:", '    - cron: "41 4 * * 2"', "  workflow_dispatch:", "jobs:", "  x402:",
        # the called workflow signs its own result; GitHub does not start it from a job that grants less (XC-332)
        "    permissions:", "      contents: read", "      id-token: write", "      attestations: write",
        f"    uses: atsp-protocol/x402-conformance/.github/workflows/conformance.yml@{tag}", "    with:",
        f"      row: {k['row']}", f"      path: {k['path']}", "      type: client", "      runtime: node",
        f"      start: {CLIENT_BIN}", '      port: "4020"', "      route: /paid", ""])
    pr = "\n".join([
        f"Adds a client-mode check of {k['project']}: `.github/workflows/x402-conformance.yml` and a small package in "
        f"`{k['path']}/` (`run.mjs`, `package.json`).",
        "",
        "## What it does",
        "",
        f"The suite's reusable workflow (`conformance.yml@{tag}`, type client) installs the package and runs it with no "
        "network at all, against the suite's own seller and facilitator doubles inside its container, with a throwaway "
        "key made there. `run.mjs` uses @x402/fetch exactly as `examples/typescript/clients/fetch` does, mapped to the "
        "suite's client run contract: the URL is the last argument, the key comes from X402_CLIENT_KEY, and the answer "
        "is one JSON line. It never pays and reads no secret. The workflow file grants `id-token: write` and "
        "`attestations: write` because the called workflow signs its own result; it can read this repository and not "
        "change it.",
        "",
        "## What it does not do",
        "",
        "It lists nothing: no row in the x402-conformance matrix, no public result. The results stay in this "
        "repository's CI. To be listed later, see "
        "https://github.com/atsp-protocol/x402-conformance/blob/main/docs/GET-LISTED.md.",
        "",
        "Nothing else in your repository changes.",
        ""])
    return {f"kits/{slug}/ci.yml": ci, f"kits/{slug}/run.mjs": CLIENT_RUN,
            f"kits/{slug}/package.json": json.dumps(pkg, indent=2) + "\n",
            f"kits/{slug}/README-badge.md": BADGE + "\n", f"kits/{slug}/PULL-REQUEST.md": pr}


def build(root: str = ROOT) -> dict[str, str]:
    out: dict[str, str] = {}
    for slug in KITS:
        out.update(kit_files(slug, root))
    for slug in CLIENT_KITS:
        out.update(client_kit_files(slug))
    for slug in IMAGES:
        out[f"kits/{slug}/Dockerfile"] = dockerfile(slug)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="exit 1 if a kit is stale")
    ap.add_argument("--root", default=ROOT, help="another checkout (the tests use a copy)")
    a = ap.parse_args(argv)
    root = os.path.abspath(a.root)
    files = build(root)
    stale = []
    for rel, text in files.items():
        full = os.path.join(root, rel)
        try:
            with open(full, encoding="utf-8") as f:
                current = f.read()
        except OSError:
            current = None
        if current != text:
            stale.append(rel)
            if not a.check:
                os.makedirs(os.path.dirname(full), exist_ok=True)
                with open(full, "w", encoding="utf-8") as f:
                    f.write(text)
    if a.check:
        if stale:
            print("stale kits: " + ", ".join(stale) + " (run python3 tools/adoption_kits.py)", file=sys.stderr)
            return 1
        print(f"kits current: {len(files)} files, {len(KITS) + len(CLIENT_KITS)} SDK(s), {len(PENDING)} pending")
        return 0
    print(f"kits written: {len(files)} files" + (f" ({len(stale)} changed)" if stale else " (no change)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
