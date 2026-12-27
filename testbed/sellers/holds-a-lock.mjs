// Sound, and called faulty by R14 of 2.1.0: it holds a lock while it runs, and a second one that starts before the first is gone ends.
import fs from "node:fs";
import { startShop } from "../lib/shop.mjs";
const lock = `${process.env.STORE}.lock`, there = (pid) => { try { process.kill(pid, 0); return true; } catch { return false; } };
if (fs.existsSync(lock) && there(Number(fs.readFileSync(lock, "utf8")))) { console.error("another shop holds the lock"); process.exit(1); }
fs.writeFileSync(lock, String(process.pid));
await startShop();
