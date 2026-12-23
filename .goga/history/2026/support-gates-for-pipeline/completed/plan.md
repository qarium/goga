# Plan: `support-gates-for-pipeline` — pipeline-local completion gates with workflow extension

<!-- `<topic>` — `support-gates-for-pipeline` (`.goga/history/2026/support-gates-for-pipeline/`) -->

## Purpose

Deliver pipeline-local completion gates: a restricted, typed stage-local gate
model (`PipelineGateStep`) parsed from original pipeline stages by
`parse_dsl` (pass 4b); `compile_flow` concatenates pipeline checks (baseline,
first) with effective workflow checks (extension, second) into the engine
`verify` field; `FlowVerify` carries an in-memory source boundary
(`pipeline_step_count`, `workflow_stage_name`) consumed by
`apply_gate_env_wrappers`; `run_pipeline` resolves the effective global agent
once before compilation and passes it as the new scalar `global_agent`
argument used only by pipeline prompt checks. After implementation, a goga
author can gate any pipeline stage with shell checks and AI-review checks
(alone or combined with workflow gates); a gate-free pipeline compiles
byte-identically to its pre-feature output.

The contracts are already materialized in the two changed `CODEMANIFEST`
files (`goga/pipeline/compiler`, `goga/pipeline`; the workflow manifest is
byte-identical) — read-only for the implementation; this plan compiles them,
with the design's verified traces, into ralphex tasks.

Implementation order (dependency direction, fixed): **compiler cell**
(`PipelineGateStep` → `PhaseStep`/`StageStep` → `parse_dsl` → `FlowVerify` →
`compile_flow`) **→ pipeline cell** (`run_pipeline` →
`apply_gate_env_wrappers`) → integration → full sweep.

## Context

### Contract Surface

**Entity: `PipelineGateStep(name: str, script: str | None = None, prompt: str | None = None)`** (new)
- Type: class (Entity, properties only)
- Declared `location`: `goga/pipeline/compiler/pipeline_gate_step.py` (new file)
- Facade obligation: importable from `goga.pipeline.compiler`, listed in
  `__all__` (slot between `PipelineDocument` and `PipelineHeader`)
- Mutations: none
- Properties: `name -> str` (required, no default), `script -> str | None =
  None`, `prompt -> str | None = None` — fixed field order `name, script,
  prompt`
- Semantic requirements: pure data model of one pipeline-file stage
  completion check — the restricted `name` + (`script` xor `prompt`)
  vocabulary; exactly one of `script`/`prompt` is not None on every parsed
  instance; a list-form payload arrives already joined with newlines into
  one multi-line string
- Imported dependencies: none (separate from `WorkflowGateStep` — no shared
  base, no import of the workflow cell inside `pipeline_gate_step.py`)
- Annotation context: `@dataclass(kw_only=True)` per `convention`; no
  validation, no agent/env/timeout/retry/delivery fields, no command
  composition or timeout materialization here (`parse_dsl` owns the
  grammar); docstring documents the parse-time guarantees

**Entity: `PhaseStep(name, title, body, assistants, gates)` (changed)**
- Declared `location`: `goga/pipeline/compiler/phase_step.py` (existing)
- New trailing field `gates: list[PipelineGateStep] | None = None` — fixed
  field order gains `gates` after `assistants`; `None` when the source omits
  gates or authors an empty list; authored order preserved; extend-stages
  constructed by the compiler carry `gates=None`
- Facade obligation: unchanged (already exported)
- The `body` excludes `name`, `title`, `assistants`, and `gates` (the
  assistants/gates keys are extracted from the source body at parse time)

**Entity: `StageStep(name, title, depends_on, body, assistants, gates)` (changed)**
- Declared `location`: `goga/pipeline/compiler/stage_step.py` (existing)
- Same `gates` extension as `PhaseStep`; an extend-stage constructed by the
  compiler receives `gates=None` — its own checks remain available only
  through its same-named effective workflow stage entry
- Facade obligation: unchanged

**Routine: `parse_dsl(text: str)` (changed)**
- Declared `location`: `goga/pipeline/compiler/parse_dsl.py` (existing)
- New pass 4b `_extract_step_gates(stage_name, item)`: extract and validate
  the stage-body `gates` grammar in both body formats through the existing
  `StructuralError` channel; `"gates"` added to `_PHASE_STEP_KEYS` and
  `_STAGE_STEP_KEYS` (body exclusion); called from `_extract_phase_step`
  and `_extract_stage_step` immediately after `_extract_step_assistants`
  (4a-before-4b ordering preserved)
- The eight distinguished gate error conditions (all at
  `stage <name>.gates` / `stage <name>.gates[<i>]`): non-list gates;
  non-mapping step; unknown/forbidden key (listing valid keys
  `name, script, prompt` — `agent`, `env`, `timeout`, typos all land here);
  invalid name (missing/non-str/empty/whitespace-only); both-or-neither of
  script/prompt; invalid scalar script; invalid script list; invalid prompt
- Raw `verify` stays in the verbatim body (the compiler rejects it as
  output-only); general stage-body fields stay open-ended

**Entity: `FlowVerify(steps, max_failures, review_patience, fresh_correction, pipeline_step_count, workflow_stage_name)` (changed)**
- Declared `location`: `goga/pipeline/compiler/flow_verify.py` (existing)
- Two new trailing fields: `pipeline_step_count: int = 0`,
  `workflow_stage_name: str | None = None` — fixed field order
  `steps, max_failures, review_patience, fresh_correction,
  pipeline_step_count, workflow_stage_name`
- In-memory source boundary: pipeline-only gate → count == full step
  count, name `None`; workflow-only gate → count 0, name = base stage id;
  mixed-suffix law: the workflow check at authored index `i` occupies
  compiled index `pipeline_step_count + i`; direct-constructor defaults
  (0, None) retain the legacy lookup path; NEVER serialized
  (`serialize_flow._verify_repr` picks engine fields explicitly — untouched)

**Entity: `FlowVerifyStep(name, run, command, timeout, prompt)` (description-only change)**
- Declared `location`: `goga/pipeline/compiler/flow_verify_step.py` (existing)
- The dataclass shape is unchanged. The `command` annotation admits the bare
  `claude` alias; the `timeout` description covers the pipeline script
  default (`"1h"`) and the timeout-free pipeline prompt form (`None`). No
  code change in this model — covered by Task 5's converter behavior

**Routine: `compile_flow(..., global_agent: str | None = None)` (changed)**
- Declared `location`: `goga/pipeline/compiler/compile_flow.py` (existing)
- Signature appends `global_agent: str | None = None` (last parameter,
  default `None`; public parameter list becomes `pipeline_path, flow_path,
  workflow, root_dir, project_name, global_agent`)
- `global_agent` is consumed ONLY by the pipeline prompt converter
  (`_verify_step_from_pipeline`); the compiler performs no configuration
  reads and does not resolve this tier again
- Gates emission (4.11) restructured: `_reconstruct_body` returns
  `effective` + `expanded_ids` (no longer returns `verify_by_id`); ONE
  `_gates_emission(workflow, effective, reconstructed, expanded_ids,
  global_agent)` call runs AFTER the branch (workflow-less:
  `effective = {}`, settings `None`; identity id map)
- Combined-list assembly per surviving base stage: pipeline prefix +
  workflow suffix (authored order, no name-keyed merge, duplicates
  independent); `_reject_gate_body` compatibility check over the combined
  list with SOURCE-NEUTRAL messages (`in {base_name}`); pipeline prefix
  conversion `_verify_step_from_pipeline(base, i, step, stage_agent,
  global_agent)`; workflow suffix conversion through the existing
  `_verify_step_from_authored` guards (no fallback); settings
  (`WorkflowGates`) on every nonempty combined list; boundary recording on
  `FlowVerify`; the same gate object mapped to every produced id (deep
  copies at canonical assembly)
- `_make_expanded_copy` passes `gates=copy.deepcopy(step.gates)` in both
  formats; extend-step construction sites stay `gates=None` (constructor
  default); `_effective_overrides` merged branch passes `gates=stg.gates`
  explicitly (already present)

**Routine: `run_pipeline(...)` (changed — signature unchanged)**
- Declared `location`: `goga/pipeline/run_pipeline.py` (existing)
- Steps 13–15 replaced one-for-one: 13 — resolve the effective global agent
  (overlay workflow agent, else `config.pipeline.agent`) BEFORE the
  compile; 14 — `compile_flow(..., global_agent=effective_agent)` (with
  `resolve_project_name()`); 15 — `apply_stage_env_wrappers(...,
  effective_agent, ...)` then `apply_gate_env_wrappers(...)`. Steps 16–24
  keep their numbers with the step-13 reference

**Routine: `apply_gate_env_wrappers(stages, workflow, flow_path)` (changed)**
- Declared `location`: `goga/pipeline/gate_env_wrappers.py` (existing)
- Boundary-based claim selection: a named boundary → the exact entry in
  `workflow.stages` (including prefix zero); a positive prefix without a
  name → no claim; a zero prefix without a name → legacy exact-id then
  `<name>-<digits>` suffix lookup (direct callers); no claims → return
  without reading or writing `flow_path`
- Claims carry the per-stage prefix; env-name validation (POSIX shape)
  BEFORE any write; every compiled address (`pipeline_step_count +
  authored workflow index`) preflighted in memory and the text patch
  prepared BEFORE any closure or flow write; one owner-only (0o700) sh
  closure per planned step; rebuild preserves settings AND boundary
  (`pipeline_step_count`, `workflow_stage_name`) — the input objects are
  never mutated

**Supporting entities (context-only, no code change):** `PipelineDocument`
(`body`/`format` descriptions note typed original stage gates — the original
body already carries them after Task 2/3), `FlowStage` (its
`fields["verify"]` description now keyed on the nonempty effective check
list — no shape change), `WorkflowGateStep`/`WorkflowGates` (imported types —
the workflow cell is untouched).

### Re-exports

No new re-export blocks (`->Name: {}`) are added by this change. The compiler
imports `WorkflowGateStep`/`WorkflowGates`/`WorkflowDocument` etc. from
`goga/pipeline/workflow` for use in signatures — not embedding. The one new
facade obligation is `PipelineGateStep` in `goga.pipeline.compiler.__all__`
(Task 1 wires it).

### Usages Context

- `convention` — `.goga/usages/conventions.md`: mandatory Python rules for
  all code and tests (relative intra-package imports, dataclasses
  `kw_only=True`, Google docstrings, logging discipline, test layout
  mirroring the source tree, boundary parametrized tests, ruff, virtualenv
  execution). Used by every task; the binding subset is extracted into
  **Mandatory Rules** below.
- `beautiful_yaml` — `.goga/usages/cooks/beautiful_yaml.md`: the serializer
  parameter set and the custom `SafeDumper`-derived flow style used by
  `serialize_flow` — unchanged by this design (the boundary is invisible to
  it); guarantees the byte-identical gate-free output and the fixed verify
  key order.
- `afm` — `.goga/usages/cooks/afm.md`: the verified AFM engine contract —
  the emitted `verify` schema (steps/name/run/command/timeout/prompt +
  max_failures/review_patience/fresh_correction container), retry/fail-fast/
  verdict/waiver/credential semantics, the bare-`claude` verifier credential
  exception, older-engine load rejection. The engine is the authority for
  everything emitted; goga performs no engine-interplay validation and no
  gate execution. The withheld credential pair is re-injected only in a
  `claude` AI step's closure beneath authored env.

### Imported Usages

- `gates` from `goga/pipeline/workflow` — Path:
  `goga/pipeline/workflow/.usages/gates.md` (current — rewritten by
  apply-architecture). The workflow authoring vocabulary consumed by the
  compiler (grammar, explicit-agent rule, timeout rules, env behavior,
  retry settings); the compiler's workflow-step conversion and the
  anti-pattern restatement trace to it. Used by Task 5.
- `parse-workflow` from `goga/pipeline/workflow` — Path:
  `goga/pipeline/workflow/.usages/parse-workflow.md`. Parse-time guarantees
  the compiler relies on defensively (script/agent exclusivity, prompt
  binding, `gates` rejection in extend entries). Used by Tasks 3/5.
