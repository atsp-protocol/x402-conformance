# Walks

A round has ten walks. In each, a program that has never seen this suite gets a project and one sentence, and has to find out what is
wrong with it, mend it, and show that it is mended. A round's `table.json` has a row for each walk and a column for each rule, and the
sha256 of the file that was sealed before the first walk. `python3 tools/walks.py --check rehearsal` and `--check proof` read them; the
rules stand at the head of [tools/walks.py](../../tools/walks.py).
