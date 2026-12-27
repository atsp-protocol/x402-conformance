// The record of a shop's payments, in a file: what hardened-server.ts remembers, kept over a restart. One small file to copy with it.
//
// One line of JSON for each change, on the disk (fsync) before the call returns; the last line of a payment is what holds. A write that a
// crash cut off is the last line without an end, and is left out at the next start; any other damaged line stops the shop, because a payment
// that nobody remembers is a buyer who pays twice.
// ONE PROCESS FOR EACH FILE. A lock beside it names the holder, and a second shop refuses to start. Two replicas need a shared store that
// reserves a payment in one atomic step in place of this file.
import { randomUUID } from "node:crypto";
import { closeSync, existsSync, fsyncSync, ftruncateSync, openSync, readdirSync, readFileSync, renameSync, rmSync, statSync, utimesSync, writeFileSync, writeSync } from "node:fs";
import { hostname } from "node:os";
import { basename, dirname, join, resolve } from "node:path";
const LEAVES_MS = 5_000; // how long a new shop waits for the one before it to be gone: a shop is started again the moment it was ended
const SILENT_MS = 10_000; // a holder touches its lock while it lives; one that hasn't for so long is gone
// The locks have a number: <file>.lock, then .lock.1, .lock.2 and so on, and the highest one is the holder's. A shop that finds that one left, dead or
// silent makes the next number, which only one process can do, and it holds the file only if the lock it judged is still there as it was: the winner of a
// number takes the lower ones away from the lowest up, so then nobody has had this number before. A lock is never taken away by its bare name, and
// a shop that ends marks its own and leaves it there, so that a number never comes twice.
/** For a program that starts its shop anew without ending: lets go of the file that this process holds under this name. */
export const closePaymentFile = (file) => HERE.get(resolve(file))?.();
const HERE = new Map(); // the files that this process holds: a lock with its own number can be a dead shop's, so the process itself has to know
function hold(file) {
    const me = { host: hostname(), pid: process.pid, id: randomUUID() }, patience = Date.now() + LEAVES_MS;
    const dir = dirname(resolve(file)), base = `${basename(file)}.lock`, name = (n) => join(dir, n ? `${base}.${n}` : base);
    if (HERE.has(resolve(file)))
        throw new Error(`${file} is open in this program already: one for each file`);
    const numbers = () => readdirSync(dir).filter((x) => x === base || (x.startsWith(`${base}.`) && /^[1-9]\d{0,14}$/.test(x.slice(base.length + 1))))
        .map((x) => Number(x.slice(base.length + 1))).sort((a, b) => a - b);
    const look = (n) => { try {
        return { touched: statSync(name(n)).mtimeMs, text: readFileSync(name(n), "utf8") };
    }
    catch {
        return null;
    } };
    const said = (text = "") => { try {
        return JSON.parse(text) ?? {};
    }
    catch {
        return {};
    } };
    // A process that ended and that nobody has waited for keeps its number (Linux says so in /proc): it holds nothing any more.
    const ended = (pid) => { try {
        return /^[ZX]/.test(readFileSync(`/proc/${pid}/stat`, "utf8").replace(/^.*\) /s, ""));
    }
    catch {
        return false;
    } };
    const alive = (pid) => { try {
        process.kill(pid, 0);
        return !ended(pid);
    }
    catch (e) {
        return e.code === "EPERM";
    } };
    const first = new Map(); // when a lock had been touched at the first look at it
    let n = 0;
    for (let tries = 0;; tries++) {
        if (tries > 10_000)
            throw new Error(`${file}: no lock could be had`);
        const top = numbers().at(-1), before = top === undefined ? null : look(top);
        if (top !== undefined) {
            if (!before)
                continue; // it went between the two looks
            const h = said(before.text), here = h.host === me.host;
            if (!first.has(top))
                first.set(top, before.touched);
            // Its number alone proves nothing: after a restart of the machine another program can have it.
            const held = !h.left && Date.now() - before.touched < SILENT_MS && (!here || (h.pid !== me.pid && alive(h.pid)));
            // One on another machine (a container that was made anew has another name) can't be asked whether it lives: its lock is waited for
            // until it is touched again, or silent for long enough.
            if (held && (Date.now() < patience || (!here && before.touched === first.get(top)))) {
                Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 100);
                continue;
            }
            if (held)
                throw new Error(`${file} is in use by another shop (process ${h.pid} on ${h.host}): one process for each file`);
        }
        n = top === undefined ? 0 : top + 1;
        try {
            writeFileSync(name(n), JSON.stringify(me), { flag: "wx", mode: 0o600 });
        }
        catch (e) {
            if (e.code === "EEXIST")
                continue;
            throw e;
        }
        const now = top === undefined ? null : look(top);
        if (top === undefined ? numbers().at(-1) === 0 : now && now.touched === before.touched && now.text === before.text)
            break;
        rmSync(name(n), { force: true });
    }
    for (const old of numbers())
        if (old < n)
            rmSync(name(old), { force: true });
    // What a shop before this one may still lay over the file: it was stopped between its last look at the lock and its rename. That file goes BEFORE
    // this shop reads: the rename was sooner, and is read, or it finds nothing to rename. One with a higher number is of a shop after this one.
    const tmp = `${basename(file)}.tmp.`;
    for (const x of readdirSync(dir))
        if (x.startsWith(tmp) && !(Number(x.slice(tmp.length)) > n))
            rmSync(join(dir, x), { force: true });
    // The next number first: whoever has it took this one away before.
    const ours = () => !existsSync(name(n + 1)) && said(look(n)?.text).id === me.id;
    const leave = () => {
        clearInterval(beat);
        HERE.delete(resolve(file));
        process.off("exit", leave);
        try {
            if (ours())
                writeFileSync(name(n), JSON.stringify({ ...me, left: true }));
        }
        catch { /* the next shop sees that this process has ended */ }
    };
    const beat = setInterval(() => { try {
        if (ours())
            utimesSync(name(n), new Date(), new Date());
    }
    catch { /* the next write says it */ } }, SILENT_MS / 4);
    beat.unref();
    process.once("exit", leave);
    HERE.set(resolve(file), leave);
    return { mine: () => { if (!ours())
            throw new Error(`${file}: another shop has taken this file over`); }, leave, tmp: `${file}.tmp.${n}` };
}
/** `mayGo`: whether a payment's row is old enough to be left out; it is asked at the start, once an hour, and when the file is full. */
export function openPaymentFile(file, mayGo, maxBytes = 64 * 1024 * 1024) {
    const lock = hold(file), rows = new Map();
    let fd, bytes = 0, nextSweep = 0;
    const sweep = () => {
        lock.mine();
        for (const [key, row] of rows)
            if (mayGo(row))
                rows.delete(key);
        const all = [...rows.values()].map((r) => JSON.stringify(r) + "\n").join(""), fresh = openSync(lock.tmp, "w", 0o600);
        try {
            writeFileSync(fresh, all);
            fsyncSync(fresh);
        }
        finally {
            closeSync(fresh);
        }
        lock.mine(); // a process that was stopped for a while (a laptop that slept) finds out here, and not after it laid its old rows over the file
        renameSync(lock.tmp, file);
        const dir = openSync(dirname(resolve(file)), "r");
        try {
            fsyncSync(dir);
        }
        finally {
            closeSync(dir);
        }
        if (fd !== undefined)
            closeSync(fd);
        fd = openSync(file, "a", 0o600);
        bytes = Buffer.byteLength(all);
        nextSweep = Date.now() + 3_600_000;
    };
    const append = (row, fresh) => {
        if (fd === undefined)
            throw new Error(`${file} is closed`);
        lock.mine();
        const line = Buffer.from(JSON.stringify(row) + "\n");
        if (Date.now() > nextSweep || (fresh && bytes + line.length > maxBytes))
            sweep();
        if (fresh && bytes + line.length > maxBytes)
            throw new Error(`${file} is full (${maxBytes} bytes)`);
        try {
            for (let at = 0; at < line.length;)
                at += writeSync(fd, line, at);
            fsyncSync(fd);
            bytes += line.length;
            lock.mine(); // taken over while this line was written: it may stand in a file that nobody reads any more, so it is not promised
        }
        catch (e) {
            try {
                ftruncateSync(fd, bytes);
            }
            catch { /* the next start says that the line is damaged */ }
            throw e;
        }
    };
    try {
        let text = "";
        try {
            text = readFileSync(file, "utf8");
        }
        catch (e) {
            if (e.code !== "ENOENT")
                throw e;
        }
        const lines = text.split("\n");
        lines.forEach((line, i) => {
            if (!line)
                return;
            let row;
            try {
                row = JSON.parse(line);
            }
            catch (e) {
                if (i === lines.length - 1)
                    return; // no line end behind it: the write that a crash cut off
                throw new Error(`${file} line ${i + 1} is damaged`, { cause: e });
            }
            if (row.gone)
                rows.delete(row.key);
            else
                rows.set(row.key, row);
        });
        sweep();
    }
    catch (e) {
        lock.leave();
        throw e;
    }
    const close = () => { if (fd !== undefined)
        closeSync(fd); fd = undefined; lock.leave(); };
    HERE.set(resolve(file), close);
    return {
        rows: [...rows.values()],
        write(row, fresh = false) { append(row, fresh); rows.set(row.key, row); },
        forget(key) { if (rows.has(key)) {
            append({ key, gone: true }, false);
            rows.delete(key);
        } },
        close,
    };
}