- `memory`, `assistants` from `goga/pipeline/workflow` — unchanged
  consumers (memory emission, collaboration assembly); no gates interaction
  beyond ordering (4.10 before 4.11). Context for Task 5's emission order.
- `compile-flow`, `parse-dsl`, `serialize-flow` from
  `goga/pipeline/compiler` — Paths:
  `goga/pipeline/compiler/.usages/compile-flow.md` (current — "Gates
  compilation (`verify`)" rewritten: effective order, pipeline steps with
  the agent resolution chain and the `global_agent` example, workflow
  steps and retry settings, stage lifecycle and errors),
  `goga/pipeline/compiler/.usages/parse-dsl.md` (current — "Stage-body
  completion gates" section: both formats, field table, error semantics),
  `serialize-flow.md`. Consumer guides for the pipeline cell — the tasks
  implement exactly what they document.
- `run-flow` from `goga/afm`, `project-configuration` from `goga/config`,
  `resolve-wrapper-path` from `goga/agents` — unchanged feeds used by the
  run path this design touches only at the global-agent ordering (Task 6/7
  context).

### Local Usages

No `.usages/` creation or update tasks — the design-review verified every
touched usage file current with the contracts (the apply-architecture stage
rewrote them; they sit in the working tree):

- `goga/pipeline/compiler/.usages/parse-dsl.md` — current ("Stage-body
  completion gates" section, field table, error semantics, Errors-table
  rows, `step.gates` in the example). No additions; stays parser-focused.
- `goga/pipeline/compiler/.usages/compile-flow.md` — current (effective
  order, pipeline steps with the agent chain and the `global_agent`
  example, workflow steps and the retry-settings table, lifecycle and
  errors). No additions.
- `goga/pipeline/.usages/run-pipeline.md` — current (four global-agent
  consumers, pipeline-prompt fallback vs standalone workflow strictness,
  ambient globals, pipeline-gate env prohibition).
- `goga/pipeline/.usages/gate-env.md` — current (recorded workflow
  ownership, workflow suffix addressing, the direct-construction
  fallback).
- `goga/pipeline/workflow/.usages/gates.md` — current (anti-pattern
  section restated without the obsolete claim that pipeline stage
  bodies forbid gates).
- `.goga/usages/cooks/afm.md` — current (`### goga's stance` seven bullets).

### External Dependencies

- afm engine verify contract (external, read-only):
  <https://akopichin.github.io/afm/verify/> — the engine's verify forms and
  execution rules (the verified fact base lives in `.goga/usages/cooks/afm.md`).
- PyYAML (existing dependency) — pipeline parsing and flow serialization.
- pytest / pytest-cov / ruff — test/lint tooling from
  `[project.optional-dependencies] test`. **No new dependencies.**

### Entity Interaction and Data Flow (verbatim from the design)

```text
 pipeline-file (goga DSL)                workflow-file
  stages with `gates:`                    stages with `gates:`
        |                                       |
        v                                       v
   +---------------------+            +--------------------------+
   | parse_dsl           |            | parse_workflow           |
   | pass 4b: extract + |            | (UNCHANGED cell)         |
   | validate gates      |            | WorkflowStage.gates:     |
   +---------------------+            | list[WorkflowGateStep]   -->
        |                            +--------------------------+
        | PipelineGateStep                |
        | inside PhaseStep/StageStep      | WorkflowDocument (effective overlay)
        v                                 v
   +--------------------------------------------------------------+
   | compile_flow(pipeline_path, flow_path, workflow,             |
   |              root_dir, project_name, global_agent)           |
   |                                                              |
   | 4.11 (with or without workflow):                             |
   |   combined = step.gates (pipeline, authored order)           |
   |            + effective[base].gates (workflow, authored order)|
   |   pipeline step: script -> run + timeout "1h"                |
   |                   prompt -> command (agent chain:            |
   |                     stage agent -> global_agent -> claude) |
   |                     + prompt, timeout None                   |
   |   workflow step:  existing conversion (explicit agent only)  |
   |   settings: WorkflowGates on every nonempty combined list    |
   |   FlowVerify(steps, settings,                                |
   |             pipeline_step_count, workflow_stage_name)        |
   +--------------------------------------------------------------+
        |                          |                    |
        v                          v                    v
 PipelineDocument            FlowDocument        flow-file (YAML)
 (original body incl.        (stages carry       verify: list/container
  typed gates; no verify)     verify gates)       form; boundary NEVER emitted
                                    |                    |
                                    +--------+-----------+
                                             |
   run_pipeline:                              |
     13. effective global agent =            |
         overlay.workflow.agent               |
         else config.pipeline.agent           |
     14. compile_flow(..., global_agent) -----+
     15. apply_stage_env_wrappers(..., effective_agent, flow_path)
         apply_gate_env_wrappers(stages, overlay.workflow, flow_path)
                                             |
                                             v
                        gate env wrappers (workflow suffix only):
                        claim by boundary -> closures (0o700) ->
                        patch compiled index prefix + wf index ->
                        rebuilt FlowVerify preserves settings + boundary
```

Key data flows (verbatim from the design):

1. **DF1 — Authoring pipeline gates (parse).** `pipeline-file text` →
   `parse_dsl` → stream load → per-step extraction →
   `_extract_step_assistants` (4a) → `_extract_step_gates` (4b, new) →
   `PipelineGateStep` values → `PhaseStep.gates` / `StageStep.gates`; the
   `gates` key is excluded from the verbatim `body`.
2. **DF2 — Combined compilation.** `compile_flow(..., global_agent)` →
   `parse_dsl` → empty-body guard → 4.0 repeat check → workflow branch (or
   workflow-less identity branch) → **4.11 `_gates_emission` (new shape,
   runs in both branches)** → per-final-id `FlowVerify` map →
   `_canonical_fields(verify_fields=...)` → `FlowDocument` →
   `serialize_flow` → flow-file bytes. The `PipelineDocument` mirrors the
   original parsed body (typed gates included, no compiled verify).
3. **DF3 — Global agent.** `run_pipeline` → config overlay → workflow
   resolution + hook overlay → **step 13: resolve `effective_agent`**
   (overlay workflow `agent`, else `config.pipeline.agent`) → **step 14:
   `compile_flow(..., global_agent=effective_agent)`** → step 15
   `apply_stage_env_wrappers(..., effective_agent, ...)` → step 17
   `write_afm_config(effective_agent, ...)` (client command + assistant
   fallback). One resolution, four consumers.
4. **DF4 — Gate env delivery on the combined list.** `flow_doc.stages` +
   `overlay.workflow` + `flow_path` → `apply_gate_env_wrappers` → claim
   selection by boundary → env-name and compiled-index validation →
   prepare the targeted text patch in memory at compiled index
   `pipeline_step_count + authored workflow index` → write sh closures
   under `/tmp/goga-gate-env` (0o700, credential re-injection for `claude`
   AI steps) → write the prepared flow text → rebuilt in-memory
   `FlowVerify` (settings, boundary preserved).

## Facts

- The two changed `CODEMANIFEST` files are materialized in the working
  tree (compiler + pipeline); `goga/pipeline/workflow/CODEMANIFEST` is
  byte-identical (`git diff HEAD -- goga/pipeline/workflow/CODEMANIFEST`
  is empty). `goga lint` passes: 94 cells, 0 errors. The dependency map is
  unchanged and cycle-free (`goga/pipeline/workflow` →
  `goga/pipeline/compiler` → `goga/pipeline`; `global_agent` is a scalar
  argument, not a reverse dependency).
- Environment baseline (verified this session, inside the project
  virtualenv `.venv` — created per the convention with
  `python3 -m venv .venv && .venv/bin/pip install -e '.[test]'`;
  pytest 9.2.0, ruff 0.17.8):
  `.venv/bin/python -m pytest tests/pipeline/ -q` → **2162 passed**;
  `.venv/bin/python -m ruff check goga/ tests/` → all checks passed;
  `.venv/bin/python -m ruff format --check goga/ tests/` → 1085 files
  already formatted (the whole repo is format-clean — no pre-existing
  offenders to avoid).
- `PipelineGateStep` sorts between `PipelineDocument` and
  `PipelineHeader` in ASCII — its `__all__` slot in
  `goga/pipeline/compiler/__init__.py` (import + `__all__` entry, the
  same alphabetical order the facade already uses).
- `parse_dsl.py` current state: `_PHASE_STEP_KEYS = {"name", "title",
  "depends_on", "id", "assistants"}` at `parse_dsl.py:47`,
  `_STAGE_STEP_KEYS = {"title", "depends_on", "name", "id",
  "assistants"}` at `parse_dsl.py:55`; `_extract_step_assistants` at
  `parse_dsl.py:356`; `_extract_phase_step` at `parse_dsl.py:389` /
  `_extract_stage_step` at `parse_dsl.py:439` (both call 4a then
  `_deep_copy_without(item, <KEYS>)`); `_deep_copy_without` at
  `parse_dsl.py:473`. Pass 4b is entirely absent — the raw `gates` key
  currently stays in the verbatim body and the compiler rejects it.
- `compile_flow.py` current state: `compile_flow` at
  `compile_flow.py:2516` — signature `(pipeline_path, flow_path,
  workflow=None, root_dir=None, project_name=None)`, no `global_agent`;
  `_gates_emission` at `compile_flow.py:1783` — signature `(workflow:
  WorkflowDocument, effective, expanded, expanded_ids)`, workflow-only
  consumption (`gates = stage.gates if stage is not None else None`),
  no pipeline prefix, no boundary recording; `_verify_from_steps` (just
  above `_gates_emission`) builds `FlowVerify` without the boundary;
  `_reject_gate_body` at `compile_flow.py:1665` raises with the
  `workflow.stages.{stage_name}` prefix; `_verify_step_from_authored` at
  `compile_flow.py:1689` (guards + translation, reused as the workflow
  suffix converter); `_reconstruct_body` at `compile_flow.py:2447`
  currently RETURNS the gates map (the `_gates_emission` call sits at
  `compile_flow.py:2512` inside it) and does not expose `effective` /
  `expanded_ids`; `_make_expanded_copy` at `compile_flow.py:1969` drops
  `gates` (both `PhaseStep` and `StageStep` constructions omit it);
  `_WRAPPER_PATH_TEMPLATE` at `compile_flow.py:156` and
  `_BARE_VERIFY_AGENT = "claude"` at `compile_flow.py:166` — the existing
  composition precedent for the pipeline prompt converter; the
  workflow-less branch sets `verify_by_id = {}` (never gates emission).
- `_CANONICAL_KEY_ORDER` already ends `..., "assistants", "verify"`; the
  canonical `verify` slot and `_assemble_verify` exist — no slot changes
  needed in this feature.
- `run_pipeline.py` current state: `resolve_project_name()` and the
  `compile_flow(...)` call (WITHOUT `global_agent`) are the current
  step 13 (`run_pipeline.py:466`–`471`); the effective agent resolution
  `effective_agent = workflow_agent if workflow_agent is not None else
  config.pipeline.agent` sits at `run_pipeline.py:483` — AFTER the
  compile (the current step 14); `apply_stage_env_wrappers` at
  `run_pipeline.py:495` and `apply_gate_env_wrappers` at
  `run_pipeline.py:502`; `write_afm_config(effective_agent, ...)` at
  `run_pipeline.py:525`. The reorder moves the resolution above the
  compile and passes it through.
- `gate_env_wrappers.py` current state: `_GATE_WRAPPER_BASE =
  Path("/tmp/goga-gate-env")` at `gate_env_wrappers.py:30`;
  `_select_gate_claims` at `gate_env_wrappers.py:72` — label-based
  selection (exact stage id, then the `<name>-\d+` suffix of every
  env-declaring workflow stage — the false-claim defect the boundary
  closes: a workflow-only stage with an ID such as `build-2` borrows env
  declared on `build`); `_write_step_closures` at
  `gate_env_wrappers.py:403` writes the closures BEFORE the flow text is
  read/patched (premature writes on a later failure — the design's
  preflight closes this); `_patch_verify_step` at
  `gate_env_wrappers.py:322` (the existing serialized-target patcher —
  reused as-is, addressed by index); `_validate_env_names` at
  `gate_env_wrappers.py:378`; `_patched_stage` at
  `gate_env_wrappers.py:165` rebuilds the gate WITHOUT the boundary
  fields (drops provenance); `apply_gate_env_wrappers` at
  `gate_env_wrappers.py:447` — the `workflow is None` early return and
  the no-claim return-before-read invariant already exist.
- Test harnesses present: `tests/pipeline/compiler/test_compile_flow_gates.py`
  (fixtures `_BASE_STAGES`, `_BASE_STAGES_REPEATABLE`,
  `_GATE_FREE_WORKFLOW`, `_GATE_FREE_GOLDEN` + the `_compile` helper; class
  groups Contract / Emission / Rejections / Edge / Plumbing),
  `tests/pipeline/compiler/test_data_models.py` (the signature-pin pattern
  `test_phase_step_signature_matches_contract` /
  `test_stage_step_signature_matches_contract`),
  `tests/pipeline/compiler/test_flow_verify_contract.py`
  (`test_flow_verify_signature_matches_contract` /
  `test_flow_verify_field_order_fixed`),
  `tests/pipeline/test_gate_env_wrappers_logic.py` (the DELIVER harness:
  `monkeypatch.setattr(gate_env_wrappers, "_GATE_WRAPPER_BASE", base)` on
  the initially absent `tmp_path / "wrappers"`; class groups Closure
  Generation / Verify Step Patch / In-Memory Rebuild / Claims and
  Invariants),
  `tests/pipeline/test_run_pipeline_workflow.py` and
  `tests/pipeline/test_run_pipeline.py` (the run harness:
  `mock.patch.object(_run_pipeline_module, "compile_flow",
  return_value=fake_documents())`, `fake_documents` from
  `tests/pipeline/conftest.py`).
- The project's git hooks (`.githooks/commit-msg`, `.githooks/pre-push`)
  reject `Co-Authored-By` trailers; `make install-hooks` wires them.
- Unrelated working-tree change: the `Dockerfile` codex version bump —
  out of scope for this design; leave it as-is, never fold it into the
  gates change.

## Gap Analysis

- Missing contract entity: `PipelineGateStep` — `pipeline_gate_step.py`
  does not exist (new file + facade `__all__` entry).
- Missing model fields: `PhaseStep.gates` / `StageStep.gates` (threading);
  `FlowVerify.pipeline_step_count` / `FlowVerify.workflow_stage_name`
  (the source boundary).
- Parser gap: no pass 4b — the stage-body `gates` grammar is unparsed
  (the raw key stays in the verbatim body and the compiler's authoring
  guard rejects it); `_PHASE_STEP_KEYS` / `_STAGE_STEP_KEYS` lack
  `"gates"`.
- Compiler gaps: no `global_agent` parameter (the public signature);
  gates emission runs only inside the workflow branch (`_reconstruct_body`)
  — a workflow-less pipeline with gates emits nothing (the core missing
  path); no pipeline prefix / combined list; no boundary recording;
  `_make_expanded_copy` drops the typed gates on loop copies;
  `_reject_gate_body` messages carry the wrong (workflow-scoped) site.
- Run-coordination gap: the effective global agent resolves AFTER the
  compile (current step 14) and is not passed to `compile_flow` — pipeline
  prompt checks cannot resolve the global tier.
- Delivery gaps: label-based claim selection (false claims on ID
  lookalikes — the `build`/`build-2` defect the boundary closes); no
  compiled-index addressing (`prefix + wf_index`); closures are written
  before the serialized targets are validated (premature writes); the
  rebuilt gate drops the settings-preserving boundary metadata.
- Test coverage gaps: none of the 35 design scenarios exist; the existing
  pins to update (the compile-flow signature pin, the `FlowVerify`
  field-order pin, the two source-neutral rejection messages, the
  `gates: []` forbidden-body case now legal, the run-pipeline compile-mock
  assertion).
- Existing code that can be reused: `_extract_step_assistants` (the 4a
  extraction/validation pattern 4b mirrors), `_deep_copy_without` (the
  exclusion sets), `_verify_step_from_authored` (the workflow suffix
  converter — reused as-is), `_verify_from_steps` (extended with the
  boundary), `_WRAPPER_PATH_TEMPLATE`/`_BARE_VERIFY_AGENT` (the command
  composition), `_patch_verify_step`/`_validate_env_names`/
  `_render_step_closure` (the delivery machinery — reused, re-addressed),
  `_GATE_FREE_GOLDEN` (the byte-identical guard), the eight test suites
  from the design's registry (all extended, no new files).
- No package boundary is expanded; no new cells; no new dependencies.

---

## Mandatory Rules

Extracted from the project convention (`.goga/usages/conventions.md` — the
`convention` practice referenced by every CODEMANIFEST header) and the
Python language rules (`goga-cell-python`): **binding on every task in this
plan**. Where a contract annotation is more specific, the contract wins;
where it is silent, these rules decide.

### R1 — Coding style (strictly per the convention)

- Python **3.10+ only**; all tool configuration via `pyproject.toml`; no new
  third-party dependencies (anything new would require a minimum version in
  `pyproject.toml` — this plan adds none).
- **Execute all code and tests inside a virtualenv** — create it if missing
  (`python3 -m venv .venv && .venv/bin/pip install -e '.[test]'`); the
  current environment already provides one (`.venv`, this session).
- **Relative imports for all intra-package references**
  (`from .pipeline_gate_step import PipelineGateStep`;
  `from ..pipeline.compiler import compile_flow`); absolute imports only
  for stdlib and third-party. Exception — inside `tests/`, cross-directory
  references use absolute imports rooted at the `tests` package
  (`from tests.pipeline.conftest import fake_documents`).
- **Data models via the stdlib `dataclasses` module with `kw_only=True`**;
  empty defaults; `None` only for the explicit absence of a value
  (`gates=None` = no checks; `pipeline_step_count=0` = no pipeline prefix);
  fixed declaration field order exactly as the contract states (the
  emission order / pin order).
- **Type hints mandatory**; signatures use `str`, `int`, `float`, `bool`,
  `list[T]`, `dict[str, T]`, `T | None` — no `*args`/`**kwargs`, no
  unparametrized `dict`/`list` (contract signatures govern; internal
  helpers follow the same idiom).
- **Naming**: PascalCase classes; snake_case functions, methods, properties
  (`goga-cell-python`).
- **Google-style docstrings mandatory** on all public functions, methods,
  and classes: first line capitalized and ending with a period; `Args` when
  the function accepts parameters; `Returns` when it returns a value;
  `Raises` when it raises beyond built-in types. No CLI surface changes in
  this plan.
- **Blank-line discipline** inside function/method bodies: one blank line
  between logical blocks (initialization vs conditions/loops; data
  preparation vs processing; processing vs return).
- **Logging**: `logging` with structured `extra` metadata and lowercase
  messages. The design pins the exact log discipline: the existing
  `logger.info("compile_flow: %s → %s", …)` stays;
  `apply_gate_env_wrappers` logs stage ids only
  (`logger.info("wrote gate env wrappers", extra={"stages": sorted(…)})`).
  Env values, credential values, and authored payloads are NEVER logged or
  included in error text. `run_pipeline` keeps its `debug`-level
  composition logging.

### R2 — Test writing (strictly per the convention)

- **pytest** runs tests; **ruff** lints/formats test code; test libraries
  come only from `[project.optional-dependencies] test`.
- **Tests mirror the source structure directly** and live in the existing
  suites this design extends (the design's registry — **no new test
  files**): `tests/pipeline/compiler/test_parse_dsl.py`,
  `test_data_models.py`, `test_compile_flow_gates.py`,
  `test_flow_verify_contract.py`, `test_serialize_flow_verify_slot.py`,
  `tests/pipeline/test_gate_env_wrappers_logic.py`,
  `test_run_pipeline_workflow.py`, `test_run_pipeline.py`. Each test
  directory already has its `__init__.py`; fixtures ride
  `tests/pipeline/conftest.py`.
- **Naming**: files `test_<module>.py`; functions
  `test_<what>_<scenario>`; grouping `class Test<Component>:`; self-
  documenting names, minimal comments.
- **Coverage**: unit tests for every public function/method/class — main
  scenario and typical data; edge cases for empty inputs (`None`, `""`,
  `[]`, `{}`), boundary values (`0`, negative), invalid types, and
  expected exceptions via `pytest.raises`.
- **Boundary tests** use `@pytest.mark.parametrize` with a table of values
  including each boundary (the Task 3 grammar table — every row of the
  design's item-grammar table — and the Task 5 agent-resolution chain are
  exactly this shape).
- **Mocks**: pure logic — no mocks (the compiler tests are pure); file
  I/O — only the `tmp_path` fixture (`tmp_path / "pipeline.yml"` /
  `"flow.yml"` absolute paths per the design's general setup); the
  run-path tests mock at the module boundary only
  (`mock.patch.object(_run_pipeline_module, "compile_flow",
  return_value=fake_documents())` — the existing harness); DELIVER tests
  patch `_GATE_WRAPPER_BASE` to the absent `tmp_path / "wrappers"` and
  set credential fixtures to synthetic values, asserting permissions
  with `stat.S_IMODE`.
- **Strict errors**: every parser/compiler rejection is pinned with
  `pytest.raises(StructuralError, match=…)` using the exact path-shaped
  message texts from the design (the canonical messages are normative);
  delivery rejections with `pytest.raises(ValueError, match=…)`.
- **Byte assertions** only where serialization or byte preservation is
  under test (the golden test, the no-touch delivery tests); otherwise
  assert through `FlowStage.fields` / `yaml.safe_load(flow_path.read_text())`.

### R3 — Linters and formatters at every stage and every local commit

- **ruff is the project's linter AND formatter**, configured in
  `pyproject.toml` (`target-version = "py310"`, `line-length = 120`,
  the full rule selection `E W F I N UP B SIM PL PLR C4 DTZ PT ARG RUF PTH
  C90` with `max-complexity = 10`, per-file ignores for `tests/**`, and
  `[tool.ruff.format]` double quotes / LF / magic trailing comma).
- **Every development stage**: each coding task below ends with its Lint
  step and no task is complete until BOTH pass:
  - `.venv/bin/python -m ruff check goga/ tests/` — zero errors;
  - `.venv/bin/python -m ruff format --check <files touched by this
    task>` — clean (fix with `.venv/bin/python -m ruff format
    <files>`; the whole repo is currently format-clean — keep it that
    way).
- **Every local commit**: before any `git commit` made during execution,
  the committing task's full gate must be green in that working tree —
  `ruff check`, the scoped `ruff format --check`, and the task's test
  command. Never commit with a red gate; never `--no-verify` past it.
- **Commit messages carry no `Co-Authored-By` trailers** — the project's
  `commit-msg`/`pre-push` hooks reject them. Run `make install-hooks`
  once before the first commit if hooks are not wired.
- McCabe `max-complexity = 10` is a decomposition signal: if `ruff check`
  flags complexity (a live risk in `_extract_step_gates` and the
  rewritten `_gates_emission`), decompose into internal helpers (allowed
  within the cell) rather than suppressing.

### R4 — REPL development cycle (continuous evaluation, hot reload, migration to source)

The workflow of every coding task is structured around a REPL loop, per the
CODEMANIFEST header Annotations of both cells (the `convention` practice is
used for "Organizing the REPL development cycle"); the concrete protocol is
elaborated here:

- **Work inside the virtualenv REPL** — every interactive evaluation runs
  as `.venv/bin/python -i` (or `.venv/bin/python -c …` scratch invocations)
  against the installed working tree, never against a stale interpreter or
  an ad-hoc script outside the repo.
- **Continuous interactive evaluation** — while implementing each unit, keep
  a live REPL session exercising the real artifacts: feed pipeline-file
  snippets to `parse_dsl` and inspect `step.gates` / `step.body`; construct
  `PipelineGateStep` instances; drive `compile_flow` on `tmp_path`
  pipeline fixtures with each `global_agent` tier and read the emitted flow
  text through `FlowStage.fields` and `yaml.safe_load`; hand compiled
  stages to `apply_gate_env_wrappers` and read the patched flow text.
  Evaluate behavior by observing real outputs (model fields, YAML text,
  raised error messages) — not by reading code.
- **Hot reloading** — after every source edit, reload the touched module in
  the session (`importlib.reload(goga.pipeline.compiler.parse_dsl)` and
  every dependent re-import) or restart the REPL entry, so evaluation
  always executes the current code; never reason from pre-edit state. For
  the `compile_flow`/`serialize_flow` chains prefer fresh subprocess runs
  (`.venv/bin/python -c …`) when reload ordering across modules gets
  fragile; for the delivery chain always use a fresh run (it spans
  compiler output and text patching).
- **Code migration to source files** — the REPL is scratch: every snippet
  that works (a grammar-validation arm, a combined-list branch, a
  wrapper-address computation) is migrated into its target module with
  convention-compliant naming, type hints, and docstrings before the step
  counts as done. No behavior may live only in a REPL session; the
  deliverable is the module plus its tests.
- **REPL findings become tests** — whenever REPL exploration confirms a
  behavior (an exact error path string, an emission shape, the golden
  bytes of a gate-free compile, an indentation level of the patch), pin
  it immediately as a formal test in the task's test file; the formal
  suite — not the REPL — is the completion authority.

---

## Tasks

> **Package ordering rule**: coding tasks for each package are completed before starting the next. Within each coding task, contract tests are written first (TDD workflow). Order: `goga/pipeline/compiler` (Tasks 1–5) → `goga/pipeline` (Tasks 6–7) → integration (Task 8) → full sweep (Task 9).

### Task 1: Pipeline gates data model — `PipelineGateStep` + facade export (TDD coding)

Create the new compiler-cell data model (pure data, no validation, no
interpretation) and export it from the facade. Covers contract entity
`PipelineGateStep` (`pipeline_gate_step.py`) in `goga/pipeline/compiler`.

**Usages relevant to this task:**
- `convention`: `@dataclass(kw_only=True)` models; Google docstrings;
  module docstring mirroring `pipeline_assistant.py` (the sibling data
  model); relative imports; PascalCase naming.

**CRITICAL: `CODEMANIFEST` files — read-only contract definitions. Do NOT modify them. If implementation does not match the contract, fix the implementation — never fix the contract.**

- [x] **Declaration**: declare Task 1 (pipeline gates data model) being executed
- [x] **Contract tests**: extend `tests/pipeline/compiler/test_data_models.py` (the `test_pipeline_assistant_*` pattern) with `test_facade_exports_pipeline_gate_step` (from the design's test stack trace): `from goga.pipeline.compiler import PipelineGateStep` — the imported class IS the class defined in `pipeline_gate_step.py`; `"PipelineGateStep" in compiler.__all__`; the existing helpers stay private. Plus the model pins: `kw_only` enforcement (`is_kw_only_dataclass` — the existing helper), the signature pin `test_pipeline_gate_step_signature_matches_contract`: parameter list `["name", "script", "prompt"]` with defaults `script=None`, `prompt=None` and `name` required (`pytest.raises(TypeError)` on missing) — expected to fail at this stage
- [x] **Code**: create `goga/pipeline/compiler/pipeline_gate_step.py` — `@dataclass(kw_only=True)` `PipelineGateStep` with `name: str` (required, no default), `script: str | None = None`, `prompt: str | None = None` (fixed order); module docstring + Google-style class docstring mirroring `pipeline_assistant.py`; the docstring documents the parse-time guarantees (exactly one of `script`/`prompt` is not None on every parsed instance — enforced by `parse_dsl`, NOT by this model)
- [x] **Code**: export from `goga/pipeline/compiler/__init__.py` — relative import `from .pipeline_gate_step import PipelineGateStep` (module order) and `__all__` entry between `PipelineDocument` and `PipelineHeader`; the existing helpers stay private
- [x] **REPL checkpoint**: in the virtualenv REPL, construct `PipelineGateStep(name="checks", script="pytest -q")` and `PipelineGateStep(name="review", prompt="Review the change.")`; observe `[f.name for f in fields(...)]` and the defaults — reload (`importlib.reload`) after any edit
- [x] **Interface verification**: `.venv/bin/python -m pytest tests/pipeline/compiler/test_data_models.py -v` — all pass
- [x] **Logic tests**: defaults carry `None` for both payload fields; `name` has no default; the model performs NO exclusivity check (it accepts a degenerate programmatic instance — `compile_flow`'s defensive check rejects it, per the design's edge case); property annotations carry the contract descriptions
- [x] **Debugging**: `.venv/bin/python -m pytest tests/pipeline/compiler -x` — fix implementation code until all tests pass (do NOT fix test code)
- [x] **Contract re-verification**: facade `__all__` and importability match the CODEMANIFEST obligation; field names/order/defaults match the declared properties; no import of the workflow cell inside `pipeline_gate_step.py`
- [x] **Lint**: `.venv/bin/python -m ruff check goga/ tests/` + `.venv/bin/python -m ruff format --check goga/pipeline/compiler/pipeline_gate_step.py goga/pipeline/compiler/__init__.py tests/pipeline/compiler/test_data_models.py` — fix formatting if necessary
- [x] **Completion**: mark checkboxes complete

### Task 2: Thread `gates` through `PhaseStep` and `StageStep` (TDD coding)

Add the trailing `gates` field to the two existing step models. Covers
changed entities `PhaseStep` (`phase_step.py`) and `StageStep`
(`stage_step.py`).

**Usages relevant to this task:**
- `convention`: `kw_only=True` dataclass fields with `None` default for
  explicit absence; field-order pins belong in the contract tests.

**CRITICAL: `CODEMANIFEST` files — read-only contract definitions. Do NOT modify them. If implementation does not match the contract, fix the implementation — never fix the contract.**

- [x] **Declaration**: declare Task 2 (step-model gates threading) being executed
- [x] **Contract tests**: extend `tests/pipeline/compiler/test_data_models.py` — `test_phase_step_signature_matches_contract` / `test_stage_step_signature_matches_contract` gain the trailing `gates: list[PipelineGateStep] | None = None` parameter (after `assistants`); `test_phase_step_constructible_kw_only` / `test_stage_step_constructible_kw_only` construct instances carrying `gates=[PipelineGateStep(name="g", script="true")]`; the `dataclasses.fields` order pin gains `gates` last — expected to fail at this stage
- [x] **Code**: `goga/pipeline/compiler/phase_step.py` — trailing field `gates: list[PipelineGateStep] | None = None` after `assistants` (relative import of the type per convention); the docstring field description gains the gates paragraph (authored order; `None` when absent or authored empty; extracted from the verbatim body at parse; extend-stages constructed by the compiler carry `gates=None`)
- [x] **Code**: `goga/pipeline/compiler/stage_step.py` — same trailing field after `assistants`; the docstring notes an extend-stage constructed by the compiler receives `gates=None` — its own checks remain available only through its same-named effective workflow stage entry
- [x] **REPL checkpoint**: in the REPL, build `PhaseStep(name="build", title="Build", body={}, gates=[PipelineGateStep(name="base", script="make check")])` and `StageStep(name="build", title="Build", depends_on=None, body={}, gates=None)`; observe `[f.name for f in fields(...)]` ending in `gates`
- [x] **Interface verification**: `.venv/bin/python -m pytest tests/pipeline/compiler/test_data_models.py -v` — all pass
- [x] **Logic tests**: default construction leaves `gates is None` on both models (every existing construction site — including the extend-step constructors and `_make_expanded_copy` until Task 5 — stays valid without edits; additive law)
- [x] **Debugging**: `.venv/bin/python -m pytest tests/pipeline/compiler -x` — fix implementation code until all tests pass (do NOT fix test code)
- [x] **Contract re-verification**: both models keep their declared API; the body exclusion description (name/title/assistants/gates) matches the docstring; every existing construction site is valid (additive default)
- [x] **Lint**: `.venv/bin/python -m ruff check goga/ tests/` + `.venv/bin/python -m ruff format --check goga/pipeline/compiler/phase_step.py goga/pipeline/compiler/stage_step.py tests/pipeline/compiler/test_data_models.py` — fix formatting if necessary
- [x] **Completion**: mark checkboxes complete

### Task 3: `parse_dsl` pass 4b — the stage-body gate grammar (TDD coding)

Implement the parser side: `_extract_step_gates` validating the full
stage-body `gates` grammar in both body formats, the key-set extension,
and the extractor call sites. Covers the `parse_dsl` contract pass 4b in
`goga/pipeline/compiler/parse_dsl.py`.

**Usages relevant to this task:**
- `convention`: parametrized boundary tables; `pytest.raises` with exact
  messages; pure-function tests without mocks; `f"… in stage {name}…"`
  message shape (the existing error-message idiom).
- `parse-dsl` (imported from `goga/pipeline/compiler/.usages/parse-dsl.md`):
  the consumer surface this task must stay consistent with — the
  "Stage-body completion gates" section, the field table, and the error
  semantics already document exactly what lands here.

**CRITICAL: `CODEMANIFEST` files — read-only contract definitions. Do NOT modify them. If implementation does not match the contract, fix the implementation — never fix the contract.**

- [x] **Declaration**: declare Task 3 (parser gates grammar) being executed
- [x] **Contract tests** (positive — extend `tests/pipeline/compiler/test_parse_dsl.py`, new class `TestParseDslStageGates`; PARSE harness: feed the fixture text directly to `parse_dsl`). Expected to fail at this stage.

Context — the standard fixture (verbatim from the design's general setup; both body formats):

```yaml
name: review
description: Review fixtures
---
build:
  title: Build
  gates:
    - {name: base, script: make check}
```

The PHASES equivalent uses `- name: build` and the same title and gates.

Context — `_extract_step_gates(stage_name, item)` algorithm (per contract pass 4b; verbatim from the design; the zero-based authored index `i`; check order is normative):

```
1. IF "gates" not in item: gates = None
   ELSE IF item["gates"] == []: gates = None            # empty equals absence
   ELSE IF item["gates"] is not a list (incl. null / scalar / map):
     StructuralError "non-list gates in stage {name}.gates"
2. FOR i, entry in enumerate(item["gates"]):
   a. entry is not a mapping
      → "non-mapping gate step in stage {name}.gates[{i}]"
   b. set(entry) ⊄ {name, script, prompt}
      → "unknown key in stage {name}.gates[{i}]: {key}; valid keys: name, script, prompt"
   c. "name" missing OR not a str OR empty OR whitespace-only
      → "invalid gate name in stage {name}.gates[{i}]"
   d. (script present) == (prompt present)               # both or neither
      → "gate step must carry exactly one of script/prompt in stage {name}.gates[{i}]"
   e. script selected:
      scalar str: empty/whitespace-only
        → "invalid script in stage {name}.gates[{i}]"
        else script_value = script                      # verbatim
      list: empty OR any item not a str / empty / whitespace-only
        → "invalid script list in stage {name}.gates[{i}]"
        else script_value = "\n".join(items)            # authored order
      other type → "invalid script in stage {name}.gates[{i}]"
   f. prompt selected: not a str OR empty OR whitespace-only
      → "invalid prompt in stage {name}.gates[{i}]"
      else prompt_value = prompt                        # verbatim
   → PipelineGateStep(name=…, script=script_value, prompt=prompt_value)
```

Emptiness is detected via `str.strip()` for validation ONLY — the accepted
payload is carried verbatim (non-mutating check). The canonical messages
above are normative for the tests (wording of the surrounding sentence is
implementation freedom; the path and the distinguished condition are
contractual).

- [x] **Contract tests (positive, from the design's test stack trace)**:
  - `test_stage_gates_parse_into_typed_steps_both_formats` — each fixture body format with gates `[{name: tests, script: pytest -q}, {name: review, prompt: Review the change.}]`; assertions: `fmt is BodyFormat.PHASES` / `BodyFormat.STAGES` respectively; `step.gates == [PipelineGateStep(name="tests", script="pytest -q"), PipelineGateStep(name="review", prompt="Review the change.")]`; `"gates" not in step.body`
  - `test_list_script_joins_with_newlines` — the base gate replaced with `{name: checks, script: [pytest tests/pipeline, ruff check .]}`; assertion: `step.gates == [PipelineGateStep(name="checks", script="pytest tests/pipeline\nruff check .")]`
  - `test_empty_gates_list_parses_to_none` — the build gates replaced with `[]` in each format; assertions: `step.gates is None`; `"gates" not in step.body`
- [x] **Code**: implement `_extract_step_gates(stage: str, item: dict[str, Any]) -> list[PipelineGateStep] | None` per the algorithm above; all errors through the existing `StructuralError` channel
- [x] **Code**: add `"gates"` to `_PHASE_STEP_KEYS` and `_STAGE_STEP_KEYS` (the body exclusion sets)
- [x] **Code**: call `_extract_step_gates` from `_extract_phase_step` and `_extract_stage_step` immediately after `_extract_step_assistants` (the 4a-before-4b ordering preserved — assistants errors precede gates errors for the same step); thread the result into the `PhaseStep`/`StageStep` constructors (`gates=…`)
- [x] **Existing-test update**: `tests/pipeline/compiler/test_compile_flow_gates.py::test_gates_and_verify_keys_forbidden_in_stage_body` — drop the `gates: []` parametrize case (now legal: the parser normalizes it to `None`, and the new normalization test covers it); keep the `verify` case
- [x] **REPL checkpoint**: in the REPL, run `parse_dsl` on each positive fixture and on 2–3 malformed inputs; observe the model and the exact error lines; hot-reload `parse_dsl` after each edit before re-evaluating; pin every observed error line into the parametrized table
- [x] **Interface verification**: `.venv/bin/python -m pytest tests/pipeline/compiler/test_parse_dsl.py -v` — positive tests pass
- [x] **Logic tests (negative — parametrized tables, `pytest.raises(StructuralError, match=re.escape(msg))`)**:
  - `test_non_list_gates_rejected` — the build gates value replaced with `null`, `"x"`, and `{a: 1}`; every case matches `^non-list gates in stage build\.gates$` (an authored `gates:`/`gates: null` is a present value that is not a list — rejected, not silenced)
  - `test_gate_item_grammar_rejected` — the design's full item-grammar table (parametrize one row per item; expected cause verbatim): `pytest` → non-mapping gate step; `{name: g, script: run, timeout: 1h}` / `{…, agent: x}` / `{…, env: {A: "1"}}` / `{…, typo: 1}` → unknown key (the message names the exact key and lists `name, script, prompt`); `{script: run}`, `{name: 3, …}`, `{name: "", …}`, `{name: " ", …}` → invalid gate name; `{name: g}`, `{name: g, script: run, prompt: Review}`, `{name: g, script: null, prompt: Review}` → exactly one of script/prompt; `{name: g, script: 42}`, `{name: g, script: ""}`, `{name: g, script: " "}`, `{name: g, script: null}` → invalid script; `{name: g, script: []}`, `{name: g, script: [run, ""]}`, `{name: g, script: [run, " "]}`, `{name: g, script: [run, 42]}` → invalid script list; `{name: g, prompt: 42}`, `{name: g, prompt: ""}`, `{name: g, prompt: " "}`, `{name: g, prompt: null}` → invalid prompt — every assertion contains `stage build.gates[0]` and the corresponding cause
- [x] **Logic tests (edge)**: a multi-line block-literal script payload (a single `str` with `"\n"`) carries verbatim; a whitespace-only payload is rejected while an accepted payload is never stripped; the raw `verify` key stays in the verbatim body (`parse_dsl(text)[2].steps[0].body["verify"] == "make test"` — the parse-side assertion of the design's `test_raw_verify_key_still_forbidden`); the boolean `assistants.<assistant>.gate` key is untouched (different validation path — existing suite green)
- [x] **Debugging**: `.venv/bin/python -m pytest tests/pipeline/compiler -x` — fix implementation code until all tests pass (do NOT fix test code)
- [x] **Contract re-verification**: the key-presence test (`in`) distinguishes an omitted key from an authored `null`; unknown/forbidden keys (`agent`, `env`, `timeout`, typos) land in the unknown-key message; general stage-body fields stay verbatim and unvalidated (the grammar is scoped to the `gates` key alone); the full parse suite stays green (gate-free pipelines parse identically)
- [x] **Lint**: `.venv/bin/python -m ruff check goga/ tests/` + `.venv/bin/python -m ruff format --check goga/pipeline/compiler/parse_dsl.py tests/pipeline/compiler/test_parse_dsl.py tests/pipeline/compiler/test_compile_flow_gates.py` — fix formatting, decompose if necessary
- [x] **Completion**: mark checkboxes complete

### Task 4: `FlowVerify` source boundary fields (TDD coding)

Extend the compiled gate model with the two in-memory boundary fields.
Covers the `FlowVerify` contract changes in
`goga/pipeline/compiler/flow_verify.py`.

**Usages relevant to this task:**
- `convention`: `kw_only=True` dataclasses; `None` for explicit absence,
  `0` as the direct-construction prefix default; field-order pins in the
  contract tests.

**CRITICAL: `CODEMANIFEST` files — read-only contract definitions. Do NOT modify them. If implementation does not match the contract, fix the implementation — never fix the contract.**

- [x] **Declaration**: declare Task 4 (FlowVerify boundary fields) being executed
- [x] **Contract tests**: extend `tests/pipeline/compiler/test_flow_verify_contract.py` — `test_flow_verify_signature_matches_contract` and `test_flow_verify_field_order_fixed` gain the two trailing fields (`pipeline_step_count`, `workflow_stage_name`); `test_flow_verify_contract_defaults_and_order` (from the design): `FlowVerify(steps=[])` → default prefix `0`, source `None`; `dataclasses.fields(FlowVerify)` names equal `["steps", "max_failures", "review_patience", "fresh_correction", "pipeline_step_count", "workflow_stage_name"]`; `inspect.signature(FlowVerify)` parameters all keyword-only — expected to fail at this stage
- [x] **Code**: `goga/pipeline/compiler/flow_verify.py` — two trailing fields `pipeline_step_count: int = 0` and `workflow_stage_name: str | None = None` (fixed order after `fresh_correction`); the docstring gains the boundary paragraph (in-memory source metadata; pipeline-only → count == full length, name `None`; workflow-only → count 0, name = base stage; the mixed-suffix law — the workflow check at authored index `i` occupies compiled index `pipeline_step_count + i`; direct-constructor defaults retain the legacy lookup path; preserved on rebuild after env delivery)
- [x] **REPL checkpoint**: in the REPL, construct `FlowVerify(steps=[])` and `FlowVerify(steps=[…], max_failures=3, pipeline_step_count=1, workflow_stage_name="build")`; observe the field names order and defaults
- [x] **Interface verification**: `.venv/bin/python -m pytest tests/pipeline/compiler/test_flow_verify_contract.py -v` — all pass
- [x] **Logic tests**: defaults carry no provenance (`0`/`None` — direct construction without metadata keeps the legacy delivery path); an authored `0` prefix IS a value; the settings fields keep their authored-zero semantics (existing tests)
- [x] **Debugging**: `.venv/bin/python -m pytest tests/pipeline -x` — fix implementation code until all tests pass (do NOT fix test code)
- [x] **Contract re-verification**: the direct constructor stays valid without the new fields (tests, tools); field names/order/types match the declared properties; the boundary does not influence the settings, key order, or the list/container form (no behavior read from it in this task)
- [x] **Lint**: `.venv/bin/python -m ruff check goga/ tests/` + `.venv/bin/python -m ruff format --check goga/pipeline/compiler/flow_verify.py tests/pipeline/compiler/test_flow_verify_contract.py` — fix formatting if necessary
- [x] **Completion**: mark checkboxes complete

### Task 5: `compile_flow` combined gates emission — `global_agent`, boundary recording, loop copies (TDD coding)

Implement the compiler's combined-list translation: the `global_agent`
parameter, the restructured `_gates_emission` running in both branches,
the pipeline prefix converter with the agent resolution chain, the
boundary recording, the loop-copy gates carriage, and the source-neutral
messages. Covers the `compile_flow` contract changes in
`goga/pipeline/compiler/compile_flow.py` (+ the
`test_serialize_flow_verify_slot.py` boundary-never-serialized test).

**Usages relevant to this task:**
- `gates` (imported from `goga/pipeline/workflow/.usages/gates.md`): the
  authoring vocabulary of the consumed workflow instructions — the
  workflow suffix conversion follows its grammar, explicit-agent rule,
  timeout rules, and retry settings.
- `parse-workflow` (`goga/pipeline/workflow/.usages/parse-workflow.md`): the
  parse-time guarantees re-checked defensively (script/agent exclusivity,
  prompt binding — `_verify_step_from_authored`'s existing guards stay).
- `afm`: the emitted verify contract — both engine forms, the
  max_failures/review_patience/fresh_correction container, the bare-
  `claude` credential exception (the wrapper path composition).
- `convention`: `tmp_path` fixtures; exact substring/byte assertions on
  serialized text; decomposition of the emission helpers.
- `compile-flow` (the cell's own consumer guide — current): documents
  exactly this behavior; the implementation must match it.
- `beautiful_yaml` (`.goga/usages/cooks/beautiful_yaml.md`): preserve
  `yaml.dump(data, sort_keys=False, default_flow_style=False,
  allow_unicode=True, indent=2)` and the byte-identical gate-free golden;
  do not change serializer parameters.
- `serialize-flow` (`goga/pipeline/compiler/.usages/serialize-flow.md`):
  preserve list/container verify forms and engine step key order `name`,
  `run|command`, `timeout`, `prompt`; boundary metadata is never serialized
  and `serialize_flow.py` is not changed.
- `memory` (`goga/pipeline/workflow/.usages/memory.md`): preserve workflow
  memory parser/materialization and `memory_emission`; existing memory
  checks stay before gates 4.11.
- `assistants` (`goga/pipeline/workflow/.usages/assistants.md`): preserve
  collaboration attachment extraction/emission and
  `collaboration_emission`; attachment checks 4.10 stay before gates 4.11.

**CRITICAL: `CODEMANIFEST` files — read-only contract definitions. Do NOT modify them. If implementation does not match the contract, fix the implementation — never fix the contract.**

- [x] **Declaration**: declare Task 5 (combined gates emission) being executed
- [x] **Contract tests**: extend `tests/pipeline/compiler/test_compile_flow_gates.py` (the class groups Emission / Rejections / Edge) with the tests below — the COMPILE harness calls `compile_flow(pipeline_path, flow_path, workflow=workflow_doc, global_agent=…)`; `workflow_doc` is `None` unless stated or the result of `parse_workflow` on the specified workflow YAML; `verify` is read through the matching `FlowStage.fields`. Expected to fail at this stage.
  - `test_compile_flow_signature_gains_global_agent` — `inspect.signature(compile_flow).parameters` names equal `["pipeline_path", "flow_path", "workflow", "root_dir", "project_name", "global_agent"]`; the last four default to `None`, the first two have no default (replaces/extends the existing signature pin)

Context — `_gates_emission` combined algorithm (verbatim from the design; the call runs AFTER the workflow/workflow-less branch):

```
_gates_emission(workflow, effective, expanded, expanded_ids, global_agent):
  settings = workflow.gates if workflow is not None else None
  bodies = {step.name: step.body for step in expanded}
  FOR base_name, produced_ids in expanded_ids.items():
    pipeline_gates = expanded-step(produced_ids[0]).gates or []
    wf = effective.get(base_name)
    wf_gates = wf.gates or [] if wf else []
    combined = pipeline_gates + wf_gates
    IF NOT combined: continue                      # no verify key
    _reject_gate_body(base_name, bodies[produced_ids[0]])
    stage_agent = wf.agent if wf else None         # includes extend-entry agent
    pipeline_steps = [ _verify_step_from_pipeline(base_name, i, g, stage_agent,
                                                  global_agent)
                      FOR i, g IN enumerate(pipeline_gates) ]
    wf_steps = [ _verify_step_from_authored(base_name, i, g)
                 FOR i, g IN enumerate(wf_gates) ]
    verify = FlowVerify(steps = pipeline_steps + wf_steps,
                         **settings_translation(settings),  # None ⇒ list form
                         pipeline_step_count = len(pipeline_steps),
                         workflow_stage_name = base_name IF wf_steps ELSE None)
    FOR produced_id IN produced_ids: verify_by_id[produced_id] = verify
```

Context — `_verify_step_from_pipeline(stage_name, index, step, stage_agent, global_agent)` (verbatim from the design):

```
IF (step.script is None) == (step.prompt is None):
  → StructuralError "pipeline gate step must carry exactly one of
                     script/prompt in stage {base_name}.gates[{index}]"
payload = step.script IF step.script is not None ELSE step.prompt
IF payload is not a str OR payload.strip() is empty:
  → StructuralError (same path; the degenerate-payload arm)
IF step.script is not None:
  → FlowVerifyStep(name=step.name, run=step.script, timeout="1h")
agent = first value that is not None in (stage_agent, global_agent, "claude")
command = "claude" IF agent == "claude"
          ELSE "/home/goga/bin/{agent}-as-claude.sh"
→ FlowVerifyStep(name=step.name, command=command,
                 prompt=step.prompt, timeout=None)
```

Canonical messages (normative): `gates are forbidden on a script stage in
{base_name}` and `gates are forbidden on a planning-only stage in
{base_name}` — SOURCE-NEUTRAL (bare `{base_name}`, not
`workflow.stages.{base_name}`: a pipeline-only gate on a script stage must
fail with `workflow=None` too); the defensive pipeline-step message above.

- [x] **Code**: `compile_flow` signature gains `global_agent: str | None = None` (last parameter; docstring `Args` entry per the contract text — caller-resolved, consumed only by the pipeline prompt converter)
- [x] **Code**: `_make_expanded_copy` passes `gates=copy.deepcopy(step.gates)` in BOTH formats (the `PhaseStep` and `StageStep` construction sites); count-1 stages pass the original object through trivially
- [x] **Code**: `_reconstruct_body` restructured — returns `(reconstructed, notes, memory_emission, collaboration_emission, effective, expanded_ids)` (no longer the gates map; `effective` from `_effective_overrides`, `expanded_ids` from `_expand_loops`); extend-step construction sites stay `gates=None` (the constructor default — extend-stages never inherit pipeline gates); docstrings updated
- [x] **Code**: `compile_flow` workflow-less branch keeps the identity id map and now yields `effective = {}` / `expanded_ids = {step.name: [step.name]}`; ONE `_gates_emission(workflow, effective, reconstructed, expanded_ids, global_agent)` call runs after the branch (workflow-less: `workflow=None` → settings `None`); the `verify_by_id` feed into `_canonical_fields(verify_fields=verify_by_id.get(step.name))` stays
- [x] **Code**: implement `_verify_step_from_pipeline` per the algorithm above (the agent chain: effective stage agent → `global_agent` → `"claude"`; `claude` composes the bare alias, every other value the wrapper path — an accepted empty string composes `/home/goga/bin/-as-claude.sh` verbatim)
- [x] **Code**: rewrite `_gates_emission` per the combined algorithm above (signature gains `global_agent`; workflow optional); `_verify_from_steps` extended to record `pipeline_step_count=len(pipeline_steps)` and `workflow_stage_name=base if wf_steps else None`; the same `FlowVerify` object maps to every produced id (canonical assembly deep-copies it per stage — existing discipline)
- [x] **Code**: `_reject_gate_body` messages become source-neutral (`f"gates are forbidden on a script stage in {stage_name}"` / planning-only counterpart — drop the `workflow.stages.` prefix)
- [x] **Existing-test update**: `tests/pipeline/compiler/test_compile_flow_gates.py::test_gates_on_script_stage_rejected` — replace the expected message with `gates are forbidden on a script stage in s`; `::test_gates_on_planning_only_stage_rejected` — replace it with `gates are forbidden on a planning-only stage in p`. Keep the existing fixtures and every other assertion unchanged
- [x] **REPL checkpoint**: in fresh REPL subprocess runs (the chain spans modules), compile the positive fixtures on `tmp_path` with each `global_agent` tier; observe the emitted flow text (verify key presence, `1h` default, `claude` bare alias vs wrapper path, the YAML step mappings) before pinning the assertions; confirm a gate-free pipeline compiles to identical text
- [x] **Interface verification**: `.venv/bin/python -m pytest tests/pipeline/compiler/test_compile_flow_gates.py -v` — `test_compile_flow_signature_gains_global_agent` and the other contract tests pass before proceeding to the logic tests
- [x] **Logic tests (positive — from the design's test stack trace; assertions verbatim)**:
  - `test_pipeline_only_gates_compile_verify_in_order` — map gates `[{name: tests, script: pytest -q}, {name: review, prompt: Review the change.}]`, COMPILE with `workflow=None, global_agent=None`; `verify.steps == [FlowVerifyStep(name="tests", run="pytest -q", timeout="1h"), FlowVerifyStep(name="review", command="claude", prompt="Review the change.")]`; YAML verify equals `[{"name": "tests", "run": "pytest -q", "timeout": "1h"}, {"name": "review", "command": "claude", "prompt": "Review the change."}]`; the returned original step retains both typed source gates and carries no verify field
  - `test_combined_gates_pipeline_first_workflow_second` — the base fixture and workflow `stages: {build: {gates: [{name: wf, script: make verify}]}}`; `[(g.name, g.run) for g in verify.steps] == [("base", "make check"), ("wf", "make verify")]`; prefix 1 and source name `"build"`; YAML verify contains only the two engine step mappings
  - `test_duplicate_names_remain_independent` — base gate renamed `checks`; workflow adds two more `checks` steps; three source entries: `[("checks", "make check"), ("checks", "make verify"), ("checks", "make lint")]`; prefix 1
  - `test_pipeline_prompt_gate_agent_resolution_chain` — parameterize `(stage_agent, global_agent, command)` as `("reviewer", "coder", "/home/goga/bin/reviewer-as-claude.sh")`, `(None, "coder", "/home/goga/bin/coder-as-claude.sh")`, `(None, None, "claude")`, and `("", "coder", "/home/goga/bin/-as-claude.sh")` (a non-None stage value supplied via the workflow override); `verify.steps == [FlowVerifyStep(name="review", command=command, prompt="Review the change.")]`; `"timeout" not in serialized_verify[0]`
  - `test_extend_stage_authors_own_workflow_gates_no_pipeline_inheritance` — base fixture + workflow `extend: {harden: {after: [build], title: Harden}}` and `stages: {harden: {gates: [{name: g, script: "true"}]}}`; `[s.name for s in pipeline_doc.body.steps] == ["build"]`; build has only `("base", "make check")` with prefix 1, source `None`; harden has only `("g", "true")` with prefix 0, source `"harden"`; harden depends on `["build"]`
  - `test_settings_apply_to_pipeline_only_gates` — base fixture + workflow `gates: {patience: 0, max_iterations: 3, fresh_correction: false}` with no workflow stage entries; `list(serialized_verify) == ["steps", "max_failures", "review_patience", "fresh_correction"]`; last three values equal `3`, `0`, and `False`, with `fresh_correction is False`
  - `test_loop_copies_carry_combined_gate_and_boundary` — each body format with workflow `stages: {build: {loop: 2, gates: [{name: wf, script: make verify}]}}`; `[s.id for s in flow_doc.stages] == ["build-1", "build-2"]`; build-2 depends on `["build-1"]`; both verify values have steps base/`make check` and wf/`make verify`, prefix 1 and source `"build"`
  - `test_gate_free_pipeline_compiles_byte_identical` — reuse `_BASE_STAGES_REPEATABLE`, `_GATE_FREE_WORKFLOW`, `_GATE_FREE_GOLDEN`: `flow_path.read_bytes() == _GATE_FREE_GOLDEN.encode()`; absent verify for every stage and `all(step.gates is None for step in pipeline_doc.body.steps)`
  - `test_global_agent_claude_composes_bare_alias` — build gates `[{name: review, prompt: Review}]`, COMPILE with `workflow=None, global_agent="claude"`; `verify.steps == [FlowVerifyStep(name="review", command="claude", prompt="Review")]`; YAML command equals `"claude"`
- [x] **Logic tests (negative — from the design's test stack trace)**:
  - `test_gates_on_script_stage_rejected_pipeline_only` — stage-body `script: make all` added to the base fixture; COMPILE with `workflow=None`; `StructuralError` with `gates are forbidden on a script stage in build`; `not flow_path.exists()`
  - `test_gates_on_planning_only_stage_rejected_combined` — `roles: [planner]` or `roles: [planning]` added to the base fixture, workflow `stages: {build: {gates: [{name: wf, script: make verify}]}}`; COMPILE with the parsed workflow (both role spellings parameterized); `StructuralError` with `gates are forbidden on a planning-only stage in build`; `not flow_path.exists()`
  - `test_defensive_rejection_of_degenerate_programmatic_pipeline_step` — construct `PipelineGateStep(name="g", **values)` for `{"script": ""}`, `{}`, `{"script": "", "prompt": "Review"}`, `{"script": "make check", "prompt": "Review"}`, and `{"prompt": 42}`; `_verify_step_from_pipeline("build", 0, step, None, "claude")` raises `StructuralError` with `pipeline gate step must carry exactly one of script/prompt in stage build.gates[0]` (both/absent fail presence validation; empty and integer payloads fail string validation)
  - `test_raw_gates_key_in_extend_body_rejected` — `WorkflowDocument(extend={"harden": WorkflowExtendStage(after=["build"], body={"title": "Harden", "gates": []})})` constructed directly (bypassing workflow parsing); COMPILE with the programmatic workflow; `StructuralError` matching `gates key is forbidden in stage body; use gates in workflow.stages`; `not flow_path.exists()`
  - `test_raw_verify_key_still_forbidden` — base gates replaced with stage-body `verify: make test`; the parse-side assertion `parse_dsl(text)[2].steps[0].body["verify"] == "make test"`; compile raises `StructuralError` with `verify key is forbidden in stage body; use gates in workflow.stages`; `not flow_path.exists()`
  - `test_workflow_ai_gate_never_uses_global_agent` — `WorkflowDocument(stages={"build": WorkflowStage(gates=[WorkflowGateStep(name="wf", prompt="Review")])})` constructed directly; COMPILE with the programmatic workflow and `global_agent="reviewer"`; `StructuralError` with `gates step must carry exactly one of script/agent in workflow.stages.build.gates[0]`; `not flow_path.exists()`
- [x] **Logic tests (edge — from the design's test stack trace)**:
  - `test_empty_pipeline_and_empty_workflow_lists_emit_no_verify` — `gates: []` in both the pipeline stage and the workflow stages entry; `pipeline_doc.body.steps[0].gates is None`; `"verify" not in flow_doc.stages[0].fields`; the YAML stage carries no verify key
  - `test_empty_source_does_not_replace_other_gate_steps` — parameterize: pipeline `gates: []` + workflow `[{name: wf, script: make verify}]`, or pipeline `[{name: base, script: make check}]` + workflow `gates: []`; `[(g.name, g.run) for g in verify.steps]` equals `[("wf", "make verify")]` or `[("base", "make check")]`; prefix 0 or 1 respectively; `isinstance(serialized_verify, list)`
  - `test_skipped_stage_gate_drops_silently` — gated build with body `script: make all` (contradiction resolved by skip) plus `ship: {title: Ship, depends_on: [build]}`; workflow `stages: {build: {skip: true}}`; `[s.id for s in flow_doc.stages] == ["ship"]`; ship has no verify and no dependency on build; the original parsed build retains its gate
  - `test_boundary_never_serialized_both_forms` (extend `tests/pipeline/compiler/test_serialize_flow_verify_slot.py`) — a mixed gate (base fixture + workflow wf/`make verify`), parameterized with no settings and with `gates: {max_iterations: 3}`; `verify.pipeline_step_count == 1`; `verify.workflow_stage_name == "build"`; neither metadata name appears in the emitted text; the no-settings YAML is a list; the settings mapping has only `steps` and `max_failures`
- [x] **Contract-test extensions**: the existing `test_effective_overrides_merged_branch_passes_gates` plumbing test stays green (the merged branch already passes `gates=stg.gates` explicitly)
- [x] **Debugging**: `.venv/bin/python -m pytest tests/pipeline/compiler -x` — fix implementation code until all tests pass (do NOT fix test code)
- [x] **Contract re-verification**: byte-identical gate-free output (golden green); attachment errors (4.10) still precede gates errors (4.11 — single call site after the branch); `PipelineDocument` carries the original body with typed gates, never compiled verify; `global_agent` never backs a workflow AI step (explicit-agent requirement retained); no pipeline gate carries env, an authored timeout, or retry settings; the settings block without effective steps stays inert; the canonical `verify` slot after `assistants` unchanged
- [x] **Lint**: `.venv/bin/python -m ruff check goga/ tests/` + `.venv/bin/python -m ruff format --check goga/pipeline/compiler/compile_flow.py tests/pipeline/compiler/test_compile_flow_gates.py tests/pipeline/compiler/test_serialize_flow_verify_slot.py` — fix formatting, decompose if necessary
- [x] **Completion**: mark checkboxes complete

### Task 6: `run_pipeline` steps 13–15 — resolution before compile (TDD coding)

Move the effective global agent resolution above the compile call and pass
it through. Covers the `run_pipeline` contract changes in
`goga/pipeline/run_pipeline.py` (public signature unchanged).

**Usages relevant to this task:**
- `compile-flow` (`goga/pipeline/compiler/.usages/compile-flow.md`): pass the
  caller-resolved `global_agent` to `compile_flow`; it affects only pipeline
  prompt checks, never standalone workflow AI gates, and preserves check
  ordering/settings.
- `run-flow` (`goga/afm/.usages/run-flow.md`): keep the `run_flow` launch
  contract and secret-safe env layer unchanged; do not move path/port
  resolution into it.
- `project-configuration`
  (`goga/config/.usages/project-configuration.md`): the `pipeline` section
  is optional; the consumer normalizes its absence to `PipelineConfig()`,
  so an absent agent resolves to `None`, and `compile_flow` performs no
  config reads.
- `convention`: the run harness mocks (`mock.patch.object` at the module
  boundary — the existing pattern).

**CRITICAL: `CODEMANIFEST` files — read-only contract definitions. Do NOT modify them. If implementation does not match the contract, fix the implementation — never fix the contract.**

- [x] **Declaration**: declare Task 6 (run coordination global-agent reorder) being executed
- [x] **Contract tests**: extend `tests/pipeline/test_run_pipeline_workflow.py` with `test_run_pipeline_resolves_global_agent_before_compile` (the design's test stack trace; the existing run harness with pipeline `deploy` and port 50321): parameterize on the effective tier — workflow agent `reviewer` and config `coder`; workflow disabled and config `coder`; no workflow and absent pipeline config. Expected to fail at this stage.

Context — steps 13–15 (verbatim from the design):

```
13. workflow_agent = overlay.workflow.agent if overlay.workflow else None
    effective_agent = workflow_agent if workflow_agent is not None
                      else config.pipeline.agent
14. project_name = resolve_project_name()      # never raises
    pipeline_doc, flow_doc = compile_flow(
        pipeline_path, flow_path, workflow=overlay.workflow,
        root_dir=root_dir, project_name=project_name,
        global_agent=effective_agent)
15. apply_stage_env_wrappers(flow_doc.stages, overlay.workflow,
                             effective_agent, flow_path)
    apply_gate_env_wrappers(flow_doc.stages, overlay.workflow, flow_path)
```

- [x] **Code**: `run_pipeline.py` — move the resolution block (verbatim formula, unchanged) to the new step 13 (above `resolve_project_name`); step 14 calls `compile_flow(..., global_agent=effective_agent)`; step 15 unchanged in content (both wrapper applications); steps 16–24 keep their numbers — the step-17 comment reference renumbered to step 13; the module docstring's step enumeration updated
- [x] **REPL checkpoint**: in the REPL (or a scratch `.venv/bin/python -c` run against the mocked harness), observe the reorder: `compile_flow` receives the effective agent keyword before the wrappers run — the mock assertion pins the captured kwargs
- [x] **Interface verification**: `.venv/bin/python -m pytest tests/pipeline/test_run_pipeline_workflow.py -v` — the new test passes
- [x] **Logic tests (from the design's test stack trace)**: `test_run_pipeline_resolves_global_agent_before_compile` — capture the compile and wrapper/config call arguments with the harness mocks; run `run_pipeline("deploy", project_dir, user_dir, 50321, no_workflow=disabled)`; assertions: `exit_code == 0`; the captured compile keyword equals `reviewer`, `coder`, or `None` for the respective fixture; the stage wrapper and the config writer receive that same value, with compile called first (resolution-before-compile ordering)
- [x] **Existing-test update**: `tests/pipeline/test_run_pipeline.py::test_run_pipeline_resolves_user_source_when_only_in_user_dir` — extend the exact compile mock assertion with `global_agent=None`
- [x] **Debugging**: `.venv/bin/python -m pytest tests/pipeline/test_run_pipeline_workflow.py tests/pipeline/test_run_pipeline.py tests/pipeline/test_run_pipeline_hooks.py tests/pipeline/test_run_pipeline_contract.py -x` — fix implementation code until all tests pass (do NOT fix test code)
- [x] **Contract re-verification**: one resolution, four consumption points (the compile feed, the AFM client command, the per-stage wrapper exec fallback, the assistant fallback) — no second resolution anywhere; the `run_pipeline` public signature unchanged; steps 16–24 keep their numbers; no workflow / layer off → `config.pipeline.agent` holds the role (absent section → `None` → pipeline prompt gates fall to AFM's `claude`)
- [x] **Lint**: `.venv/bin/python -m ruff check goga/ tests/` + `.venv/bin/python -m ruff format --check goga/pipeline/run_pipeline.py tests/pipeline/test_run_pipeline_workflow.py tests/pipeline/test_run_pipeline.py` — fix formatting if necessary
- [x] **Completion**: mark checkboxes complete

### Task 7: `apply_gate_env_wrappers` — source-aware boundary delivery (TDD coding)

Rewrite the delivery: boundary-based claim selection with per-stage
prefixes, compiled-index addressing, full preflight before any write, and
the settings-and-boundary-preserving rebuild. Covers the
`apply_gate_env_wrappers` contract changes in
`goga/pipeline/gate_env_wrappers.py`.

**Usages relevant to this task:**
- `gate-env` (the cell's own consumer guide — current): documents exactly
  the recorded ownership, workflow suffix addressing, and the
  direct-construction fallback this task implements.
- `afm`: the bare-`claude` credential exception — the closure re-injects the
  withheld pair beneath authored env (the existing
  `_render_step_closure` discipline, retained).
- `resolve-wrapper-path`
  (`goga/agents/.usages/resolve-wrapper-path.md`): use pure fixed
  composition `/home/goga/bin/<agent>-as-claude.sh`, with no validation,
  normalization, or whitelist.
- `convention`: the DELIVER test harness (`_GATE_WRAPPER_BASE` monkeypatched
  to the absent `tmp_path / "wrappers"`; synthetic credential fixtures;
  `stat.S_IMODE` permission assertions).

**CRITICAL: `CODEMANIFEST` files — read-only contract definitions. Do NOT modify them. If implementation does not match the contract, fix the implementation — never fix the contract.**

- [x] **Declaration**: declare Task 7 (boundary-based gate env delivery) being executed
- [x] **Contract tests**: extend `tests/pipeline/test_gate_env_wrappers_logic.py` (the DELIVER harness: `FlowStage(id=stage_id, name=stage_id, depends_on=None, fields={"verify": gate})`, the matching flow written with `serialize_flow`, shell entries timeout `"1h"` with their stated script as `run`, the matching `WorkflowDocument` built through the parser unless the test deliberately supplies an invalid programmatic model). Expected to fail at this stage.

Context — the source-aware selection and delivery algorithm (verbatim from the design):

```
1. IF workflow is None: return stages
2. claims: stage_id → (workflow_stage, prefix):
   FOR stage IN stages:
     verify = stage.fields.get("verify")
     IF verify is not a FlowVerify: continue          # nothing to address
     prefix = verify.pipeline_step_count
     IF verify.workflow_stage_name is not None:
       wstage = workflow.stages.get(verify.workflow_stage_name)
       IF wstage declares step env: claims[stage.id] = (wstage, prefix)
     ELSE IF prefix == 0:
       legacy: exact-id claim first among env-declaring stages,
               then <name>-<digits> suffix of those stages
     # An unnamed positive prefix contributes no claim.
   IF NOT claims: return stages WITHOUT touching flow_path
3. _validate_env_names(claims)                    # POSIX shape, pre-write
4. Plan all closures before creating directories or files:
     FOR (stage_id, (wstage, prefix)):
       FOR wf_index, step IN enumerate(wstage.gates):
         IF step.env is None: continue
         compiled_index = prefix + wf_index
         require compiled_index to address an in-memory verify step
         compute the owner-only wrapper path for this stage and step
         store both indices, the authored step, and the wrapper path
5. Read flow_path and apply the existing text patch for every planned
   address in memory. A missing serialized target raises ValueError here.
6. Once every claim validates, render and write the 0o700 closures
   (credentials beneath authored env for claude AI steps), then write the
   prepared flow text.
7. Rebuild claimed stages: FOR compiled_index IN wrappers[stage_id]:
     authored = wstage.gates[compiled_index - prefix]
     new FlowVerifyStep(run=wrapper if authored.script else None,
                        command=wrapper if authored.agent else None, …)
   rebuilt FlowVerify carries settings AND pipeline_step_count AND
   workflow_stage_name of the input gate
```

The boundary consumption matches the compiler's recording law: the
workflow check at authored index `i` occupies compiled index
`pipeline_step_count + i`. The existing `_patch_verify_step`,
`_validate_env_names`, `_render_step_closure`, and the wrapper-name helper
are reused (re-addressed by compiled index); pipeline checks keep their
original `run`/`command` — never claimed, never rebuilt.

- [x] **Code**: rewrite `_select_gate_claims` (or its successor) — claims map `stage_id → (workflow_stage, prefix)` per the algorithm above (the recorded name resolves the exact entry — including prefix zero; a positive unnamed prefix contributes no claim; the zero-prefix-no-name legacy lookup retained for direct callers)
- [x] **Code**: restructure the delivery body — validate env names (unchanged); plan every closure (compiled address `prefix + wf_index` preflighted against the in-memory verify steps, wrapper paths computed) BEFORE creating the directory or any file; prepare the entire text patch in memory; only then write the closures and the prepared flow text; the existing serialized-target patcher reused at the planned indices
- [x] **Code**: `_patched_stage` — rebuild per claimed compiled index (authored kind at `compiled_index - pipeline_step_count` of the workflow gates list); the rebuilt `FlowVerify` carries `max_failures`/`review_patience`/`fresh_correction` AND `pipeline_step_count`/`workflow_stage_name` from the input gate; the input objects never mutated
- [x] **REPL checkpoint**: in fresh REPL runs (the delivery spans compiled artifacts and text patching), hand the compiled stages of a mixed gate to `apply_gate_env_wrappers` and observe: the patched YAML text (only the suffix entries), the wrapper file modes (`stat.S_IMODE == 0o700`), and the rebuilt gate fields — before pinning the assertions
- [x] **Interface verification**: `.venv/bin/python -m pytest tests/pipeline/test_gate_env_wrappers_logic.py -v` — the new tests pass
- [x] **Logic tests (from the design's test stack trace; assertions verbatim)**:
  - `test_mixed_gate_env_patches_only_workflow_suffix` — DELIVER build with prefix 1, source `build`, no settings; four identically labeled compiled entries `checks`: pipeline shell `make check`, workflow shell `make lint` without env, workflow shell `make verify` with `{"A": "1"}`, workflow AI claude with prompt `Review` and `{"B": "2"}`; the synthetic captured API value set to the fixture key; assertions: returned entries 0 and 1 are the original objects; entries 2/3 have the new wrapper path in run/command respectively; the fourth retains prompt `Review`; source/prefix survive; serialized entries 0/1 equal their original values, 2/3 point at the wrappers; the script closure contains `export A=1` and `make verify`; the AI closure puts `export ANTHROPIC_API_KEY=<fixture-key>` before `export B=2`; both wrappers and their base directory have mode `0o700`
  - `test_gate_env_missing_target_fails_before_any_write` — DELIVER build with pipeline shell base/`make check` then workflow shells wf1/`make lint` and wf2/`make verify`, both with env `{"A": "1"}`, prefix 1, source `build`; in one variant remove wf2 from the in-memory gate while writing all three serialized entries, in the other keep all three in memory and serialize only the first two; assertions: `pytest.raises(ValueError)` with `"build"` and the addressed index 2 for the model failure, or `"fewer than 3 verify steps"` for the serialized failure; `flow_path.read_bytes() == before`; `not wrapper_dir.exists()` (a failure on the second claim exposes premature writes for the first)
  - `test_pipeline_only_gate_no_env_claim_no_flow_touch` — DELIVER build with only base/`make check`, prefix 1, source `None`; the workflow has `stages.other` with gate wf/`make verify` and env `{"A": "1"}`; `flow_path` absent; assertions: `result is stages`; `not flow_path.exists()`; `not wrapper_dir.exists()`
  - `test_pipeline_only_id_resembling_loop_copy_not_claimed` — DELIVER build with workflow-only wf/`make verify` (prefix 0, source `build`) and build-2 with pipeline-only base/`make check` (prefix 1, source `None`); the workflow declares build/wf env `{"A": "1"}` and has no build-2 entry; assertions: `result[1] is stages[1]`; the YAML build-2 stage is unchanged and its run still equals `"make check"`; exactly one wrapper exists and it is referenced by build only
  - `test_zero_prefix_keeps_legacy_selection_for_direct_callers` — DELIVER directly constructed default-boundary verify gates on `build` and `build-2`, one wf/`make verify` step each; the workflow has only `stages.build` with that gate and env `{"A": "1"}`; assertions: both returned run values are distinct paths under `wrapper_dir` and both appear under their respective YAML stages; each rebuilt gate retains prefix 0 and source `None`
  - `test_rebuilt_gate_preserves_settings_and_boundary` — DELIVER build with base/`make check` and wf/`make verify`, prefix 1, owner `build`, settings `max_failures=3, review_patience=0, fresh_correction=False`; the workflow declares only wf with env `{"A": "1"}`; assertions: the returned settings/metadata equal `(3, 0, False, 1, "build")`; the settings lines compare byte-for-byte before and after; entry 0 unchanged; entry 1 points at the written wrapper
- [x] **Debugging**: `.venv/bin/python -m pytest tests/pipeline/test_gate_env_wrappers_logic.py tests/pipeline/test_stage_env_wrappers_logic.py -x` — fix implementation code until all tests pass (do NOT fix test code)
- [x] **Contract re-verification**: the env-free invariant (no claims → no read, no write, no wrapper directory); secrets and authored env out of logs and errors (stage ids only); both emission forms patch identically; equal labels resolve their own entries (index-based); the workflow-only stage with a lookalike ID resolves exclusively by its recorded owner; existing closure-generation and patch suites stay green
- [x] **Lint**: `.venv/bin/python -m ruff check goga/ tests/` + `.venv/bin/python -m ruff format --check goga/pipeline/gate_env_wrappers.py tests/pipeline/test_gate_env_wrappers_logic.py` — fix formatting, decompose if necessary
- [x] **Completion**: mark checkboxes complete

### Task 8: Integration tests — compile-to-delivery ownership (integration tests)

Cross-cell end-to-end scenarios stitching the compiler output to the
delivery: the recorded boundary selecting claims through a REAL compile
(the design's data flow DF4 through `compile_flow`, not a hand-constructed
gate), and the uniformity invariant across loop copies.

**Usages relevant to this task:**
- `convention`: integration tests extend existing suites (no new files —
  the design's registry); pure chain — no mocks; `tmp_path` fixtures;
  absolute `tmp_path / "pipeline.yml"` / `"flow.yml"`.

**CRITICAL: `CODEMANIFEST` files — read-only contract definitions. Do NOT modify them. If implementation does not match the contract, fix the implementation — never fix the contract.**

- [x] Create no new test file — extend `tests/pipeline/test_gate_env_wrappers_logic.py` with the cross-cell class (the COMPILE+DELIVER chain: `compile_flow` on `tmp_path`, then `apply_gate_env_wrappers` on the compiled stages)
- [x] Test cross-entity interaction — `test_workflow_only_stage_resembling_loop_copy_keeps_own_check` (verbatim from the design): two original stages `build` and `build-2`, both without pipeline gates; the workflow declares `build`/lint with `script: make lint` and `env: {FIXTURE: x}`, and `build-2`/test with `script: make test` (no env); the wrapper base set to the absent fixture directory; COMPILE with that workflow, then call `apply_gate_env_wrappers(flow_doc.stages, workflow, flow_path)`; assertions: the input gates have source names `["build", "build-2"]` and prefixes `[0, 0]`; the rebuilt build step points to the only wrapper under `wrapper_dir`; `result[1] is flow_doc.stages[1]` and serialized build-2/test keeps `run: make test`
- [x] Test cross-entity interaction — the full mixed-gate lifecycle through a real compile: a pipeline stage with a typed pipeline gate + a workflow stage entry with an env-declaring gate step → `compile_flow` → `apply_gate_env_wrappers` → assertions: only the workflow-suffix entry is patched in the YAML (the pipeline entry keeps its `run`), the rebuilt `FlowVerify` preserves settings and the boundary, and the second delivery pass would address the same suffix again (the rebuild preserves the boundary — call delivery twice and observe the same claim)
- [x] Test edge case — loop copies through the full chain: a gated loop-expanded stage (pipeline + workflow gates, workflow env declared) → compile → deliver; every produced id's rebuilt verify points at its wrapper (the same `FlowVerify` mapped to every produced id; the boundary recorded once per base stage)
- [x] Run validation: `.venv/bin/python -m pytest tests/pipeline/test_gate_env_wrappers_logic.py tests/pipeline/test_run_pipeline_workflow.py -v` — all pass
- [x] Lint: `.venv/bin/python -m ruff check tests/` + `.venv/bin/python -m ruff format --check tests/pipeline/test_gate_env_wrappers_logic.py`

### Task 9: Full validation sweep (infrastructure)

Final verification across the whole repository — the plan-level Validation
Commands, run as one gate before completion and before any final local
commit.

**CRITICAL: `CODEMANIFEST` files — read-only contract definitions. Do NOT modify them. If implementation does not match the contract, fix the implementation — never fix the contract.**

- [x] Run the full suite: `.venv/bin/python -m pytest tests/ -x` — all pass (record the actual output; a failure is an implementation blocker) — 8704 passed, 8 skipped, 28 warnings in 84.53s
- [x] Lint the project: `.venv/bin/python -m ruff check goga/ tests/` — zero errors
- [x] Format-check the touched files: `.venv/bin/python -m ruff format --check` over every file created or modified by Tasks 1–8 — clean (17 files already formatted)
- [x] Facade check: `.venv/bin/python -c "from goga.pipeline.compiler import PipelineGateStep, FlowVerify, FlowVerifyStep, compile_flow"` — imports succeed
- [x] Byte-identical guard: `.venv/bin/python -m pytest tests/pipeline/compiler/test_compile_flow_gates.py -k "byte_identical" -v` — green (2 passed)
- [x] `goga lint` — passes (cells: 94, errors: 0)
- [x] Confirm no implementation task edited any `CODEMANIFEST`; the pre-existing materialized diffs in `goga/pipeline/CODEMANIFEST` and `goga/pipeline/compiler/CODEMANIFEST` are expected and must remain unchanged by Tasks 1–9 (do not require an empty raw `git diff` for those paths). Leave the unrelated `Dockerfile` working-tree change as-is (not folded into the gates change) — verified: no commit in 924ec199..HEAD (Tasks 1–9) touched any CODEMANIFEST and the workflow manifest diff is empty; the Dockerfile is absent from the gates change set

---

## Validation Commands

- `python3 -m venv .venv && .venv/bin/pip install -e '.[test]'` (only if no virtualenv exists; the current environment already provides one): prepare the execution environment per the convention
- `.venv/bin/python -m pytest tests/pipeline/compiler -x`: run the compiler cell's suites after Tasks 1–5
- `.venv/bin/python -m pytest tests/pipeline/test_run_pipeline_workflow.py tests/pipeline/test_run_pipeline.py tests/pipeline/test_gate_env_wrappers_logic.py -x`: run the pipeline cell's touched suites after Tasks 6–8
- `.venv/bin/python -m pytest tests/ -x`: run all tests
- `.venv/bin/python -m ruff check goga/ tests/`: lint check (zero errors)
- `.venv/bin/python -m ruff format --check <touched files>`: formatter check on everything this plan touches
- `.venv/bin/python -c "from goga.pipeline.compiler import PipelineGateStep, FlowVerify, FlowVerifyStep, compile_flow"`: facade accessibility
- `goga lint`: CODEMANIFEST/usages consistency

---

## Completion Criteria

- [x] Every contract entity is implemented in the correct `location` (new: `pipeline_gate_step.py`; changed: `phase_step.py`, `stage_step.py`, `parse_dsl.py`, `flow_verify.py`, `compile_flow.py`, `run_pipeline.py`, `gate_env_wrappers.py`)
- [x] Every contract entity is accessible from the facade (`PipelineGateStep` from `goga.pipeline.compiler`, in `__all__`; the changed models keep their existing exports)
- [x] Properties and methods match the declared API (field names, order, types, defaults; the `compile_flow` parameter list with `global_agent`)
- [x] Descriptions are reflected in behavior (the parser grammar, the combined-list assembly with boundary recording, the agent resolution chain, the source-aware delivery, the run-side resolution ordering)
- [x] Contract dependencies are met (compiler imports `WorkflowGateStep`/`WorkflowGates` and the `gates`/`parse-workflow` practices from the workflow cell; pipeline imports `FlowVerify` from the compiler; no cycles; the workflow cell untouched — `goga/pipeline/workflow/CODEMANIFEST` diff is empty)
- [x] Every coding task followed the TDD workflow (contract tests → code → verification → logic tests → debugging → re-verification → lint)
- [x] Every coding task ran its REPL checkpoint (interactive evaluation with hot reload; verified snippets migrated to source files)
- [x] Contract tests and logic tests cover facade, API, and behavior within each coding task; integration tests cover the compile-to-delivery ownership chains
- [x] A gate-free pipeline compiles byte-identically (full-string golden comparison green); the `Dockerfile` working-tree change stays out of the change set
- [x] No package boundary was expanded; no new dependencies; no new test files (the design's registry only)
- [x] No implementation task edited any `CODEMANIFEST` (contracts are read-only); the pre-existing materialized compiler/pipeline manifest diffs remained unchanged by Tasks 1–9
- [x] The Mandatory Rules (R1–R4) were applied in every task; ruff check and the scoped ruff format check were green at every stage and before every local commit; commit messages carry no co-authorship trailers
- [x] All validation commands pass (Task 9 sweep: 8704 passed / 8 skipped, ruff check + format clean, facade importable, golden green, `goga lint` 94/0)
- [x] Every Usages entry is mentioned in at least one task (`convention`, `beautiful_yaml`, `afm`, `gates`, `parse-workflow`, `memory`, `assistants`, `compile-flow`, `parse-dsl`, `serialize-flow`, `run-flow`, `project-configuration`, `resolve-wrapper-path`)