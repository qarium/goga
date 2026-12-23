# Pipeline-local completion gates with workflow extension

## Current State

- Pipeline YAML forbids completion-check gates at the stage level today: an authored
  `gates` key in a stage body raises a structural error at compile time, and a raw
  `verify` key is likewise forbidden. Completion gates are authored exclusively in the
  workflow-file — the per-stage `stages.<name>.gates` check steps plus the optional
  workflow-level `gates:` retry-settings block.
- `goga/pipeline/workflow` owns the authored vocabulary (`WorkflowGates`,
  `WorkflowGateStep`); `goga/pipeline/compiler` compiles the effective per-stage check
  steps into the engine `verify` field (`FlowVerify`, `FlowVerifyStep` — a script step
  becomes `run` with the materialized `1h` default, an agent step becomes `command`
  composed as the in-container wrapper path); `goga/pipeline` delivers per-step env
  through generated closure wrappers (`apply_gate_env_wrappers`) and resolves the
  effective global agent (workflow-global agent, else the `pipeline.agent` config tier).
- The stage agent resolution chain in effect: stage agent, extend-entry agent, effective
  global agent (workflow global, else `pipeline.agent`), then the engine default.

## Description

Implement stage-local completion-check gates in pipeline YAML per the ADR at
`.goga/history/2026/support-gates-for-pipeline/adr.md`: baseline checks are authored
beside their stage in the pipeline-file, and the effective workflow's checks append
after them — extension without merging. Pipeline gates deliberately exclude delivery
and retry configuration, keeping the workflow as the single authoring surface for those
concerns.

## Scope

**In scope:**

- Authoring surface: both pipeline body formats (phases-list and stages-map) accept a
  `gates` list in a stage body. Each step carries a non-empty `name` and exactly one of
  `script` (a non-empty string or a non-empty list of non-empty strings) or `prompt`
  (a non-empty string). `agent`, `env`, `timeout`, and unknown fields are validation
  errors naming the stage and the step. An empty list equals absence.
- Compilation order: the effective check list of a gated stage is the pipeline-file
  steps in authored order, followed by the effective-workflow steps in authored order.
  No cross-source merge, override, or deduplication by name — equally named steps are
  independent checks. An empty list from either source adds nothing and cannot clear
  the other source's checks.
- Retry settings: the workflow-level gates settings apply to every effectively gated
  stage, including stages gated only by pipeline steps; without authored settings the
  compiled gate keeps the existing list form (AFM defaults). No pipeline-level retry
  settings are introduced.
- Timeouts: a pipeline script gate receives the existing one-hour shell timeout
  default; a pipeline prompt gate retains AI behavior without an authored timeout;
  workflow timeout rules are unchanged.
- Agent resolution: a pipeline prompt gate resolves its agent through the ordinary
  stage fallback — stage agent, effective workflow global agent, `pipeline.agent`, then
  AFM's default. Standalone workflow AI gates still require an explicit agent.
