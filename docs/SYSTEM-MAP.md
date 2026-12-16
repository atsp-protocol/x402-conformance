# System map

One row per stage of the listing loop. Generated and checked by `tools/system_map.py --check`.

| # | stage | code paths | unit tests | end-to-end test | main tool or workflow |
|---|---|---|---|---|---|
| 1 | opt in | `.github/ISSUE_TEMPLATE/matrix-row.yml`, `tools/matrix_rows.py` | `tests/test_matrix_rows.py` | `.github/workflows/matrix-row.yml` | `matrix_rows.py` |
| 2 | their CI runs the suite | `.github/workflows/conformance.yml`, `tools/maintainer_run.py` | `tests/test_compat_surface.py` | `.github/workflows/conformance.yml` | `maintainer_run.py` |
| 3 | graded and signed | `tools/attestation.py`, `src/x402conf/tiers.py` | `tests/test_attestation.py` | `.github/workflows/acceptance-listing.yml` | `attestation.py` |
| 4 | PASS -> matrix row | `tools/matrix_rows.py`, `matrix/schema/row.schema.json` | `tests/test_matrix_rows.py` | `.github/workflows/matrix-row.yml` | `matrix_rows.py` |
| 5 | PASS -> ADOPTION.md | `tools/matrix_rows.py`, `docs/ADOPTION.md` | `tests/test_adoption_block.py` | `tests/test_adoption_block.py` | `matrix_rows.py` |
| 6 | FAIL -> the maintainer | `tools/maintainer_run.py` | `tests/test_maintainer_run.py` | `.github/workflows/maintainer-run.yml` | `maintainer_run.py` |
| 7 | fix -> rerun -> listed | `tools/run_queue.py` | `tests/test_run_queue.py` | `.github/workflows/run-queue.yml` | `run_queue.py` |
| 8 | stay listed | `tools/matrix_freshness.py` | `tests/test_matrix_rows.py` | `.github/workflows/matrix-freshness.yml` | `matrix_freshness.py` |
| 9 | leave or drop out | `tools/auto_listing.py` | `tests/test_auto_listing.py` | `.github/workflows/e2e-listing.yml` | `auto_listing.py` |
| 10 | the owner's manual add | `tools/owner_add.py` | `tests/test_owner_add.py` | `tests/test_owner_add.py` | `owner_add.py` |
| 11 | find it | `tools/matrix_rows.py`, `docs/site/matrix/index.html` | `tests/test_matrix_rows.py` | `tests/test_matrix_rows.py` | `matrix_rows` |
| 12 | private run, no consent | `tools/maintainer_run.py`, `tools/url_run.py` | `tests/test_maintainer_run.py` | `.github/workflows/conformance.yml` | `maintainer_run.py` |
