# Pipeline-local completion gates with workflow extension

Pipeline YAML currently forbids completion-check gates, leaving workflows as their only authoring surface. We will allow a restricted `gates` list in each pipeline stage body and append the effective workflow's gates after it, so baseline checks live beside the stage while workflows add context-specific checks. Pipeline gates deliberately exclude delivery and retry configuration to avoid a second global settings layer and name-based merging of ordered lists.

## Considered Options

- **Name-keyed field merging was rejected.** Gate names remain labels rather than identities: equally named pipeline and workflow steps are independent checks. A proposed workflow override of pipeline `timeout` was removed together with pipeline-authored `timeout`, avoiding special identity and deduplication rules for arrays.
- **Pipeline-level retry settings were rejected.** `patience`, `max_iterations`, and `fresh_correction` remain global workflow settings rather than acquiring a pipeline inheritance layer.
- **The full workflow gate schema in pipeline YAML was rejected.** Pipeline steps cannot declare `agent`, `env`, or `timeout`; those execution concerns remain unavailable at this authoring site.

## Consequences

- Both pipeline YAML formats accept stage-local completion-check `gates`. There is no top-level pipeline `gates` block, raw pipeline `verify` remains forbidden, and the unrelated boolean `assistants.<assistant>.gate` is unchanged.
- A pipeline step requires a non-empty `name` and exactly one of `script` or `prompt`. Scripts are non-empty strings or non-empty lists of non-empty strings; prompts are non-empty strings. `agent`, `env`, `timeout`, and unknown fields are validation errors.
- Pipeline steps retain their authored order, followed by effective-workflow steps in their authored order. There is no cross-source merge, override, or deduplication by name. Empty lists add nothing and cannot clear the other source's checks.
- A pipeline prompt gate resolves its agent through the ordinary stage fallback: stage agent, effective workflow global agent, `pipeline.agent`, then AFM's default. Standalone workflow AI gates still require an explicit agent.
- Workflow retry settings apply to every effectively gated stage, including stages with only pipeline gates. Without those settings, pipeline-only gates retain AFM defaults and the existing list-form output.
- Pipeline script gates receive the existing one-hour shell timeout default; pipeline prompt gates retain AI behavior without an authored timeout. Workflow timeout rules are unchanged.
- Gates on script-only or planning-only stages are strict errors. Skipping a stage removes its gates, and every loop-expanded copy receives the combined list.
- `workflow.extend.before/after` does not transfer pipeline gates to an extend-stage. Its checks are authored under its own workflow stage name.
- The authored/tool workflow overlay is unchanged; its resulting effective workflow extends the pipeline. Pipelines without the new gates retain byte-identical compiled output and all existing workflow-gate behavior.
