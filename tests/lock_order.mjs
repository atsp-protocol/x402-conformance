// Two shops on one payment file, in the ORDER that costs a buyer their payment, and not by luck: the first shop is stopped at one line of its start, a second
// one (a process of its own) starts, takes a payment and lives on, and then the first goes on.
//   node lock_order.mjs MODULE FILE judged    stopped after it looked at a dead shop's lock, before it takes the lock over
//   node lock_order.mjs MODULE FILE written   stopped after a look at its own lock, before it writes the file that it will lay over the shop's
//   node lock_order.mjs MODULE FILE renamed   stopped after its last look at its own lock, before it lays its file over the shop's
// It prints what became of it; the second shop's payment must stand in the file, and the first must not hold it.
import { spawn } from "node:child_process";
import fs from "node:fs";
import { syncBuiltinESMExports } from "node:module";
import os from "node:os";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const [module, file, order, second] = process.argv.slice(2), there = `${file}.second`;
const row = (key) => ({ key, ref: key, validBefore: 9e9, state: "settled", requirements: {} });
const locks = () => fs.readdirSync(path.dirname(file)).filter((x) => x.startsWith(`${path.basename(file)}.lock`)).map((x) => path.join(path.dirname(file), x));
const wait = (ms) => Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, ms);
const until = (what) => { for (let i = 0; i < 300; i++) { if (fs.existsSync(what)) return; wait(100); } throw new Error("the second shop did not start"); };

let child, stopped = false;
if (!second) {
  if (order === "judged") fs.writeFileSync(`${file}.lock`, JSON.stringify({ host: os.hostname(), pid: 2 ** 22 - 1, id: "a shop that is dead" }));
  const stop = () => {
    stopped = true;
    if (order !== "judged") for (const l of locks()) fs.utimesSync(l, 1, 1);   // stopped for long: its lock is silent
    child = spawn(process.execPath, [fileURLToPath(import.meta.url), module, file, order, "second"], { stdio: "inherit" });
    until(there);
  };
  const { statSync, renameSync, openSync, writeFileSync } = fs, tmp = (p) => order === "written" && !stopped && String(p).startsWith(`${file}.tmp`);
  fs.statSync = (p, ...rest) => { const r = statSync(p, ...rest); if (order === "judged" && !stopped && String(p) === path.resolve(`${file}.lock`)) stop(); return r; };
  fs.renameSync = (a, b) => { if (order === "renamed" && !stopped && String(b) === file) stop(); return renameSync(a, b); };
  fs.openSync = (p, ...rest) => { if (tmp(p)) stop(); return openSync(p, ...rest); };
  fs.writeFileSync = (p, ...rest) => { if (tmp(p)) stop(); return writeFileSync(p, ...rest); };
  syncBuiltinESMExports();
}
const m = await import(pathToFileURL(path.resolve(module)).href);
const open = () => (m.openPaymentFile ? m.openPaymentFile(file, () => false) : m.openPayments(file));
if (second) {
  open().write(row("paid"), m.openPaymentFile ? true : { room: true });
  fs.writeFileSync(there, "");
  setInterval(() => {}, 1000);
} else {
  let holds = true, why = "";
  try { open(); } catch (e) { holds = false; why = String(e.message); }
  console.log(JSON.stringify({ stopped, holds, why, kept: fs.readFileSync(file, "utf8").includes('"paid"') }));
  child?.kill("SIGKILL");
  process.exit(0);
}
