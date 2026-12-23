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
from typing import Any, Final, TypeGuard

MAX_DEPTH: Final = 200   # nesting of a parsed answer; an honest one stays under twenty
LIMIT_S: Final = 2.0     # one match; an honest pattern takes microseconds
START_S: Final = 20.0    # the child's start; a slow start is not a slow match, so it has its own, longer limit
# Why a pattern got no answer, in the words a result carries.
TOO_SLOW: Final = f"the match did not end within {LIMIT_S:g} s"
NOT_COMPILED: Final = "Python's re does not compile the pattern"
NO_CHILD: Final = "no child process could be started here; this says nothing about the endpoint"
CHILD_FAILED: Final = "the match failed in the child process"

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


def _no_json(word: str) -> Any:
    raise ValueError(f"{word} is no JSON (RFC 8259, section 6)")


def is_version(v: Any, *allowed: int) -> TypeGuard[int]:
    """Whether an x402Version is one of `allowed`: a number, and no truth value, though True equals 1 here (XC-425)."""
    return isinstance(v, int | float) and not isinstance(v, bool) and v in allowed


def loads(raw: bytes | str) -> Any:
    """json.loads for bytes a server sent, without the words Infinity, -Infinity and NaN, which Python's parser takes and
    JSON doesn't have (XC-425): a buyer in another language can't read them. Text that is not JSON, bytes that are not
    UTF-8 and a number literal past the interpreter's digit limit are ValueError already; nesting too deep for the
    parser is turned into one. So is nesting the parser takes but nothing after it should have to walk: a value more
    than MAX_DEPTH levels deep. The parser stops near a thousand levels, and every function that then walks the value by
    recursion (a check, the validator, json.dumps on the way out) would have to fit under the same limit with its own
    frames on top."""
    try:
        v = json.loads(raw, parse_constant=_no_json)
    except RecursionError as e:
        raise ValueError("JSON nested too deeply to parse") from e
    stack: list[tuple[Any, int]] = [(v, 1)]
    while stack:  # a walk without recursion: this is the one place that must not depend on the depth it measures
        x, d = stack.pop()
        if isinstance(x, dict | list):
            if d > MAX_DEPTH:
                raise ValueError(f"JSON nested more than {MAX_DEPTH} levels deep")
            stack.extend((y, d + 1) for y in (x.values() if isinstance(x, dict) else x) if isinstance(y, dict | list))
    return v


class Matcher:
    """re.search for patterns a server supplied, in a child process with a time limit.

    search() answers True or False when the match ended in time, and None when it did not get an answer it can stand
    behind: the match ran past the limit (the child is killed), Python's re cannot compile the pattern (a schema's
    patterns are ECMA-262, a dialect of its own), or no child can be started here. None means "not graded", never
    "no match". One child serves every pattern until it is killed; the next pattern starts a new one. `kills` counts
    the children lost.
    """

    def __init__(self, limit_s: float = LIMIT_S, start_s: float = START_S) -> None:
        self.limit_s, self.start_s = limit_s, start_s
        self.kills = 0
        self.no_child = False   # True once a child could not be started: nothing is matched here, and callers say so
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
        return self.search_why(pattern, text)[0]

    def search_why(self, pattern: str, text: str) -> tuple[bool | None, str]:
        """search()'s answer and, when it is None, why: TOO_SLOW, NOT_COMPILED, NO_CHILD or CHILD_FAILED."""
        with self._lock:
            if self.no_child:
                return None, NO_CHILD
            if self._proc is None and not self._start():
                self.no_child = True  # no child can be had here: nothing more is tried
                return None, NO_CHILD
            proc = self._proc
            if proc is None or proc.stdin is None:
                return None, NO_CHILD
            try:
                proc.stdin.write(json.dumps([pattern, text]) + "\n")
                proc.stdin.flush()
                out = self._lines.get(timeout=self.limit_s)
            except queue.Empty:  # the match is still running
                self._lose()
                return None, TOO_SLOW if self.limit_s == LIMIT_S else f"the match did not end within {self.limit_s:g} s"
            except (OSError, ValueError):  # the pipe is gone, or the text cannot be sent
                self._lose()
                return None, CHILD_FAILED
            if out is None:  # the child died under this pattern
                self._lose()
                return None, CHILD_FAILED
            if out == "m":
                return True, ""
            if out == "n":
                return False, ""
            return None, NOT_COMPILED if out == "i" else CHILD_FAILED

    def close(self) -> None:
        with self._lock:
            if self._proc is not None:
                self._stop(self._proc)
                self._proc = None


DEFAULT: Final = Matcher()   # the process's own: one child for every schema of a run
atexit.register(DEFAULT.close)
