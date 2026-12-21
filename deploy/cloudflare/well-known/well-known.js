// The hosted surface's discovery files (XC-277), built at request time from the Worker's own settings, so nothing
// with a placeholder is ever committed: /.well-known/agent.json (an A2A Agent Card), /.well-known/x402 (a manifest
// listing the paid assessment with the terms its 402 offers) and /llms.txt. A setting that is missing means the file is
// not served (404), never served with a made-up value.
//   MCP_BASE, RANGE_BASE                  the public https addresses of the MCP surface and of the Range
//   X402_PAID_FACILITATOR                 set only when the paid tier is on (paid.ts registers it only then)
//   X402_PAID_NETWORKS                    the paid tier's networks (default both testnets)
//   X402_PAID_PAY_TO_EVM, _SVM, _AMOUNT   the paid tier's pay-to addresses and price (as the container has them)
//   SUITE_VERSION                         the suite version

export const BASE_SEPOLIA = "eip155:84532";
export const SOLANA_DEVNET = "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1";
// Circle's USDC on each testnet: the asset the paid tier prices a full run in (ts/mcp/src/paid.ts).
const USDC = { [BASE_SEPOLIA]: "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
  [SOLANA_DEVNET]: "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU" };
const REPO = "https://github.com/atsp-protocol/x402-conformance";
// The project's one-line description, as registry/metadata.json gives it.
const DESCRIPTION = "x402 payment safety checks: validate a 402 answer, prove a server never serves before settlement.";

const https = (v) => { try { return new URL(v).protocol === "https:" ? String(v).replace(/\/+$/, "") : null; } catch { return null; } };

function terms(env) {
  const nets = String(env.X402_PAID_NETWORKS ?? `${BASE_SEPOLIA},${SOLANA_DEVNET}`).split(",").map((s) => s.trim()).filter(Boolean);
  const amount = String(env.X402_PAID_AMOUNT ?? "").trim();
  if (!/^[1-9][0-9]{0,17}$/.test(amount)) return null;
  const out = [];
  for (const n of nets) {
    const payTo = n === BASE_SEPOLIA ? env.X402_PAID_PAY_TO_EVM : n === SOLANA_DEVNET ? env.X402_PAID_PAY_TO_SVM : null;
    if (!USDC[n] || typeof payTo !== "string" || !payTo) return null;
    out.push({ scheme: "exact", network: n, asset: USDC[n], payTo, amount });
  }
  return out.length ? out : null;
}

// The paid tier is on only when its facilitator is set and its terms are whole (ts/mcp/src/paid.ts registers the
// x402_full_run tool and serves /full-run only then). In free mode nothing here names the assessment.
// The paid run in the words its 402 uses (ts/mcp/src/paid.ts ASSESSMENT; tests/test_assessment_name.py holds them equal).
const ASSESSMENT = "x402 Full External Assessment of one URL, read-only: P1-P7; R16a and R24 with a permission record from its origin; " +
  "D1 with a facilitator that serves one. Local or self-hosted runs cover the rest.";
const paidOn = (env) => Boolean(String(env.X402_PAID_FACILITATOR ?? "").trim()) && terms(env) !== null;

export function agentCard(env) {
  const mcp = https(env.MCP_BASE);
  if (!mcp || !env.SUITE_VERSION) return null;
  return {
    protocolVersion: "0.3.0",
    name: "x402 Conformance",
    description: DESCRIPTION,
    url: `${mcp}/mcp`,
    preferredTransport: "JSONRPC",
    version: String(env.SUITE_VERSION),
    provider: { organization: "Optitransfer", url: REPO },
    documentationUrl: `${REPO}/blob/main/docs/USING.md`,
    capabilities: { streaming: false, pushNotifications: false },
    defaultInputModes: ["application/json"],
    defaultOutputModes: ["application/json"],
    skills: [
      { id: "x402_check_payment_required", name: "Check a 402 answer", tags: ["x402", "payments", "conformance"],
        description: "One unpaid GET to a paid URL; its 402 answer graded against the x402 spec (P1-P7). Free." },
      { id: "x402_explain_check", name: "Explain a check", tags: ["x402", "conformance"],
        description: "What a check tests, how to fix a failure, the corpus cases that show it and its spec anchor. Free." },
      ...(paidOn(env) ? [{ id: "x402_full_run", name: "Full External Assessment", tags: ["x402", "conformance", "paid"],
        description: `${ASSESSMENT} Paid on testnets through x402, free inside a project's free-run window. ` +
          "Also GET /full-run." }] : []),
    ],
  };
}

export function manifest(env) {
  const mcp = https(env.MCP_BASE);
  const t = terms(env);
  if (!mcp || !t || !paidOn(env)) return null;
  return { x402Version: 2, resources: [{ url: `${mcp}/full-run`, description: ASSESSMENT,
    mimeType: "application/json", accepts: t }] };
}

export function llmsTxt(env) {
  const mcp = https(env.MCP_BASE), range = https(env.RANGE_BASE);
  if (!mcp || !range) return null;
  return ["# x402 Conformance", "",
    `> ${DESCRIPTION}`, "",
    "## Hosted", "",
    `- MCP (Streamable HTTP): ${mcp}/mcp`,
    ...(paidOn(env)
      ? [`- ${ASSESSMENT} Paid on testnets, free inside a project's free-run window: ${mcp}/full-run?url=<paid URL>`] : []),
    `- The Range, deliberately broken answers to test a client against: ${range}/range`,
    `- Every check in full (spec text, fix, how it runs, results): ${mcp}/agent/catalog.json`,
    `- Agent card: ${mcp}/.well-known/agent.json`,
    ...(paidOn(env) ? [`- x402 manifest: ${mcp}/.well-known/x402`] : []), "",
    "## Run it yourself", "", `- ${REPO}`, `- ${REPO}/blob/main/docs/USING.md`, ""].join("\n");
}

/** agent/catalog.json as the repository holds it, byte for byte: catalog.js holds the same data, and the generator
 * writes the file with two-space indentation and a final newline (tests/test_full_catalog.py holds the two equal). */
export const catalogText = (catalog) => JSON.stringify(catalog, null, 2) + "\n";

/** The answer for a discovery path, or null when the path is not one of them. `catalog` is agent/catalog.json. */
export function wellKnown(path, env, catalog = null) {
  const json = (o) => o ? new Response(JSON.stringify(o, null, 1), { headers: { "content-type": "application/json" } })
    : new Response("not configured", { status: 404 });
  if (path === "/.well-known/agent.json" || path === "/.well-known/agent-card.json") return json(agentCard(env));
  if (path === "/.well-known/x402") return json(manifest(env));
  if (path === "/agent/catalog.json") {
    return catalog ? new Response(catalogText(catalog), { headers: { "content-type": "application/json" } })
      : new Response("not configured", { status: 404 });
  }
  if (path === "/llms.txt") {
    const t = llmsTxt(env);
    return t ? new Response(t, { headers: { "content-type": "text/plain; charset=utf-8" } }) : new Response("not configured", { status: 404 });
  }
  return null;
}
