# Test Report

## Changes Requiring Coverage

| Change | Type |
|---|---|
| New `FlowPreCompletion` dataclass (facade export, single required field) | manifest/contract |
| Budget emission — presence, formula (count × 10), canonical slot | behavior |
| Count basis — only `trigger == pre_completion` entries count | behavior/edge |
| Byte-identity without gate assistants | regression |
| Pipeline-declared gate assistant without a workflow | behavior |
| Loop-expanded copy uniformity | behavior |
| Coexistence with `verify` settings | edge |
| Authored stage-body `pre_completion` key rejection | edge/error |
| Serialization form + slot + round-trip | behavior |
| Canonical key order extension | regression |

## Tests Added

| Test Name | File | What It Validates |
|---|---|---|
| `TestFlowPreCompletionContract` (5 tests) | tests/pipeline/compiler/test_flow_pre_completion_contract.py | Facade import + `__all__`, kw_only, signature (single required `max_failures: int`), field order, positional rejection |
| `test_gated_finish_emits_budget_of_count_times_ten` | tests/pipeline/compiler/test_compile_flow_pre_completion.py | 1 gate assistant → `FlowPreCompletion(max_failures=10)`; slot between agents and assistants |
| `test_two_gate_assistants_double_the_budget` | same | 2 gate assistants → `max_failures: 20` in the emitted text |
| `test_mixed_attachments_count_only_pre_completion_entries` | same | required start / advisory checkpoints / ungated finish never count |
| `test_gate_assistant_free_stage_compiles_without_the_key` | same | no gate assistant → no `pre_completion` anywhere (byte-identity) |
| `test_pipeline_declared_gate_assistant_emits_budget_without_workflow` | same | the pipeline surface emits the budget with no workflow |
| `test_budget_uniform_across_loop_copies` | same | loop: 3 → three identical blocks |
| `test_budget_slots_after_memory_keys` | same | canonical order reflect < pre_completion < assistants |
| `test_budget_coexists_with_verify_settings` | same | `pre_completion.max_failures: 10` beside `verify` container `max_failures: 3` |
| `test_authored_stage_body_key_is_structural_error` | same | authored key → StructuralError with the exact message |
| `TestSerializePreCompletion` (2 tests) | tests/pipeline/compiler/test_serialize_flow_collaboration.py | Ordered `max_failures` map before the assistants list; `yaml.safe_load` round-trip |

## Test Results

| Test | Status |
|---|---|
| Compiler suite (802) | PASSED |
| Full suite `pytest tests/` | PASSED — 8568 passed, 8 skipped |
| `ruff check goga/ tests/` | PASSED |
| `goga lint` | PASSED — 94 cells, 0 errors |
| Engine: `afm validate` on compiled `worker`/`refinement` flows | PASSED — `OK: "worker" — 1 stage(s), valid` / `OK: "Refinement" — 4 stage(s), valid` |
| Engine strict-parse probes | Confirmed: `max_failures: 20` accepted; `-1` → "must not be negative"; `"x"` → "expected an integer" |

## Coverage Gaps

| Changed Behavior | Covered? | Notes |
|---|---|---|
| Budget emission + formula + count basis | YES | compile-logic tests |
| Byte-identity / uniformity / coexistence / authoring rejection | YES | edge tests |
| Dataclass contract + serialization | YES | contract + serialize tests |
| Canonical order extension | YES | 4 updated order tests + new slot tests |

## Missing Coverage Analysis

None for the changed behavior. The engine-side round semantics (retry pacing, `fail` decision, waiver) are afm's contract by design — excluded from goga-side coverage per the cell's "no engine-interplay validation" constraint.
