"""What a server under test sends is untrusted input: it is graded, and it must never raise in a check or hold one.

Two things in the standard library do not hold that line on their own, and this module wraps them:

- json.loads raises RecursionError, not ValueError, on nesting too deep for the parser. `loads` reports every way a
  server's bytes can fail to parse as ValueError.
- re has no time limit, and a server's own schema carries regular expressions (pattern, patternProperties) together
  with the very values they are matched against. A pattern such as ``(a+)+$`` takes days on forty characters, and no
  list of dangerous shapes is complete: ``((a+))+$``, forty ``a?`` followed by forty ``a``, and twelve ``.*`` in a row
  all run as long. So a server's pattern is never matched in the caller's process. A Matcher runs it in a child
  process and gives up after LIMIT_S seconds: the child is killed, and the answer is None, "not graded".
"""
from __future__ import annotations

import atexit
import json
import queue
import subprocess
import sys
import threading
from typing import Any, Final

LIMIT_S: Final = 2.0     # one match; an honest pattern takes microseconds
START_S: Final = 20.0    # the child's start; a slow start is not a slow match, so it has its own, longer limit
MAX_KILLS: Final = 2     # one schema's budget: after this many matches lost, its other patterns are not run

# The child: one line in ([pattern, text] as JSON), one letter out (m: match, n: no match, i: not a pattern Python's
# re compiles, e: any other failure). It ends when its input closes. Should its parent die in the middle of a match,
# nobody is left to kill it, so it also ends itself: faulthandler's watchdog needs no interpreter lock, which a match
# holds for as long as it runs.
_WORKER: Final = (
    "import faulthandler, json, re, sys\n"
    "own_limit = float(sys.argv[1])\n"
    "sys.stdout.write('ready\\n'); sys.stdout.flush()\n"
    "for line in sys.stdin:\n"
    "    faulthandler.dump_traceback_later(own_limit, exit=True)\n"
    "    try:\n"
    "        pattern, text = json.loads(line)\n"
    "        out = 'm' if re.search(pattern, text) is not None else 'n'\n"
    "    except re.error:\n"
    "        out = 'i'\n"
    "    except Exception:\n"
    "        out = 'e'\n"
    "    faulthandler.cancel_dump_traceback_later()\n"
    "    sys.stdout.write(out + '\\n'); sys.stdout.flush()\n"
)


def loads(raw: bytes | str) -> Any:
    """json.loads for bytes a server sent. Text that is not JSON, bytes that are not UTF-8 and a number literal past the
    interpreter's digit limit are ValueError already; nesting too deep for the parser is turned into one."""
    try:
        return json.loads(raw)
    except RecursionError as e:
        raise ValueError("JSON nested too deeply to parse") from e


class Matcher:
    """re.search for patterns a server supplied, in a child process with a time limit.

    search() answers True or False when the match ended in time, and None when it did not get an answer it can stand
    behind: the match ran past the limit (the child is killed), Python's re cannot compile the pattern (a schema's
    patterns are ECMA-262, a dialect of its own), or no child can be started here. None means "not graded", never
    "no match". One child serves every pattern until it is killed; the next pattern starts a new one. `kills` counts
    the children lost, so a caller can stop asking after a few (a schema does, after MAX_KILLS).
    """

    def __init__(self, limit_s: float = LIMIT_S, start_s: float = START_S) -> None:
        self.limit_s, self.start_s = limit_s, start_s
        self.kills = 0
        self._no_child = False
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._lines: queue.Queue[str | None] = queue.Queue()

    def _pump(self, proc: subprocess.Popen[str], lines: queue.Queue[str | None]) -> None:
        try:
            if proc.stdout is not None:
                for line in proc.stdout:
                    lines.put(line.rstrip("\n"))
        except (OSError, ValueError):
            pass
        lines.put(None)  # the child is gone

    def _start(self) -> bool:
        if not sys.executable:
            return False
        try:
            proc = subprocess.Popen([sys.executable, "-I", "-S", "-c", _WORKER, str(self.limit_s * 5 + 5)],
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                    text=True, encoding="utf-8")
        except (OSError, ValueError):
            return False
        lines: queue.Queue[str | None] = queue.Queue()
        threading.Thread(target=self._pump, args=(proc, lines), daemon=True).start()
        try:
            ready = lines.get(timeout=self.start_s)
        except queue.Empty:
            ready = None
        if ready != "ready":
            self._stop(proc)
            return False
        self._proc, self._lines = proc, lines
        return True

    @staticmethod
    def _stop(proc: subprocess.Popen[str]) -> None:
        try:
            proc.kill()
        except OSError:
            pass
        for stream in (proc.stdin, proc.stdout):
            try:
                if stream is not None:
                    stream.close()
            except (OSError, ValueError):
                pass
        try:
            proc.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            pass

    def _lose(self) -> None:
        if self._proc is not None:
            self._stop(self._proc)
        self._proc = None
        self.kills += 1

    def search(self, pattern: str, text: str) -> bool | None:
        with self._lock:
            if self._no_child:
                return None
            if self._proc is None and not self._start():
                self._no_child = True  # no child can be had here: nothing more is tried
                return None
            proc = self._proc
            if proc is None or proc.stdin is None:
                return None
            try:
                proc.stdin.write(json.dumps([pattern, text]) + "\n")
                proc.stdin.flush()
                out = self._lines.get(timeout=self.limit_s)
            except queue.Empty:  # the match is still running
                self._lose()
                return None
            except (OSError, ValueError):  # the pipe is gone, or the text cannot be sent
                self._lose()
                return None
            if out is None:  # the child died under this pattern
                self._lose()
                return None
            return True if out == "m" else False if out == "n" else None

    def close(self) -> None:
        with self._lock:
            if self._proc is not None:
                self._stop(self._proc)
                self._proc = None


DEFAULT: Final = Matcher()   # the process's own: one child for every schema of a run
atexit.register(DEFAULT.close)
