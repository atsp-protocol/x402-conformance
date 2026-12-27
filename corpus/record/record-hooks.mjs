// The loader half of record.mjs. A test file's import of ../src/x.js becomes x.js?recorded, which gives on every export, and its
// import of node:test one that keeps the running test's name.
import { readFile } from "node:fs/promises";

const TEST = "x402c-record:test";

export async function resolve(specifier, context, next) {
  if (specifier === "node:test" && /\/dist\/test\/[^/]+\.js$/.test(context.parentURL ?? "")) return { url: TEST, shortCircuit: true };
  const r = await next(specifier, context);
  return /\/ts\/(?:mcp\/)?dist\/test\/[^/]+\.js$/.test(context.parentURL ?? "") && /\/dist\/src\/[^/?]+\.js$/.test(r.url)
    ? { ...r, url: `${r.url}?recorded`, shortCircuit: true } : r;
}

export async function load(url, context, next) {
  if (url === TEST) return { format: "module", shortCircuit: true, source: 'import * as t from "node:test";\nexport * from "node:test";\n' +
    'export const test = globalThis.__x402cTest(t.test), it = globalThis.__x402cTest(t.it);\nexport default test;\n' };
  if (!url.endsWith("?recorded")) return next(url, context);
  const real = url.slice(0, -"?recorded".length);
  const code = await readFile(new URL(real), "utf8");
  const names = [...code.matchAll(/^export (?:async )?function\*? (\w+)/gm)].map((m) => m[1]);
  // index.js hands on what others make: a test that imports a check from there is recorded too
  for (const [, list] of code.matchAll(/^export \{([^}]*)\} from /gm)) names.push(...list.split(",").map((n) => n.trim().split(" as ").at(-1)).filter((n) => /^\w+$/.test(n)));
  return { format: "module", shortCircuit: true, source: `import * as m from ${JSON.stringify(real)};\nexport * from ${JSON.stringify(real)};\n` +
    names.map((n) => `export const ${n} = globalThis.__x402cRecord(m.${n});`).join("\n") };
}
