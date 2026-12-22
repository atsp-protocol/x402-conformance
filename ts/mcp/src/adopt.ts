// XC-276: the adoption plan (agent/adopt.json) behind MCP elicitation.
//
// agent/adopt.json makes the user's request to adopt x402-conformance the standing consent for repo-write and ci-run,
// and grants a listing only by the user's own merge of the listing pull request. This tool returns the plan's steps only once that request is
// recorded in the session. When it is not, a client that supports elicitation is asked once, through the client; a
// client without elicitation gets the request text and no steps, and nothing is assumed. Once the request is recorded
// nothing is asked again for repo-write or ci-run, and an elicitation answer is never taken as listing consent: the
// listing stays the user's own merge of a second pull request, exactly as adopt.json says.
import { existsSync, readFileSync } from "node:fs";
import type { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { z } from "zod";

export const ADOPT_TOOL = "x402_adopt";
export const REQUEST_TEXT =
  "Adopt x402-conformance in this project? Saying yes lets the agent create a branch and a pull request in your " +
  "repository and add a CI workflow that runs the checks (repo-write and ci-run). It does not list your project: " +
  "a listing is a second pull request, opened only if you ask for it, and only your own merge of it counts.";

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

/** Merge and listing are the user's own acts: no text an agent passes is authority for either.
 *
 * This used to accept any string that contained words like "merge" and "list", so "I do not authorize you to merge or
 * list anything" counted as a grant. Text cannot establish who typed it either, so the refusal is the whole function:
 * a caller that passes grant words gets null, never a decision. */
export function oneGrant(_words: unknown): string | null {
  return null;
}

/** The shape of every answer x402_adopt gives, advertised as its outputSchema: the plan once the request is recorded,
 * the request text for a client that cannot be asked, and no steps when the user said no. */
export const ADOPT_OUTPUT = {
  requested: z.boolean().describe("true once the user's request to adopt is recorded"),
  standing_consent: z.array(z.string()).optional().describe("what the request covers with no further question"),
  listing: z.string().optional().describe("how a listing is granted: only by the user's own merge"),
  listing_granted: z.boolean().optional().describe("always false here: an answer is never listing consent"),
  one_grant: z.string().nullable().optional().describe("always null: merge and listing are the user's own acts"),
  merge_by_agent: z.boolean().optional().describe("always false: the agent never merges or lists"),
  request: z.string().optional().describe("the request text, for a client that cannot be asked through MCP"),
  steps: z.array(z.object({
    id: z.string(), path: z.string().optional().describe("ci first; listing only if the user asks to be listed"),
    title: z.string(), requires_consent: z.boolean(), consent: z.array(z.string()).optional(),
  })).describe("the adoption steps, empty until the request is recorded"),
};

function plan(adoption: any): AdoptResult {
  const steps = adoption.steps.map((s: any) => ({ id: s.id, ...(s.path ? { path: s.path } : {}), title: s.title,
    requires_consent: s.requires_consent,
    ...(s.consent ? { consent: s.consent } : {}) }));
  return {
    text: `Adoption request recorded. Standing consent: ${adoption.autonomy.standing_consent.covers.join(", ")}; ` +
      "nothing more is asked for those. The pull request that adds the CI check lists nothing. A listing is a second pull " +
      "request, only if you ask for it, and is granted only by your own merge of it. " +
      `Steps: ${steps.map((s: any) => s.id).join(", ")}. The full plan is agent/adopt.json.`,
    data: { requested: true, standing_consent: adoption.autonomy.standing_consent.covers,
      listing: "granted only by the user's own merge of the listing pull request",
      listing_granted: false, one_grant: null, merge_by_agent: false, steps },
  };
}

/** One call of x402_adopt. `server` is the low-level server, for the client's capabilities and elicitation. */
export async function adopt(server: Server, session: AdoptionSession, adoption: any = loadAdoption()):
    Promise<AdoptResult> {
  if (session.requested) return plan(adoption);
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
