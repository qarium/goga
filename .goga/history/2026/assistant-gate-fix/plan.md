# Change Plan

## Task Classification

**feature** — a new compiled emission (a per-stage engine setting derived from existing authoring). No defect in goga's own logic; no refactor.

## Affected Cells

| Cell | Files to Modify | What Changes |
|---|---|---|
| goga/pipeline/compiler | `flow_pre_completion.py` (new), `compile_flow.py`, `serialize_flow.py`, `flow_stage.py`, `__init__.py`, `CODEMANIFEST` | New emitted block `pre_completion: {max_failures: N}` derived from the stage's gate assistants; typed model + canonical slot + authoring prohibition + facade export; manifest contract |
| project usages | `.goga/usages/cooks/afm.md` | Document the per-stage `pre_completion` engine contract + goga's stance |
| docs | `docs/features/pipelines/workflows.md`, `docs/features/pipelines/pipeline-file.md` | Document the compiled correction budget on the `gate` rows / gated-finish sections |
| tests | `tests/pipeline/compiler/` | New contract + logic tests; updated golden assertions |

## Root Cause Analysis

The compiler emits gated-`finish` attachments as `mode: required`, `trigger: pre_completion` but never emits the stage-level `pre_completion` block, so the engine default `max_failures: 1` applies — one correction round per attempt; gate assistants process only one round's worth of findings before the stage fails (Investigation Report, confidence HIGH; engine behavior verified live via `afm validate`).

## Trace Summary

`_attachment_trigger` (gate ∧ finish → `"pre_completion"`) → `FlowAssistant` list per produced id (`_collaboration_emission`) → `_canonical_fields(assistants_fields=…)` → `FlowStage.fields["assistants"]` → `serialize_flow`. The block is assembled at the same site from the same list — no new threading, no cross-cell change.

## Change Strategy

