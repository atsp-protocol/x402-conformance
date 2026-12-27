// Every workflow that we run and every one that we hand out, read by GitHub's OWN parser (@actions/workflow-parser), as GitHub reads the file when it
// arrives: a key that doesn't exist, an expression that names nothing, a step without `uses` or `run`. YAML that loads is not a workflow yet.
//   (cd tools/workflow-parser && npm ci --ignore-scripts) && node tools/workflow-parser/check.mjs      from the root of the tree
// Handed out: agent/templates, docs/ci, docs/templates, kits/*/ci.yml, what `ci-file` writes (its data file) and each ```yaml block of a page that has a job
// (a block that shows the job alone is read with `on: push` before it).
// It ends with 1 and names file and place when one has an error, or when a place that should hold workflows holds none.
import fs from "node:fs";
import { register } from "node:module";
import path from "node:path";
import { pathToFileURL } from "node:url";

// The parser imports a .json file without saying so, which Node refuses: it is handed over as a module.
register(`data:text/javascript,${encodeURIComponent(`import fs from "node:fs";
export const load = (url, context, next) => url.endsWith(".json") && url.startsWith("file:") ? { format: "module", shortCircuit: true, source: "export default " + fs.readFileSync(new URL(url), "utf8") } : next(url, context);`)}`);
const { parseWorkflow, convertWorkflowTemplate, NoOperationTraceWriter } =
  await import(pathToFileURL(path.join(import.meta.dirname, "node_modules/@actions/workflow-parser/dist/index.js")).href);

/** What GitHub would say of this file: [] when nothing. */
export async function errors(name, content) {
  const read = parseWorkflow({ name, content }, new NoOperationTraceWriter());
  if (read.value) await convertWorkflowTemplate(read.context, read.value);
  return read.context.errors.getErrors().map((e) => e.message);
}
const isWorkflow = (text) => /^\s*jobs:\s*$/m.test(text) && /runs-on:|^\s+uses:/m.test(text);
/** [name, text] of each workflow in the tree at root, by the place it stands in. */
export function workflows(root) {
  const read = (f) => fs.readFileSync(path.join(root, f), "utf8"), list = (d) => (fs.existsSync(path.join(root, d)) ? fs.readdirSync(path.join(root, d)).sort() : []);
  const files = (d, keep = () => true) => list(d).filter((f) => /\.ya?ml$/.test(f) && keep(f)).map((f) => [`${d}/${f}`, read(`${d}/${f}`)]);
  const data = "src/x402conf/fixtures/ci-file.json";
  const written = Object.entries(JSON.parse(read(data)).templates.github).map(([kind, t]) => [`${data}: ${kind}`, t.replace(/<[A-Z][A-Z0-9_]*>/g, "x")]);
  const pages = ["README.md", ...list("docs").filter((f) => f.endsWith(".md")).map((f) => `docs/${f}`)].flatMap((f) =>
    [...read(f).matchAll(/^( *)```ya?ml\n([\s\S]*?)^ *```/gm)].map((m) => [`${f}:${read(f).slice(0, m.index).split("\n").length}`, m[2].replace(new RegExp(`^${m[1]}`, "gm"), "")]).filter(([, t]) => isWorkflow(t)).map(([at, t]) => [at, /^on:/m.test(t) ? t : `on: push\n${t}`]));
  return { ".github/workflows": files(".github/workflows"), "agent/templates": files("agent/templates").filter(([, t]) => isWorkflow(t)), "docs/ci": files("docs/ci").filter(([, t]) => isWorkflow(t)),
    "docs/templates": files("docs/templates").filter(([, t]) => isWorkflow(t)), kits: list("kits").filter((k) => fs.existsSync(path.join(root, "kits", k, "ci.yml"))).map((k) => [`kits/${k}/ci.yml`, read(`kits/${k}/ci.yml`)]),
    "ci-file": written, pages };
}

const bad = [];
let seen = 0;
for (const planted of ["on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    stepz:\n      - run: echo\n", "on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ${{ nothing.here }}\n"]) {
  if (!(await errors("planted.yml", planted)).length) bad.push("the parser takes a workflow that GitHub refuses: this run shows nothing");
}
for (const [place, all] of Object.entries(workflows(process.cwd()))) {
  if (!all.length) bad.push(`${place}: no workflow was found there`);
  for (const [name, text] of all) { seen++; for (const e of await errors(name, text)) bad.push(`${name}: ${e}`); }
}
for (const b of bad) console.error(`workflow-parser: ${b}`);
console.log(`workflow-parser: ${seen} workflows, ${bad.length} errors`);
process.exit(bad.length ? 1 : 0);