- Strict errors: gates on a script-only stage and on a planning-only stage. Skipping a
  stage removes its gates; every loop-expanded copy receives the combined list;
  `workflow.extend.before/after` does not transfer pipeline gates to an extend-stage
  (an extend-stage's checks are authored under its own workflow stage name).
- Compatibility: no top-level pipeline `gates` block; raw pipeline `verify` remains
  forbidden; the unrelated boolean `assistants.<assistant>.gate` is unchanged; the
  workflow parser and the authored/tool workflow overlay are unchanged; pipelines
  without the new gates compile byte-identically, and all existing workflow-gate
  behavior is preserved.
- Tests (pytest, per project conventions) and cell-usages documentation updates
  (`goga/pipeline/compiler/.usages/parse-dsl.md`,
  `goga/pipeline/compiler/.usages/compile-flow.md`, and the goga gates stance
  section of `.goga/usages/cooks/afm.md`).

**Out of scope:**

- Pipeline-level retry settings — `patience`, `max_iterations`, and
  `fresh_correction` remain global workflow settings.
- `agent`, `env`, or `timeout` authoring on pipeline gate steps; name-keyed merging or
  overrides of gate lists.
- Transfer of pipeline gates onto extend-stages.
- Changes to the engine (afm), the gate env wrapper delivery mechanism, the workflow
  parser, or the workflow overlay.
- The assistants gate boolean and every assistants-related behavior.

## Acceptance Criteria

- A pipeline-file with stage-local `gates` (in either body format) compiles: the
  stage's `verify` carries the pipeline steps first, then the workflow steps, each
  translated per the existing engine vocabulary (script → `run`, prompt → the AI step
  form).
- Validation failures raise readable structural errors naming the location: a missing
  or empty `name`; both or neither of `script`/`prompt`; an empty or wrongly typed
  payload; any of `agent`/`env`/`timeout`; an unknown key.
- Gates on a script-only or planning-only stage produce strict errors; a skipped stage
  emits no gate; every loop-expanded copy carries the combined list; an extend-stage
  never inherits pipeline gates.
- Workflow retry settings ride the gate of a pipeline-only gated stage; without
  settings the output stays the list form.
- A pipeline prompt gate without an authored agent resolves through the documented
  fallback chain; a workflow AI gate without an explicit agent still fails as today.
- An authored empty `gates` list in a stage body equals absence: it emits no `verify`
  key and never clears or alters the checks of the other source.
- Pipelines and workflows authored without the new surface compile byte-identically to
  the current output (regression guard).
- The pytest suites under `tests/pipeline/` pass and `ruff check` is clean.

## Stack

- **Frameworks:** none — pure parsing/compilation logic inside the existing package
- **Libraries:** PyYAML (existing YAML parsing), stdlib `dataclasses` for typed models
- **Infrastructure:** none — the compiler stays a pure text-to-YAML transformer

## External Dependencies

| Component | Usage file | Status |
|-----------|------------|--------|
| Python 3.10+ / pytest / ruff / PyYAML | `.goga/usages/conventions.md` | existing |

No new external dependencies and no new usage files to create. One existing cooks
file is updated: the goga gates stance in `.goga/usages/cooks/afm.md` (the
"goga's stance" bullets of the Stage verification section — the workflow-file-only
authoring claim and the `gates`-in-stage-body prohibition) is rewritten to cover
the new pipeline authoring surface.

## Risks and Constraints

- The byte-identical compatibility guarantee for gate-free pipelines constrains guard
  placement: the empty-list normalization and the emission guard must not alter any
  existing output.
- The prompt-gate agent fallback spans a cell boundary — the `pipeline.agent` tier is
  resolved from project config in the run coordination, outside the compiler; the
  integration must preserve the documented tier order without duplicating resolution.
- Steps from two authoring sources flow through one emission path; the append-order
  rule must not disturb the existing workflow-only emission order and settings
  behavior.
- The strict-error rules (script-only, planning-only stages) are shared with the
  existing assistants prohibitions — error wording and the checking pass must stay
  consistent with them.
- Stage-body keys are consumed verbatim by downstream consumers today; extracting the
  new key must leave every other consumer of the parsed body unaffected.

## Scope Estimate

Single task — no decomposition. The parsing, compilation, and coordination aspects
form one cohesive feature whose value is only observable end-to-end; splitting them
would produce subtasks without independent value.

## Existing Architecture

- `goga/pipeline/compiler` (primary impact): parsing (`parse_dsl` over
  `PhasesBody`/`StagesBody` with `PhaseStep`/`StageStep`) and compilation
  (`compile_flow` building `FlowVerify`/`FlowVerifyStep`, serialized by
  `serialize_flow`). The cell already imports the workflow gates model
  (`WorkflowGateStep`, `WorkflowGates`) from `goga/pipeline/workflow`.
- `goga/pipeline` (adjacent, as needed): run coordination (`run_pipeline`,
  `apply_gate_env_wrappers`, effective-agent resolution). Pipeline gate steps carry no
  `env`, so the gate env wrapper mechanism is expected to remain untouched; the
  `pipeline.agent` and AFM-default fallback tiers for prompt gates resolve here today.
- `goga/pipeline/workflow` and `goga/pipeline/hooks`: no changes — the workflow parser
  keeps its current gates contract, and the workflow overlay merge in the hooks cell
  already carries the gates model unchanged.
- Cell link notes: the compiler consumes the parsed workflow document supplied by the
  run coordination (`resolve_workflow` → `compile_flow`); the stage assistants
  extraction from stage bodies is the established precedent for consuming a typed
  stage-body key without disturbing verbatim body consumers.

## Notes

- The ADR at `.goga/history/2026/support-gates-for-pipeline/adr.md` is the
  authoritative decision record; this task implements it as confirmed during
  formulation (interview answers q1–q3, 2026-12-22).
- No code examples and no contract/type design here — the CODEMANIFEST-level design
  happens in the later pipeline stages.
