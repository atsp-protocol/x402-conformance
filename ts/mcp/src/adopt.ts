// XC-276: the adoption plan (agent/adopt.json) behind MCP elicitation.
//
// agent/adopt.json makes the user's request to adopt x402-conformance the standing consent for repo-write and ci-run,
// and grants a listing only by the user's own merge. This tool returns the plan's steps only once that request is
// recorded in the session. When it is not, a client that supports elicitation is asked once, through the client; a
// client without elicitation gets the request text and no steps, and nothing is assumed. Once the request is recorded
// nothing is asked again for repo-write or ci-run, and an elicitation answer is never taken as listing consent: the
// listing stays the user's own merge of the pull request, exactly as adopt.json says.
import { existsSync, readFileSync } from "node:fs";
import type { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { z } from "zod";

export const ADOPT_TOOL = "x402_adopt";
export const REQUEST_TEXT =
  "Adopt x402-conformance in this project? Saying yes lets the agent create a branch and a pull request in your " +
  "repository and add a CI workflow that runs the checks (repo-write and ci-run). It does not list your project: " +
  "a listing happens only if you merge that pull request yourself.";

/** adopt.json as shipped in the package (dist/agent/adopt.json), or in a checkout of the repository. */
export function loadAdoption(): any {
  for (const rel of ["../agent/adopt.json", "../../../../agent/adopt.json"]) {
    const u = new URL(rel, import.meta.url);
    if (existsSync(u)) return JSON.parse(readFileSync(u, "utf8"));
  }
  throw new Error("agent/adopt.json is not in this package");
}

export class AdoptionSession {
  requested = false;
}

export interface AdoptResult { text: string; data: Record<string, unknown> }

/** XC-289: the one grant, only from the words the user typed in their own adoption request (passed by the agent as
 * `grant`), never from an elicitation answer. It counts only if those words name both merge and listing. */
export function oneGrant(words: unknown): string | null {
  if (typeof words !== "string") return null;
  const w = words.trim();
  return w && /\bmerg/i.test(w) && /\blist/i.test(w) ? w : null;
}

/** The shape of every answer x402_adopt gives, advertised as its outputSchema: the plan once the request is recorded,
 * the request text for a client that cannot be asked, and no steps when the user said no. */
export const ADOPT_OUTPUT = {
  requested: z.boolean().describe("true once the user's request to adopt is recorded"),
  standing_consent: z.array(z.string()).optional().describe("what the request covers with no further question"),
  listing: z.string().optional().describe("how a listing is granted: only by the user's own merge"),
  listing_granted: z.boolean().optional().describe("always false here: an answer is never listing consent"),
  one_grant: z.string().nullable().optional().describe("the user's own grant words, verbatim, when they named merge and listing (XC-289)"),
  merge_by_agent: z.boolean().optional().describe("true only with a one grant: the agent may merge its own pull request"),
  request: z.string().optional().describe("the request text, for a client that cannot be asked through MCP"),
  steps: z.array(z.object({
    id: z.string(), title: z.string(), requires_consent: z.boolean(), consent: z.array(z.string()).optional(),
  })).describe("the adoption steps, empty until the request is recorded"),
};

function plan(adoption: any, grant: string | null = null): AdoptResult {
  const steps = adoption.steps.map((s: any) => ({ id: s.id, title: s.title, requires_consent: s.requires_consent,
    ...(s.consent ? { consent: s.consent } : {}) }));
  return {
    text: `Adoption request recorded. Standing consent: ${adoption.autonomy.standing_consent.covers.join(", ")}; ` +
      "nothing more is asked for those. The listing is granted only by your own merge of the pull request. " +
      `Steps: ${steps.map((s: any) => s.id).join(", ")}. The full plan is agent/adopt.json.`,
    data: { requested: true, standing_consent: adoption.autonomy.standing_consent.covers,
      listing: grant ? "granted by the user's one grant, quoted verbatim in the pull request description"
        : "granted only by the user's own merge of the pull request",
      listing_granted: false, one_grant: grant, merge_by_agent: grant !== null, steps },
  };
}

/** One call of x402_adopt. `server` is the low-level server, for the client's capabilities and elicitation. */
export async function adopt(server: Server, session: AdoptionSession, adoption: any = loadAdoption(),
    grantWords?: unknown): Promise<AdoptResult> {
  const grant = oneGrant(grantWords);
  if (grant) session.requested = true;   // the user's own words asking to adopt, with the grant: no question needed
  if (session.requested) return plan(adoption, grant);
  if (!server.getClientCapabilities()?.elicitation) {
    return { text: `${REQUEST_TEXT} This client cannot be asked through MCP, so nothing is assumed: ask the user, and ` +
        "call this tool again with their request in the conversation.",
      data: { requested: false, request: REQUEST_TEXT, steps: [] } };
  }
  const answer = await server.elicitInput({
    message: REQUEST_TEXT,
    requestedSchema: { type: "object", properties: { adopt: { type: "boolean", title: "Adopt x402-conformance here" } },
      required: ["adopt"] },
  });
  if (answer.action === "accept" && answer.content?.adopt === true) {
    session.requested = true;
    return plan(adoption);   // an elicitation answer never carries the one grant
  }
  return { text: "Not adopted: the user did not ask for it. Nothing was changed.",
    data: { requested: false, steps: [] } };
}
