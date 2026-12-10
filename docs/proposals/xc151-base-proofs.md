# XC-151: every rewritten verifier on its base and feature commits

Run on 10 Dec 2026 with `python3 docs/proposals/xc151-base-proofs.py` (Node v23.7.0). For each criterion, the old verifier
and the new one (through `tools/name_guard.mjs`) ran on the commit before the feature was merged (base) and on the
commit that has it (feature). The build is `npx tsc -p .` once per commit; the guard comes from this branch.

The old verifiers of XC-128 (AC01, AC03), XC-134-AC02, XC-136-AC01 and XC-137-AC01 PASS on a base where the tests they
name do not exist. Every new verifier FAILS on its base, with the guard's reason "no passing test matches ...", and
PASSES on its feature commit. XC-131-AC05, XC-134, XC-136 and XC-137 are not built yet, so only their base is shown.

| criterion | commit | role | old verifier | new verifier | expected | |
| --- | --- | --- | --- | --- | --- | --- |
| XC-128-AC01 | 175a1d75 | base | PASS | FAIL | FAIL | ok |
| XC-128-AC03 | 175a1d75 | base | PASS | FAIL | FAIL | ok |
| XC-128-AC01 | d48488a3 | feature | PASS | PASS | PASS | ok |
| XC-128-AC03 | d48488a3 | feature | PASS | PASS | PASS | ok |
| XC-130-AC01 | 4e2aabb1 | base | FAIL | FAIL | FAIL | ok |
| XC-130-AC01 | df14c158 | feature | PASS | PASS | PASS | ok |
| XC-129-AC01 | d48488a3 | base | FAIL | FAIL | FAIL | ok |
| XC-129-AC02 | d48488a3 | base | FAIL | FAIL | FAIL | ok |
| XC-129-AC01 | f3648a23 | feature | PASS | PASS | PASS | ok |
| XC-129-AC02 | f3648a23 | feature | PASS | PASS | PASS | ok |
| XC-131-AC02 | f3648a23 | base | FAIL | FAIL | FAIL | ok |
| XC-131-AC03 | f3648a23 | base | FAIL | FAIL | FAIL | ok |
| XC-131-AC04 | f3648a23 | base | FAIL | FAIL | FAIL | ok |
| XC-131-AC02 | 2c79a1fb | feature | PASS | PASS | PASS | ok |
| XC-131-AC03 | 2c79a1fb | feature | PASS | PASS | PASS | ok |
| XC-131-AC04 | 2c79a1fb | feature | PASS | PASS | PASS | ok |
| XC-131-AC05 | f3648a23 | base | - | FAIL | FAIL | ok |
| XC-134-AC02 | f3648a23 | base | PASS | FAIL | FAIL | ok |
| XC-136-AC01 | f3648a23 | base | PASS | FAIL | FAIL | ok |
| XC-137-AC01 | f3648a23 | base | PASS | FAIL | FAIL | ok |
