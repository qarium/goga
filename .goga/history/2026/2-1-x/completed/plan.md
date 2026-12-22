# Remove the afm Dashboard Skin Functionality — Change Plan and Execution Report

## Summary

The afm dashboard skin mechanism — the packaged skin directory, its
in-container materializer, the `skin_dir` config field, and every contract,
usage, doc, and test pin around them — was removed end-to-end. AFM 3.4.7
(the version the Dockerfile now pins) ships a builtin `goga` dashboard
theme; the run coordination now writes `theme: goga` as one of the five
static launcher fields and performs no skin materialization. The removal
was requested by the user, approved as a plan with an explicit
breaking-change override, and executed inside the `goga/pipeline` cell
only.

## Root Cause

Not a defect: planned obsolescence. The custom skin machinery existed to
skin the dashboard of afm versions without a goga theme; with the engine's
builtin `goga` theme available, `write_afm_config` switched to
`theme: goga` (the user's uncommitted edit) and the skin path became dead
weight. The user ordered it removed: "the skin functionality is no longer
relevant — remove and delete it".

## Task Classification

refactor / removal — breaking by design, sanctioned by an explicit user
override of the compatibility STOP (approval question q2).

## Affected Cells

| Cell | Files Modified |
|---|---|
| `goga/pipeline` | `afm_skin.py` (deleted), `__init__.py`, `run_pipeline.py`, `afm_config.py`, `CODEMANIFEST`, `.usages/run-pipeline.md` |
| package data | `goga/assets/afm/skin/` (deleted — index.css, goga.css, favicon.png, title.txt) |
| project usages | `.goga/usages/cooks/afm.md` |
| docs | `docs/features/pipelines/api.md`, `docs/features/pipelines/cli.md` |
| tests | `tests/pipeline/` (conftest, test_afm_config, test_afm_config_collaboration, test_pipeline_contract; test_afm_skin deleted), `tests/integration/` (conftest, test_run_context_isolation) |

## Implemented Changes

| Change | File | Description |
|---|---|---|
| Module removal | `goga/pipeline/afm_skin.py` | `materialize_afm_skin`, `_SKINS_TARGET_BASE`, `_SKIN_NAME`, `_resolve_packaged_skin_dir` deleted |
| Facade shrink | `goga/pipeline/__init__.py` | import and `__all__` entry removed — 21 → 20 names |
| Run path | `goga/pipeline/run_pipeline.py` | import, the "Step 17 (continued)" block, and the skin OSError/ValueError docstring tails removed |
| Config write | `goga/pipeline/afm_config.py` | `_SKIN_DIR` constant and the commented `skin_dir` line deleted; `theme: goga` stays as the fifth static; docstring updated |
| Assets | `goga/assets/afm/skin/` | packaged skin files deleted; no packaging references remain (`assets/**/*` glob covers the rest) |
| Manifest | `goga/pipeline/CODEMANIFEST` | `default_skin` usage, `materialize_afm_skin` type, skin sentences in Annotations/Requirements/Constraints/Description removed; `write_afm_config` fifth static is the dashboard theme; `theme goga` requirement added |
| Cell usage | `goga/pipeline/.usages/run-pipeline.md` | intro, static-field list, run-events wording updated; "afm skin materialization" section deleted |
| Project usage | `.goga/usages/cooks/afm.md` | `theme` row rewritten (always writes `theme: goga`), `skin_dir` row removed, directory tree without `skins/`, launch sequence updated |
| Docs | `docs/features/pipelines/{api,cli}.md` | skin materialization clauses removed |
| Tests | see below | skin pins migrated to theme pins; fixtures/helpers deleted; isolation test repurposed |

## Tests

| Test | File | What It Validates |
|---|---|---|
| `test_write_afm_config_static_fields_carry_five_entries` | `tests/pipeline/test_afm_config.py` | `theme == "goga"`, exact field set without `skin_dir` |
| `test_write_afm_config_with_agent_writes_resolved_wrapper_and_static_fields` | same | full-document equality including `theme` |
| `test_write_afm_config_without_agent_omits_client_block` / `..._rewrites_whole_file_idempotently` / `..._registers_the_observer_hook` | same | field sets and theme on every path |
| `test_write_afm_config_add_stage_disabled` | `tests/pipeline/test_afm_config_collaboration.py` | theme written, `skin_dir` absent |
| `test_facade_all_has_twenty_names`, `test_zone_and_cell_facades_export_the_new_names` | `tests/pipeline/test_pipeline_contract.py` | facade carries 20 names, no skin materializer |
| `test_config_write_stays_in_tmp_tree` | `tests/integration/test_run_context_isolation.py` | run-context fixture relocates the config write into the tmp tree (isolation property preserved after the skin variant lost its subject) |

Deleted: `tests/pipeline/test_afm_skin.py` (110 lines), the `skin_base` /
`packaged_skin` fixtures and `write_skin` / `patch_skin_source` helpers in
`tests/pipeline/conftest.py`, the skins-base relocation in both conftests.

## Validation Results

- `pytest tests/` — **8609 passed, 8 skipped**
- `ruff check goga/ tests/` — all checks passed
- `ruff format --check goga/ tests/` — 1085 files already formatted
- `goga lint` — 94 cells, 0 errors
- `goga schema` — resolves; facade import check: 20 names, `materialize_afm_skin` absent
- Repo sweep — zero skin mentions in current-state artifacts (`.goga/history/**` changelogs excluded by convention); remaining grep hits are "asking"-substring false positives and deliberate negative assertions (`"skin_dir" not in data`)

## Compatibility Status

BREAKING — by explicit request. `~/.afm/config.yaml` field set changes
(−`skin_dir`, +`theme`), the public symbol `materialize_afm_skin` is
removed (facade 21 → 20), the skins directory is no longer materialized,
and the packaged skin assets are gone. The user approved the plan with an
explicit override of the breaking-change STOP. No other cell imported the
removed symbols (verified via `goga schema` dependency scan and a
repo-wide symbol grep).

## Risks

| Risk | Severity | Mitigation |
|---|---|---|
| Residual skin references in live artifacts | low | repo-wide grep sweep is clean |
| Theme name mismatch with the engine | low | `theme: goga` is the user's own restored value on AFM 3.4.7 |
| User's uncommitted work disturbed | low | Dockerfile bump and the `theme` restoration kept verbatim; only the dead `# "skin_dir"` line was dropped |

## Updated Files

```
.goga/usages/cooks/afm.md
Dockerfile                          (user's pre-existing uncommitted bump — untouched)
docs/features/pipelines/api.md
docs/features/pipelines/cli.md
goga/assets/afm/skin/favicon.png    (deleted)
goga/assets/afm/skin/goga.css       (deleted)
goga/assets/afm/skin/index.css      (deleted)
goga/assets/afm/skin/title.txt      (deleted)
goga/pipeline/.usages/run-pipeline.md
goga/pipeline/CODEMANIFEST
goga/pipeline/__init__.py
goga/pipeline/afm_config.py
goga/pipeline/afm_skin.py           (deleted)
goga/pipeline/run_pipeline.py
tests/integration/conftest.py
tests/integration/test_run_context_isolation.py
tests/pipeline/conftest.py
tests/pipeline/test_afm_config.py
tests/pipeline/test_afm_config_collaboration.py
tests/pipeline/test_afm_skin.py     (deleted)
tests/pipeline/test_pipeline_contract.py
```
