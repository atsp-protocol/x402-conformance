// The adoption plan as an answer (XC-372): the members of agent/adopt.json one path needs, unchanged. tools/hosted_plan_probe.py
// holds what a server hands out to the same choice of steps.
import { loadAdoption } from "./adopt.js";

/** The paths a caller may ask for, and the step paths each one takes. "end" is the last, optional line of either. */
export const PLAN_PATHS: Record<string, readonly string[]> = { ci: ["ci", "end"], listing: ["ci", "listing", "end"] };

export interface Plan {
  schema: string; suite_version: string; path: string;
  steps: any[]; placeholders: Record<string, any>; templates: Record<string, any>;
  autonomy: any; consent: any; user_actions: any; stop_rules: string[];
}

export function adoptionPlan(path: string = "ci", adoption: any = loadAdoption()): Plan {
  if (!Object.prototype.hasOwnProperty.call(PLAN_PATHS, path))
    throw new Error(`no path ${JSON.stringify(String(path).slice(0, 40))}: there are ${Object.keys(PLAN_PATHS).join(" and ")}`);
  const steps = adoption.steps.filter((s: any) => PLAN_PATHS[path].includes(s.path));
  const written = new Set<string>(steps.flatMap((s: any) => s.writes.map((w: any) => w.template)));
  const users = new Set<string>([...steps.map((s: any) => `step:${s.id}`), ...[...written].map((t) => `template:${t}`)]);
  const pick = (all: Record<string, any>, keep: (key: string, value: any) => boolean) =>
    Object.fromEntries(Object.entries(all).filter(([k, v]) => keep(k, v)));
  return {
    schema: adoption.schema, suite_version: adoption.suite.version, path, steps,
    placeholders: pick(adoption.placeholders, (_, p) => p.used_by.some((u: string) => users.has(u))),
    templates: pick(adoption.templates, (name) => written.has(name)),
    autonomy: adoption.autonomy, consent: adoption.consent, user_actions: adoption.user_actions, stop_rules: adoption.stop_rules,
  };
}
