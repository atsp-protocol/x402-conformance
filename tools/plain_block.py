"""XC-430: a tool's lines as one block of plain text, for a comment our workflows write under an issue. The block shows them
exactly as they are and nothing in it is read as Markdown. Its fence is longer than any row of tildes inside.
matrix_rows.py --from-issue and attestation.py verify, as the workflows call them, print what they refuse this way."""
from __future__ import annotations

import contextlib
import io
import os
import re
import traceback
from collections.abc import Callable

LIMIT = 20_000   # GitHub takes 65,536 characters in a comment


def block(text: str) -> str:
    text = re.sub(r"\r\n?|[\u2028\u2029\x0b\x0c\x85]", "\n", text)
    text = "".join(c for c in text if c in "\n\t" or c >= " " and not "\x7f" <= c <= "\x9f").strip("\n")
    if len(text) > LIMIT:
        text = text[:LIMIT] + "\n(cut here: the text is longer than a comment should be)"
    fence = "~" * max(8, 1 + max((len(m) for m in re.findall(r"~+", text)), default=0))
    return f"{fence}text\n{text}\n{fence}"


def refusals_as_block(run: Callable[[], int], as_they_are: tuple[int, ...] = (0,)) -> int:
    """run() with what it prints held back: printed as it is when its exit code is one of `as_they_are`, else as a block.
    An exception ends as a refusal too, named by its kind and place alone."""
    held = io.StringIO()
    try:
        with contextlib.redirect_stdout(held):
            rc = run()
    except Exception as e:  # noqa: BLE001
        at = traceback.extract_tb(e.__traceback__)[-1]
        held.write(f"The check stopped with an error of its own ({type(e).__name__}, {os.path.basename(at.filename)} "
                   f"line {at.lineno}). A maintainer looks at it.\n")
        rc = 1
    said = held.getvalue()
    print(said if rc in as_they_are else block(said) + "\n", end="")
    return rc
