# Compatibility Report

## Checklist Results

### API Compatibility

| Question | Answer | Evidence |
|----------|--------|----------|
| Function signature unchanged for existing callers? | YES | No public signature changes: `compile_flow`, `serialize_flow`, `parse_dsl` untouched; new module `flow_pre_completion.py` + private helpers only |
| Return type unchanged? | YES | `compile_flow` → `(PipelineDocument, FlowDocument)`; `serialize_flow` → `str` |
| Default parameter values preserved? | YES | No parameter defaults modified |

### Semantic Compatibility

| Question | Answer | Evidence |
|----------|--------|----------|
| Same arguments produce same behavior? | NO* | (a) `compile_flow` on a workflow/pipeline with gated-`finish` attachments now emits an additional stage key — the task deliverable itself; (b) an authored `pre_completion` key in a stage body now raises `StructuralError` (previously silent unknown-key passthrough) |
| Output format unchanged? | NO* | New `pre_completion: {max_failures: N}` key on gated stages only; all other stages byte-identical |
| File paths unchanged? | YES | Same single flow-file write |
| Error messages and codes unchanged? | NO* | One new structural error message for the authored stage-body `pre_completion` key |

### Algorithmic Compatibility

| Question | Answer | Evidence |
|----------|--------|----------|
| Manifest-defined algorithm steps preserved? | YES | Every existing 4.x/5.x step preserved verbatim; a new emission rule is added and the manifest updated in the same change (triple consistency) |
| Execution order unchanged? | YES | The new assembly call slots between `_assemble_memory_keys` and `_assemble_assistants`; no existing call reordered |
| Side effects unchanged? | YES | Same I/O surface: one flow-file write; no new network/subprocess/env reads |

### Consumer Compatibility

| Question | Answer | Evidence |
|----------|--------|----------|
| Existing tests pass without modification? | NO* | Golden assertions spanning the `memory_use`→`assistants` adjacency on gated stages change; they are tests OF the changed behavior, updated per the approved test strategy. Baseline 786 passed pre-change |
| Usage recipes remain valid? | YES | No authoring recipe changes; `.goga/usages/cooks/afm.md` gains a row (additive) |
| Downstream consumers unaffected? | YES | `run_pipeline`/`goga/afm` consume the flow text verbatim; the engine accepts the key (verified live: `afm validate` OK on `max_failures: 20`, rejects `-1`/`"x"`) |

## Verdict

**COMPATIBLE under user override** — four checklist items are honestly NO (*). Each is one of exactly two disclosed deltas:

1. The new emission on gated stages — **the requested task** ("set the limit to the number of gate assistants * 10"); output changes nowhere else.
2. The authored-stage-body-key rejection + consequent golden-test updates — a strictness increase **explicitly flagged (⚠️) in the approval question** (q2), which offered a dedicated "approve WITHOUT the prohibition" option; the user chose full approval.

Per the Breaking Change Policy the agent does not decide acceptability — the user did: `afm stage ask` q2, answer "Утверждаю план — приступить к реализации" (2026-12-01). The STOP is overridden on that record; the pipeline proceeds.

## Breaking Change Details

- `pre_completion` authored in a pipeline-file stage body or an embedded extend-stage body: silent passthrough → `StructuralError("pre_completion key is forbidden in stage body; it is compiled from the stage's gate assistants")`. The key was never documented authoring vocabulary and would collide with the computed value.
- Compiled flow text for stages with gated-`finish` attachments gains `pre_completion: {max_failures: <gate assistants> × 10}` (e.g. shipped `worker.yml`/`refinement.yml` stages → `max_failures: 10`). Shipped pipeline assets compile unchanged without their workflows' gate attachments.
