// XC-388: loaded with --import before one TypeScript test, it writes down every result of a check that did not pass.
//   X402C_RECORD=FILE node --import ./corpus/record/record.mjs --test --test-name-pattern=... ts/dist/test/x.test.js
// The checks return their results to the test and print nothing. So the modules a test file imports from ../src/ are given to
// it through a wrapper: the same exports, with each function's return value looked at on the way out. Nothing is changed in it.
// Each result is written with the names of the tests it came up in, the outer one first: a file's tests run in one process, and
// a failure that one of them saw must not stand for another.
import { AsyncLocalStorage } from "node:async_hooks";
import { appendFileSync } from "node:fs";
import { register } from "node:module";
import { isMainThread } from "node:worker_threads";

const FILE = process.env.X402C_RECORD;
if (isMainThread && FILE) register("./record-hooks.mjs", import.meta.url);

const running = new AsyncLocalStorage();
globalThis.__x402cTest = (register) => new Proxy(register, { apply(target, self, args) {
  const at = args.findLastIndex((a) => typeof a === "function"), fn = args[at];
  if (!fn || fn.length > 1) return Reflect.apply(target, self, args);
  const name = typeof args[0] === "string" ? args[0] : fn.name;
  return Reflect.apply(target, self, args.with(at, function (t) {
    if (typeof t?.test === "function") t.test = globalThis.__x402cTest(t.test.bind(t));
    return running.run([...(running.getStore() ?? []), name], () => fn.call(this, t));
  }));
} });

const isResult = (r) => r !== null && typeof r === "object" && typeof r.check === "string" && /^[A-Z]{1,2}\d+[a-z]?\b/.test(r.check)
  && typeof r.pass === "boolean";
function look(value) {
  const found = isResult(value) ? [value] : Array.isArray(value) ? value.filter(isResult)
    : Array.isArray(value?.results) ? value.results.filter(isResult) : [];
  for (const r of found) if (!r.pass)
    appendFileSync(FILE, JSON.stringify({ tests: running.getStore() ?? [], check: r.check, status: r.status ?? "fail", severity: r.severity ?? "error", detail: r.detail ?? null }) + "\n");
}
globalThis.__x402cRecord = (fn) => typeof fn !== "function" || /^class\b/.test(Function.prototype.toString.call(fn)) ? fn
  : new Proxy(fn, { apply(target, self, args) {
    const out = Reflect.apply(target, self, args);
    if (out instanceof Promise) return out.then((v) => { look(v); return v; });
    look(out);
    return out;
  } });