1. **`flow_pre_completion.py` (new)** — `FlowPreCompletion(max_failures: int)` dataclass (`kw_only=True`, single field), following the cell's one-module-per-emitted-block pattern (`FlowVerify`, `FlowRepeat`, …).
2. **`compile_flow.py`**
   - `_CANONICAL_KEY_ORDER`: insert `"pre_completion"` between `"memory_use"` and `"assistants"` (matches the engine's documented stage-key order); update the block comment.
   - New single-site constant `_PRE_COMPLETION_FAILURES_PER_GATE = 10`.
   - New `_assemble_pre_completion(source, assistants)`: count entries with `trigger == "pre_completion"` (exactly the gated-`finish` attachments); `count > 0` → `source["pre_completion"] = FlowPreCompletion(max_failures=count * 10)`. Called after `_assemble_memory_keys`, before `_assemble_assistants`. Uniform across loop-expanded copies (the list is shared per produced id); a skipped stage attaches nothing, so it emits nothing.
   - `_reject_authoring_output_keys`: reject an authored `pre_completion` key in a stage body — `"pre_completion key is forbidden in stage body; it is compiled from the stage's gate assistants"` (the compiled-only-key family; previously the key rode the unknown-key passthrough silently).
   - Docstring updates: `_canonical_fields` (Args/Raises), `_assemble_pre_completion`.
3. **`serialize_flow.py`** — `_build_stage_repr` gains an `elif` branch for `FlowPreCompletion` emitting `{"max_failures": …}` (plain int, SafeDumper defaults — same posture as the memory block); docstrings of `serialize_flow`/`_build_stage_repr` updated.
4. **`__init__.py`** — export `FlowPreCompletion` (facade `__all__`).
5. **`flow_stage.py`** — docstring: canonical order + presence rule for the new key.
6. **Tests** (see Test Strategy).
7. **CODEMANIFEST** (compiler) — every canonical-order statement gains `pre_completion` (global annotations, `FlowStage` entity + property, `compile_flow` algorithm step 5, constraints, `serialize_flow` contract); the collaboration-emission section gains the pre-completion budget rule; `_canonical_fields` Raises list gains the authored-key error; a new `FlowPreCompletion` entity entry.
8. **`.goga/usages/cooks/afm.md`** — new row in the per-stage additional-keys table (`pre_completion`, map, `max_failures` int — the pre-completion correction budget, default 1) + a goga-stance bullet: the limit is computed (gate assistants × 10), never authored.
9. **Docs** — `workflows.md` `gate` row and the gated-finish prose; `pipeline-file.md` `gate` row: state that a gated `finish` also compiles the correction budget `pre_completion.max_failures = <gate assistants> × 10`.

## Specification Impact

- Compiler CODEMANIFEST: canonical key order (6 restatements), collaboration-emission algorithm (new emission rule with formula, presence condition, uniformity, byte-identity), new `FlowPreCompletion` entity (location `flow_pre_completion.py`), `_canonical_fields` raises-section, serializer stage-fields contract.
- Workflow cell CODEMANIFEST: unchanged (no authoring-vocabulary change).
- No imports/usages directives change: the block uses no imported types; `afm` usage already referenced.

## Usage Impact

- `.goga/usages/cooks/afm.md`: DIRECTLY — new per-stage key row + stance section (compiled, not authored; formula).
- `.goga/usages/conventions.md`, `beautiful_yaml.md`: no content change (applied as-is).
- `goga/pipeline/workflow/.usages/assistants.md`: no change (authoring vocabulary only).

## Compatibility Verification

Backward compatible:
- Signatures, return types, file paths, error surface unchanged except the new authored-key rejection (below).
- Workflows/pipelines without gated-`finish` attachments compile **byte-identically** (no `pre_completion` key anywhere).
- Compiled output changes only on stages carrying gate assistants — the requested feature.

One strictness increase (flagged for approval): an authored `pre_completion` key in a stage body becomes a structural error. It was never documented authoring vocabulary; it previously rode the unknown-key passthrough and would now collide with the computed value.

## Test Strategy

- **New** `tests/pipeline/compiler/test_flow_pre_completion_contract.py` — dataclass contract (kw_only, single required field, field order).
- **Extend** `test_compile_flow_collaboration.py`:
  - gated `finish` → `pre_completion: {max_failures: 10}` present, canonical slot before `assistants`;
  - two gate assistants → `max_failures: 20`; advisory/ungated/checkpoints/message attachments never count;
  - no gate assistants → no key (byte-identity of the compiled text);
  - loop-expanded copies carry the same block;
  - authored `pre_completion` in a stage body → `StructuralError`;
  - gated `finish` under a workflow `gates` settings block — both keys coexist (`pre_completion.max_failures` independent of `verify.max_failures`).
- **Extend** `test_serialize_flow_collaboration.py` (or new serialize test): `FlowPreCompletion` emits `pre_completion:\n  max_failures: N` before the `assistants` list; `yaml.safe_load` round-trip.
- **Update** golden assertions broken by the insertion (enumerate by running the suite).
- **Verification runs**: `ruff check goga/`, `pytest tests/ -x`, compile the shipped `worker.yml`/`refinement.yml` workflows end-to-end and `afm validate` the emitted flow.

## Risk Assessment

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Golden-test churn across the compiler suite | high | low | Mechanical updates; suite is fast (1.5 s) |
| Canonical-order statements drift (manifest + docstrings) | medium | medium | Grep every order restatement; update all sites in one pass |
| Engine-version skew (older afm) | low | low | The `pre_completion` trigger already requires afm ≥ 2.2.9 (documented); the block rides the same requirement — no new skew |
| Count-basis dispute (which assistants count) | low | medium | Count = `trigger == "pre_completion"` (the round participants); documented in manifest + usages + docs |
| Overwrote silent passthrough (authored `pre_completion` key) | low | low | Rejection message names the compiled origin; flagged in plan |
