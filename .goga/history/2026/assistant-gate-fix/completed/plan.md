# Change Plan — Gate-assistant findings limit (`pre_completion` budget)

Task classification: **feature** (a new compiled emission).

## Task

Gate assistants (attachments with `gate: true` + `when: finish`, compiled to `mode: required`, `trigger: pre_completion`) were capped by the engine default `pre_completion.max_failures: 1` — one correction round per attempt, i.e. only one round's worth of findings. AFM exposes the per-stage `pre_completion: {max_failures: N}` flow-file setting. The task: make the goga compiler set the limit to (number of the stage's gate assistants × 10).

## Affected Cells

| Cell | Files to Modify | What Changes |
|---|---|---|
| goga/pipeline/compiler | `flow_pre_completion.py` (new), `compile_flow.py`, `serialize_flow.py`, `flow_stage.py`, `__init__.py`, `CODEMANIFEST` | New emitted block; typed model + canonical slot + authoring prohibition + facade export; manifest contract |
| project usages | `.goga/usages/cooks/afm.md` | Per-stage `pre_completion` engine contract + goga stance |
| goga/pipeline usages | `.usages/collaboration-delivery.md` | Delivered flow-file parts list |
| docs | `docs/features/pipelines/workflows.md`, `pipeline-file.md` | Compiled correction-budget fact |
| tests | `tests/pipeline/compiler/` | New contract + logic tests; updated golden assertions |

Full plan detail: `../plan.md` (approved by user, q2, 2026-12-01).

---

# Change Execution Report

## Summary

The compiler now emits a computed per-stage pre-completion correction budget: every stage carrying at least one gate assistant (a gated `finish` attachment) gains `pre_completion: {max_failures: <gate assistants> × 10}` in the compiled flow-file, slotted canonically between the memory keys and `assistants`. The value is always computed, never authored — an authored `pre_completion` key in a stage body is a structural error (the compiled-only-key family, user-approved). Gate-assistant-free workflows compile byte-identically.

## Root Cause

The compiler emitted gated-`finish` attachments as `trigger: pre_completion` but never emitted the stage-level `pre_completion` block, so the engine default (`max_failures: 1`) capped the review at one correction round. Verified live: the engine strictly parses the block (`afm validate` accepts `20`, rejects `-1`/`"x"`).

## Modified Cells

| Cell | Files Modified |
|---|---|
| goga/pipeline/compiler | `flow_pre_completion.py` (new), `compile_flow.py`, `serialize_flow.py`, `flow_stage.py`, `__init__.py`, `CODEMANIFEST` |
| goga/pipeline | `.usages/collaboration-delivery.md` |
| project usages | `.goga/usages/cooks/afm.md` |
| docs | `docs/features/pipelines/workflows.md`, `docs/features/pipelines/pipeline-file.md` |

## Implemented Changes

| Change | File | Description |
|---|---|---|
| Typed budget model | goga/pipeline/compiler/flow_pre_completion.py | `FlowPreCompletion(max_failures: int)` — kw_only, single required field |
| Multiplier constant | goga/pipeline/compiler/compile_flow.py | `_PRE_COMPLETION_FAILURES_PER_GATE = 10` (single composition site) |
| Canonical slot | goga/pipeline/compiler/compile_flow.py | `"pre_completion"` between `memory_use` and `assistants` in `_CANONICAL_KEY_ORDER` |
| Budget assembly | goga/pipeline/compiler/compile_flow.py | `_assemble_pre_completion` — counts `trigger == "pre_completion"` entries; count > 0 → `FlowPreCompletion(count × 10)` |
| Authoring prohibition | goga/pipeline/compiler/compile_flow.py | Stage-body `pre_completion` key → `StructuralError("pre_completion key is forbidden in stage body; it is compiled from the stage's gate assistants")` |
| Serialization | goga/pipeline/compiler/serialize_flow.py | `_pre_completion_repr` + `_build_stage_repr` branch — ordered `max_failures` map, plain int |
| Facade | goga/pipeline/compiler/__init__.py | `FlowPreCompletion` exported |
| Docstrings | compile_flow.py, serialize_flow.py, flow_stage.py | Canonical order + presence rules restated |

## Tests Added

| Test | File | What It Validates |
|---|---|---|
| `TestFlowPreCompletionContract` (5) | tests/pipeline/compiler/test_flow_pre_completion_contract.py | Dataclass contract, facade, kw_only, required field |
| `TestPreCompletionEmission` (8) | tests/pipeline/compiler/test_compile_flow_pre_completion.py | Presence, formula (1→10, 2→20), count basis, byte-identity, pipeline surface, loop uniformity, slot, verify coexistence |
| `TestPreCompletionAuthoringGuard` (1) | tests/pipeline/compiler/test_compile_flow_pre_completion.py | Authored stage-body key rejection (exact message) |
| `TestSerializePreCompletion` (2) | tests/pipeline/compiler/test_serialize_flow_collaboration.py | Emission form + slot + yaml round-trip |

## Specification Updates

| Cell | CODEMANIFEST Changes | Usage Changes |
|---|---|---|
| goga/pipeline/compiler | Canonical order (6 sites); new "Pre-completion correction budget" rule; new `FlowPreCompletion` entity; compile algorithm bullet + requirements; serialize contract; authoring-error family | (cell has no own .usages) |
| project / pipeline | — | `afm.md`: per-stage key row + stance; `collaboration-delivery.md`: flow-file parts |

## Validation Results

**VERIFIED** — `pytest tests/`: 8568 passed, 8 skipped; `ruff check goga/ tests/`: clean; `goga lint`: 94 cells, 0 errors; engine check: `afm validate` → `OK: "worker" — 1 stage(s), valid`, `OK: "Refinement" — 4 stage(s), valid` (both compiled flows carry `pre_completion: {max_failures: 10}`).

## Compatibility Status

Compatible under the recorded user override (q2): signatures/returns/paths unchanged; gate-assistant-free compiles byte-identical (pinned by goldens). Two disclosed deltas shipped as approved — the new emission on gated stages (the task) and the authored stage-body key rejection. Four canonical-order golden assertions updated (tests of the changed behavior).

## Risks

| Risk | Severity | Mitigation |
|---|---|---|
| Engine-version skew (older afm rejects the block) | low | The `pre_completion` trigger already requires afm ≥ 2.2.9; the block rides the same requirement |
| Count-basis misunderstanding | low | Pinned by tests + documented in manifest/usages/docs: only pre-completion participants count |
| Golden churn in downstream forks | low | Byte-diff is confined to gated stages |

## Updated Files

- goga/pipeline/compiler/flow_pre_completion.py (new)
- goga/pipeline/compiler/compile_flow.py
- goga/pipeline/compiler/serialize_flow.py
- goga/pipeline/compiler/flow_stage.py
- goga/pipeline/compiler/__init__.py
- goga/pipeline/compiler/CODEMANIFEST
- goga/pipeline/.usages/collaboration-delivery.md
- .goga/usages/cooks/afm.md
- docs/features/pipelines/workflows.md
- docs/features/pipelines/pipeline-file.md
- tests/pipeline/compiler/test_flow_pre_completion_contract.py (new)
- tests/pipeline/compiler/test_compile_flow_pre_completion.py (new)
- tests/pipeline/compiler/test_compile_flow_collaboration.py
- tests/pipeline/compiler/test_compile_flow.py
- tests/pipeline/compiler/test_compile_flow_gates.py
- tests/pipeline/compiler/test_compile_flow_memory.py
- tests/pipeline/compiler/test_serialize_flow_collaboration.py
