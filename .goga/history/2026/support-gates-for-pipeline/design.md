# Design Document: `support-gates-for-pipeline`

Pipeline-local completion gates with workflow extension. The compiler cell
gains a restricted, typed stage-local gate model (`PipelineGateStep`) parsed
from original pipeline stages; `compile_flow` concatenates pipeline checks
(baseline, first) with effective workflow checks (extension, second) into the
engine `verify` field; `FlowVerify` carries an in-memory source boundary
(`pipeline_step_count`, `workflow_stage_name`) consumed by
`apply_gate_env_wrappers`; `run_pipeline` resolves the effective global agent
once before compilation and passes it as the new scalar `global_agent`
argument used only by pipeline prompt checks.

The design is derived from the CODEMANIFEST diff produced by the
apply-architecture stage (plan: `.goga/history/2026/support-gates-for-pipeline/arch.md`).
It specifies **what** and **how** to implement — no code is written here.

---

## Contract Changes

### Changed CODEMANIFEST Files

- `goga/pipeline/compiler/CODEMANIFEST` — primary modification:
  - Global `Annotations` gates narrative replaced with the current-state
    description (ordered composition of two sources, restricted pipeline
    vocabulary, one-directional translation, compiler-owned defensive model
    checks, byte-identical compatibility). The `pre_completion` prohibition
    paragraph preserved.
  - New entity `PipelineGateStep` (`pipeline_gate_step.py`).
  - `PhaseStep` / `StageStep` declarations extended with
    `gates: list[PipelineGateStep] | None = None`; body-exclusion wording and
    the typed `gates` property added.
  - `parse_dsl`: intro re-scoped (open-ended general fields vs typed
    `assistants`/`gates` grammars); algorithm pass 4b added; the eight
    distinguished gate error conditions added; grammar requirements and four
    gates constraints added.
  - `compile_flow`: signature appends `global_agent: str | None = None`;
    algorithm 4 re-scoped (4.0–4.10 workflow reconstruction; 4.11 outside the
    conditional); loop-copy preservation of typed gates; "Stage gates
    assembly" replaced with the combined-list algorithm (pipeline prefix,
    workflow suffix, agent resolution chain, defensive model checks, settings
    on every nonempty list, boundary recording); requirements and constraints
    replaced with the current-state set.
  - `FlowVerify` extended with `pipeline_step_count: int = 0` and
    `workflow_stage_name: str | None = None`; mixed-suffix length/order
    invariant; in-memory metadata never serialized, preserved on rebuild.
  - `FlowVerifyStep` `command` annotation admits the bare `claude` alias;
    `timeout` description covers the pipeline script default and the
    timeout-free pipeline prompt form.
  - `PipelineDocument.body` / `format` descriptions note typed original stage
    gates; `FlowStage.fields["verify"]` description now keyed on the nonempty
    effective check list.
  - Footer untouched (`Author: Goga`, `CreatedAt: 15/07/26`).
- `goga/pipeline/CODEMANIFEST` — adjacent modification:
  - Header run-settings paragraph replaced: the effective global agent
    resolves once after the workflow overlay and before compilation, feeding
    exactly four consumers (pipeline prompt-gate compilation, the AFM client
    command, the per-stage wrapper exec fallback, the assistant fallback);
    source-specific gate rule (pipeline prompt gates may use it; standalone
    workflow AI gates never); card path performs no global resolution.
  - New source-aware gate-addressing paragraph: only workflow gate steps may
    carry env; `apply_gate_env_wrappers` selects from the workflow suffix via
    the compiler-recorded boundary; secrets stay out of logs and errors.
  - `run_pipeline` algorithm steps 13–15 replaced one-for-one (resolution
    before compile; `compile_flow` called with `global_agent`; both wrapper
    applications); steps 16–24 keep their numbers with the step-13 reference.
  - Requirements updated (four consumption points; source-specific gate rule).
  - `apply_gate_env_wrappers`: boundary-based selection, compiled-index
    addressing, settings-and-boundary-preserving rebuild, index-based
    addressing for equal labels and loop copies.
- `goga/pipeline/workflow/CODEMANIFEST` — byte-identical (verified: empty
  `git diff`).

### New Entities

- `PipelineGateStep(name: str, script: str | None = None, prompt: str | None = None)`
  — `goga/pipeline/compiler/pipeline_gate_step.py`. Data model of one
  pipeline-file stage completion check; pure data, `kw_only=True`, fixed field
  order `name, script, prompt`; exactly one of `script`/`prompt` is not None
  on every parsed instance.

### Changed Entities

- `PhaseStep` — new optional `gates` field (typed pipeline checks, authored
  order, `None` when absent/empty); `gates` excluded from the verbatim body.
- `StageStep` — same as `PhaseStep`; extend-created instances carry
  `gates=None`.
- `parse_dsl` — new pass 4b extracting and validating the stage-body `gates`
  grammar in both body formats through the existing `StructuralError` channel.
- `compile_flow` — new `global_agent` parameter; gates emission (4.11) runs
  with or without a workflow; combined-list assembly with pipeline prefix,
  workflow suffix, agent resolution chain, and boundary recording.
- `FlowVerify` — two new in-memory fields carrying the source boundary.
- `FlowVerifyStep` — description-only change (bare-alias command, pipeline
  timeout forms); the dataclass shape is unchanged.
- `run_pipeline` — global-agent resolution moved before the compile call; the
  resolved value passed into `compile_flow` and retained for the other three
  consumers.
- `apply_gate_env_wrappers` — source-aware claim selection and compiled-index
  addressing over the combined verify list; rebuilt gates preserve settings
  and boundary.

### Deleted Entities

- None.

### Usages and Annotations Changes

- `Usages` directives and `Imports` blocks are unchanged in all three
  manifests (the compiler already imports `WorkflowGateStep`/`WorkflowGates`
  and the `gates` practice; the pipeline cell already imports `FlowVerify`).
- Consumer documentation rewritten by the apply-architecture stage:
  - `goga/pipeline/compiler/.usages/parse-dsl.md` — new "Stage-body completion
    gates" section (both formats, field table, error semantics) and two Errors
    table rows; usage example prints `step.gates`.
  - `goga/pipeline/compiler/.usages/compile-flow.md` — "Gates compilation
    (`verify`)" replaced (effective order, pipeline-authored steps with the
    agent resolution chain and the `global_agent` example, workflow steps and
    retry settings, stage lifecycle and errors).
  - `goga/pipeline/.usages/run-pipeline.md` — "Workflow-global run settings"
    replaced with the four-consumer version and the source-specific fallback
    rules.
  - `goga/pipeline/.usages/gate-env.md` — recorded workflow ownership,
    workflow suffix addressing, and the direct-construction fallback.
  - `goga/pipeline/workflow/.usages/gates.md` — Anti-patterns section
    restated without the obsolete claim that pipeline stage bodies forbid
    gates.
  - `.goga/usages/cooks/afm.md` — `### goga's stance` replaced with the
    seven-bullet current-state stance.

## Applied Fixes

### Fixed CODEMANIFEST Defects

- Design review approved recording the declaring workflow stage for every
  compiled gate with workflow steps. Env delivery uses the recorded name
  for prefix zero as well as mixed gates. This prevents a workflow-only
  stage with an ID such as `build-2` from borrowing env from `build`.
- Design review approved scoping the parser's unvalidated-body rule to
  open-ended fields and making the compiler's raw verify responsibility
  explicit.
- The original Phase 3 validation results:
  - `goga lint` — 94 cells, 0 errors (all annotation references resolve;
    `pipeline_step_count` / `workflow_stage_name` backticks resolve against
    the imported `FlowVerify`).
  - `goga schema` — parses; dependency map unchanged and cycle-free
    (`goga/pipeline/workflow` → `goga/pipeline/compiler` → `goga/pipeline`;
    `global_agent` is a scalar argument, not a reverse dependency).
  - Interface ↔ Type: `PhaseStep.gates` / `StageStep.gates` reference
    `PipelineGateStep` declared in the same manifest; `FlowVerify` boundary
    fields match the `apply_gate_env_wrappers` consumption text in the
    pipeline manifest (which imports `FlowVerify`).
  - Type ↔ Mutation: no new mutations or embeddings.
  - Interface ↔ Interface: `run_pipeline` step 14 calls
    `compile_flow(..., global_agent=...)` exactly as the compiler signature
    declares; the mixed-suffix index law (`pipeline_step_count + i`) is stated
    identically in both manifests.
  - Annotations ↔ Entity: verified by lint.
  - `location` values (`pipeline_gate_step.py`) sit at the cell directory
    level with an extension; Entity/Routine selection follows the
    `WorkflowGateStep` precedent (properties-only data Entity); cell
    granularity unchanged (no new cells).

The gap analysis did produce the expected **implementation gap list** (the
contract describes the target state; the sources do not yet implement it) —
that list is the implementation scope of this design, recorded in
"Additional Instructions for the Implementation Agent".

## Entity Interaction and Data Flow

### Interaction Diagram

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
   |                     stage agent -> global_agent -> claude)   |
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

### Data Flows

**DF1 — Authoring pipeline gates (parse).**
`pipeline-file text` → `parse_dsl` → `_split_segments` / stream load →
per-step extraction (`_extract_phase_step` / `_extract_stage_step`) →
`_extract_step_assistants` (4a) → **`_extract_step_gates` (4b, new)** →
`PipelineGateStep` values → `PhaseStep.gates` / `StageStep.gates`; the
`gates` key is excluded from the verbatim `body`. Output:
`(PipelineHeader, BodyFormat, PhasesBody | StagesBody)`.

**DF2 — Combined compilation.**
`compile_flow(pipeline_path, flow_path, workflow, root_dir, project_name,
global_agent)` → `parse_dsl` → empty-body guard → 4.0 repeat check →
workflow branch (4a1 extend refs → 4a embed → 4pre names → 4skip → 4.5
overrides → 4.6 loops) or workflow-less identity branch → **4.11
`_gates_emission` (new shape, runs in both branches)** → per-final-id
`FlowVerify` map → `_canonical_fields(verify_fields=...)` → `FlowDocument`
→ `serialize_flow` → flow-file bytes. `PipelineDocument` mirrors the
original parsed body (typed gates included, no compiled verify).

**DF3 — Global agent.**
`run_pipeline` → config overlay (pipeline section normalized to the empty
default) → workflow resolution + hook overlay → **step 13: resolve
`effective_agent`** (overlay workflow `agent`, else `config.pipeline.agent`)
→ **step 14: `compile_flow(..., global_agent=effective_agent)`** → step 15
`apply_stage_env_wrappers(..., effective_agent, ...)` → step 17
`write_afm_config(effective_agent, ...)` (client command + assistant
fallback). One resolution, four consumers.

**DF4 — Gate env delivery on the combined list.**
`flow_doc.stages` + `overlay.workflow` + `flow_path` →
`apply_gate_env_wrappers` → claim selection (named source → exact `workflow_stage_name`; positive
prefix without a name → no claim; zero prefix without a name → legacy lookup) →
env-name and compiled-index validation → prepare the targeted text patch
in memory at compiled index `pipeline_step_count + authored workflow index`
→ write sh closures under `/tmp/goga-gate-env` (0o700, credential re-injection
for `claude` AI steps) → write the prepared flow text → rebuilt in-memory
`FlowVerify` (settings and boundary preserved).

### Entity Dependencies

- Cell level (unchanged): `goga/pipeline/workflow` ← `goga/pipeline/compiler`
  ← `goga/pipeline` (Imports direction: compiler imports workflow; pipeline
  imports compiler + workflow). No cycles; `global_agent` is a `str | None`
  value, not a dependency.
- Entity level (new edges only):
  - `parse_dsl` → `PipelineGateStep` (constructs);
  - `PhaseStep` / `StageStep` → `PipelineGateStep` (carry);
  - `compile_flow` → `PipelineGateStep`, `WorkflowGateStep`, `WorkflowGates`,
    `FlowVerify`, `FlowVerifyStep` (consumes);
  - `run_pipeline` → `compile_flow.global_agent` (scalar feed);
  - `apply_gate_env_wrappers` → `FlowVerify.pipeline_step_count` /
    `FlowVerify.workflow_stage_name` (boundary consumption).
- Initialization/design order: workflow cell (unchanged) → compiler
  (`PipelineGateStep` → `PhaseStep`/`StageStep` → `parse_dsl` → `FlowVerify`
  → `compile_flow`) → pipeline cell (`run_pipeline` →
  `apply_gate_env_wrappers`).

## Code Stack Trace

### Trace: `parse_dsl` (pass 4b — new)

#### Chain

1. **Input**: `text` — full pipeline-file text; the stream loader produces
   `(header, parsed_body)`; `_build_body` dispatches per format and calls
   `_extract_phase_step(item)` (PHASES) / `_extract_stage_step(name, value)`
   (STAGES) per step.
2. **Step**: each extractor validates name/title (and `depends_on` for
   STAGES), runs `_extract_step_assistants` (4a) → checkpoint: unchanged
   existing behavior; assistants errors precede gates errors for the same
   step (4a runs first — preserved ordering).
3. **Step (new)**: `_extract_step_gates(stage_name, item)`:
   - `"gates" not in item` → `None`;
   - `item["gates"] == []` → `None` (empty equals absence);
   - present non-list (including `None` from `gates:` / `gates: null`) →
     `StructuralError` at `stage <name>.gates` → checkpoint: the
     key-presence test (`in`) distinguishes an omitted key from an authored
     `null` — matches the contract ("A present value that is not a list,
     including null");
   - per item `i` (zero-based authored index): non-mapping → error at
     `stage <name>.gates[<i>]`; key set ⊄ `{name, script, prompt}` →
     unknown/forbidden-key error listing `name, script, prompt` (`agent`,
     `env`, `timeout`, typos all land here); name missing / non-str / empty /
     whitespace-only → name error; `("script" in entry) == ("prompt" in entry)`
     → exactly-one error; validate the selected key's value separately:
     scalar `script` must be a
     non-empty non-whitespace-only `str`; list `script` must be non-empty
     with every item a non-empty non-whitespace-only `str` (joined with
     `"\n"`); `prompt` must be a non-empty non-whitespace-only `str`; `null`
     payloads rejected → checkpoint: all eight contract conditions
     distinguished; emptiness detected via `str.strip()` for validation only,
     the accepted payload carried verbatim (non-mutating check);
   - builds ordered `PipelineGateStep(name=..., script=..., prompt=...)`
     values → checkpoint: exactly one of `script`/`prompt` is not None by
     construction; field order fixed.
4. **Step**: `_deep_copy_without` receives the existing exclusion set
   extended with `"gates"`. It omits the extracted key and copies the
   open-ended fields verbatim, including raw verify if present. The compiler
   rejects raw verify at canonical assembly.
5. **Output**: `(header, fmt, body)` with typed gates on every original
   step; `PipelineDocument` (built later by `compile_flow`) reflects them
   unchanged.

#### Checkpoint Summary

- 4a-before-4b ordering: passed (existing extractor sequence retained).
- Omitted vs authored-null vs empty-list tristate: passed (presence test +
   empty normalization to `None`).
- Verbatim payload preservation: passed (strip used only for rejection).
- Body exclusion: passed (exclusion sets extended).
- Boolean `assistants.<assistant>.gate` untouched: passed (different
   validation path, `_ASSISTANT_DECLARATION_KEYS` unchanged).

### Trace: `PipelineGateStep` construction

#### Chain

1. **Input**: validated `name: str`, joined `script: str | None`,
   `prompt: str | None` from pass 4b.
2. **Step**: `@dataclass(kw_only=True)` with fixed field order
   `name, script, prompt`; no validation, no defaults beyond `None`
   → checkpoint: mirrors `WorkflowGateStep` structure; separate model — no
   shared base, no import of the workflow cell inside `pipeline_gate_step.py`.
3. **Output**: pure-data instance carried by `PhaseStep`/`StageStep`.

#### Checkpoint Summary

- Model purity and separation from `WorkflowGateStep`: passed.

### Trace: `compile_flow` (gates path)

#### Chain

1. **Input**: `pipeline_path`, `flow_path`, optional `WorkflowDocument`,
   `root_dir`, `project_name`, **`global_agent: str | None = None`** (new;
   caller-resolved — the compiler performs no configuration reads and does
   not resolve this tier again).
2. **Step**: `parse_dsl` → `(header, fmt, body)`; empty-body guard; 4.0
   repeat correspondence → checkpoint: unchanged.
3. **Step**: workflow branch (`workflow is not None`):
   `_reconstruct_body` → extend refs → embed extend-stages (constructed
   `PhaseStep`/`StageStep` carry `gates=None` by default → checkpoint:
   extend-stages never inherit pipeline gates) → stage-name validation →
   skip removal (skipped stages' gates drop silently with the stage →
   checkpoint: no compatibility error for skipped stages) →
   `_effective_overrides` (stages-block `gates` passed explicitly; the
   extend-seeded virtual override carries `None` → checkpoint: a stage with
   BOTH an extend-entry and a stages-block entry keeps its workflow gate) →
   `_apply_per_stage_overrides` → `_expand_loops` — `_make_expanded_copy`
   now passes `gates=copy.deepcopy(step.gates)` in both formats
   → checkpoint: count-1 stages pass the original object through (gates
   retained trivially); count-N copies each carry a deep copy; the first
   produced id (`NAME-1`) is a copy that retains the source list.
4. **Step (restructured)**: `_reconstruct_body` returns the working steps,
   notes, memory emission, collaboration emission, **and exposes `effective`
   + `expanded_ids`**; the workflow-less branch keeps the identity id map.
   After the branch, **one** `_gates_emission(workflow, effective,
   reconstructed, expanded_ids, global_agent)` call runs for both branches
   (workflow-less: `effective = {}`, settings `None`)
   → checkpoint: step 4.11 now runs with or without a workflow; attachment
   errors (4.10, inside `_reconstruct_body`) still precede gates errors.
5. **Step**: `_gates_emission` per surviving base stage:
   - `pipeline_gates = first_produced_step.gates or []`;
     `wf_gates = effective[base].gates or []`;
   - `combined = pipeline_gates + wf_gates`; empty → no entry (list absence);
   - nonempty → `_reject_gate_body(base, first_produced_body)` — script body
     or translated agents exactly `["planning"]` (both role spellings) →
     strict error naming the base stage → checkpoint: source-neutral check
     over the combined list (a pipeline-only gate on a script stage fails
     with `workflow=None` too);
   - pipeline prefix conversion `_verify_step_from_pipeline(base, i, step,
     stage_agent, global_agent)` per pipeline step: require exactly one
     non-None payload, then require that payload to be a string with a
     non-whitespace character. `script` → `FlowVerifyStep(name, run=script,
     timeout="1h")`; `prompt` → select the first non-None value from
     `stage_agent`, `global_agent`, and `"claude"`. The stage value comes
     from the effective override. Compose `claude` as the bare alias and
     every other value as
     `/home/goga/bin/<agent>-as-claude.sh`; `FlowVerifyStep(name,
     command=..., prompt=..., timeout=None)`
     → checkpoint: no pipeline gate carries env, an authored timeout, or
     retry settings; command composition rule identical to the workflow
     converter;
   - workflow suffix conversion `_verify_step_from_authored(base, i, step)`
     — existing guards (script/agent exclusivity, prompt-on-script binding)
     and translation (authored timeout verbatim; shell default `"1h"`; AI no
     default; env silently dropped from emission)
     → checkpoint: `global_agent` never backs a workflow AI step;
   - `FlowVerify(steps=pipeline_steps + wf_steps, settings…,
     pipeline_step_count=len(pipeline_steps),
     workflow_stage_name=base if wf_steps else None)`
     → checkpoint: pipeline-only → count == full length, name `None`;
     workflow-only → count 0, name = base stage id; mixed → count = prefix
     length, name = base stage id. The mapper supplies one value to every
     produced id; canonical assembly deep-copies that value per stage.
6. **Step**: `_canonical_fields(..., verify_fields=verify_by_id.get(name))`
   → `_assemble_verify` places the gate in the canonical `verify` slot after
   `assistants`; `_reject_authoring_output_keys` still rejects a raw
   unextracted `gates` key and raw `verify` in any working body (an extend
   body or a programmatic step body) → checkpoint: the defensive
   authoring-key guard is retained; parsed original bodies no longer carry
   the raw key (extracted at parse).
7. **Step**: `FlowDocument` assembly; `PipelineDocument(header, fmt, body)`
   with the ORIGINAL body → checkpoint: compiled values never leak into
   `PipelineDocument`.
8. **Step**: `serialize_flow(doc)` — `_verify_repr` picks
   `steps`/`max_failures`/`review_patience`/`fresh_correction` explicitly;
   the boundary fields are never read → checkpoint: the source boundary
   cannot reach the emitted YAML in either emission form.
9. **Output**: `(PipelineDocument, FlowDocument)`; flow-file written to
   `flow_path`. Gate-free inputs produce byte-identical output (no new key
   anywhere; `gates: []` on a stage parses to `None` and emits nothing).

#### Checkpoint Summary

- Signature/parameter threading: passed (`global_agent` consumed only by the
  pipeline prompt converter).
- 4.11 unconditional execution: passed (single call site after the branch).
- Concatenation semantics: passed (no name-keyed merge; duplicates
  independent).
- Boundary recording and non-serialization: passed (serializer picks fields
  explicitly).
- Byte-identical compatibility: passed (absent/empty gates are absence at
  every stage of the chain).
- Workflow-only behavior: prefix zero and the exact source name preserve
  existing serialization while allowing env selection to use the recorded
  owner. The default unnamed boundary remains available to direct callers.

### Trace: `run_pipeline` (steps 13–15)

#### Chain

1. **Input**: run invocation with resolved pipeline path, effective config,
   workflow decision + hook overlay (`overlay.workflow: WorkflowDocument |
   None`).
2. **Step (13, new order)**: `workflow_agent = overlay.workflow.agent if
   overlay.workflow is not None else None`;
   `effective_agent = workflow_agent if workflow_agent is not None else
   config.pipeline.agent` (the pipeline section already normalized to the
   empty default — `agent=None`) → checkpoint: one resolution after the
   overlay, before compilation; identical formula to the previous step 14
   (behavior of the value itself unchanged).
3. **Step (14)**: `project_name = resolve_project_name()` (never raises);
   `compile_flow(pipeline_path, flow_path, workflow=overlay.workflow,
   root_dir=str(Path.cwd().resolve()), project_name=project_name,
   global_agent=effective_agent)` → checkpoint: structural errors propagate
   unchanged; the documents tuple received.
4. **Step (15)**: `apply_stage_env_wrappers(flow_doc.stages,
   overlay.workflow, effective_agent, flow_path)` then
   `apply_gate_env_wrappers(flow_doc.stages, overlay.workflow, flow_path)`
   → checkpoint: both keep the no-file-touch behavior with no applicable env
   declarations; ordering (stage wrappers before gate wrappers) unchanged.
5. **Step (17, renumbered reference)**: `write_afm_config(effective_agent,
   flow_doc, overlay.workflow, pipeline_doc)` — the client command and the
   assistant fallback consume the same value → checkpoint: exactly four
   consumption points of the one resolved value (compile, client command,
   wrapper exec fallback, assistant fallback); no second resolution anywhere.

#### Checkpoint Summary

- Resolution-before-compile: passed (the compiler receives the tier it must
  not re-resolve).
- Consumer set: passed (4 points; previously 3 — the compile feed is the
  new one).
- Public signature of `run_pipeline`: unchanged.

### Trace: `apply_gate_env_wrappers` (source-aware delivery)

#### Chain

1. **Input**: `stages` (compiled `FlowStage` list carrying `FlowVerify`
   gates with the boundary), `workflow: WorkflowDocument | None`,
   `flow_path`. `workflow is None` → unchanged early return.
2. **Step (1, selection)**: iterate compiled stages; only a stage whose
   `fields["verify"]` is a `FlowVerify` participates:
   - if `workflow_stage_name` is present, use only its exact entry in
     `workflow.stages`, including gates with prefix zero. A stage named
     `build-2` cannot use another stage's env simply because its ID resembles
     a loop copy;
   - positive prefix with no owner → pipeline-only gate, no claim;
   - zero prefix with no owner → legacy resolution (exact id across
     env-declaring workflow stages first, then `<name>-<digits>` suffix),
     retained for direct callers constructing `FlowVerify` without metadata;
   - a workflow stage claims only when its gates carry at least one
     non-`None` step env map.
   With no claims → return the input list without reading or writing
   `flow_path` (env-free invariant) → checkpoint: pipeline-only gates
   introduce no wrapper files and touch no flow bytes.
3. **Step (2)**: `_validate_env_names(claims)` checks the POSIX shape of
   every claimed env key. Resolve each authored workflow index to
   `pipeline_step_count + authored_index` and require a corresponding
   in-memory verify step. Compute all wrapper paths without creating their
   directory. A missing target raises `ValueError` before any file write.
4. **Step (3)**: read the flow once and apply `_patch_verify_step` to its
   text in memory for every planned address. The existing patcher checks
   each serialized target, consumes block scalar continuations, and uses
   entry indentation for both verify forms. A missing serialized target
   raises `ValueError` before any file write.
5. **Step (4)**: after all addresses resolve, write one owner-only sh closure
   per planned step and write the prepared flow text. Render the payload
   from the authored workflow index, with captured credentials beneath the
   authored env for a `claude` AI step. Pipeline entries and all unclaimed
   bytes remain intact.
6. **Step (5)**: `_patched_stage` — rebuilt `FlowVerifyStep` per claimed
   compiled index (authored kind looked up at `compiled_index -
   pipeline_step_count` of the workflow gates list); the rebuilt
   `FlowVerify` carries `max_failures`/`review_patience`/`fresh_correction`
   AND `pipeline_step_count`/`workflow_stage_name` from the input gate
   → checkpoint: equal labels resolve their own entries (index-based);
   settings and boundary survive the rebuild; the input objects are never
   mutated.

#### Checkpoint Summary

- Boundary consumption matches the compiler's recording law: passed
  (workflow check at authored index i occupies compiled index
  `pipeline_step_count + i`).
- Pipeline checks keep their original `run`/`command`: passed (never
  claimed, never rebuilt).
- Secrets/authored env out of logs and errors: passed (existing logging
  discipline retained — only stage ids are logged).

## Algorithm Design

### `PipelineGateStep`

**Responsibility**: pure data model of one pipeline-file stage completion
check — the restricted `name` + (`script` xor `prompt`) vocabulary.

**Algorithm**: none (pure data). `@dataclass(kw_only=True)`, fields `name`
(required), `script=None`, `prompt=None`, fixed order. Docstring documents
the parse-time guarantees.

**Errors**: none (raised nowhere; `parse_dsl` owns the grammar).

**Edge Cases**:
- A programmatic instance violating exactly-one-of is not rejected here —
  `compile_flow`'s defensive model check rejects it before emission.

### `parse_dsl` — pass 4b (gate extraction)

**Responsibility**: extract and validate the stage-body `gates` list of every
original stage in both body formats.

**Algorithm:**
```
1. _extract_step_gates(stage, item):
   IF "gates" not in item:
     → gates = None
   ELSE IF item["gates"] == [] (a list, empty):
     → gates = None                      # empty equals absence
   ELSE IF item["gates"] is not a list (incl. null / scalar / map):
     → StructuralError at stage <name>.gates
   ELSE:
     FOR i, entry in enumerate(item["gates"]):
       IF entry is not a mapping:
         → StructuralError at stage <name>.gates[<i>]
       IF set(entry) ⊄ {name, script, prompt}:
         → StructuralError at stage <name>.gates[<i>]
           (message lists valid keys: name, script, prompt)
       IF "name" missing OR not a str OR empty OR whitespace-only:
         → StructuralError at stage <name>.gates[<i>]
       IF (script present) == (prompt present):        # both or neither
         → StructuralError at stage <name>.gates[<i>]
       IF script selected:
         IF script is a str:
           IF empty OR whitespace-only:
             → StructuralError at stage <name>.gates[<i>]
           script_value = script                # verbatim
         ELSE IF script is a list:
           IF empty OR any item not a str / empty / whitespace-only:
             → StructuralError at stage <name>.gates[<i>]
           script_value = "\n".join(items)      # authored order
         ELSE:
           → StructuralError for invalid script at stage <name>.gates[<i>]
       ELSE (prompt selected):
         IF not a str OR empty OR whitespace-only:
           → StructuralError at stage <name>.gates[<i>]
         prompt_value = prompt                  # verbatim
       → PipelineGateStep(name=…, script=script_value, prompt=prompt_value)
2. Add "gates" to _PHASE_STEP_KEYS and _STAGE_STEP_KEYS       # body exclusion
3. Call from _extract_phase_step and _extract_stage_step
   immediately after _extract_step_assistants
```

**Proposed canonical messages** (wording is implementation freedom; the
path and the distinguished condition are contractual):
- `non-list gates in stage {name}.gates`
- `non-mapping gate step in stage {name}.gates[{i}]`
- `unknown key in stage {name}.gates[{i}]: {key}; valid keys: name, script, prompt`
- `invalid gate name in stage {name}.gates[{i}]`
- `gate step must carry exactly one of script/prompt in stage {name}.gates[{i}]`
- `invalid script in stage {name}.gates[{i}]` for a scalar or wrong type
- `invalid script list in stage {name}.gates[{i}]` for an invalid list
- `invalid prompt in stage {name}.gates[{i}]`

**Errors:** all through the existing `StructuralError` channel; list-level
at `stage <name>.gates`, item-level at `stage <name>.gates[<i>]`.

**Edge Cases**:
- `gates:` / `gates: null` → present-null → non-list error (not silence).
- `gates: []` → `None` (no output-side effect anywhere).
- Multi-line block-literal script → a single `str` payload, carried
  verbatim; list-form scripts join with `\n` in authored order.
- Whitespace-only payloads rejected; accepted payloads never stripped.
- A `gates` key reaching an extend body or a programmatic step body is NOT
  extracted here (only original parsed stages are) — the compiler's
  authoring-key guard rejects it.

### `compile_flow` — gates emission (4.11) and assembly

**Responsibility**: compose the ordered effective check list per surviving
base stage, translate it into `FlowVerify`, and record the source boundary.

**Algorithm:**
```
compile_flow(…, global_agent=None):
1. parse_dsl → header, fmt, body            # typed gates on original steps
2. empty-body guard; 4.0 repeat check
3. IF workflow is not None:
     reconstructed, notes, memory, collaboration,
       effective, expanded_ids = _reconstruct_body(fmt, body, workflow)
   ELSE:
     reconstructed = list(body.steps); notes = {}; memory = empty
     effective = {}; expanded_ids = {step.name: [step.name] for step …}
     collaboration = _collaboration_emission(None, {}, …)
4. verify_by_id = _gates_emission(
        workflow, effective, reconstructed, expanded_ids, global_agent)
5. FlowStage assembly (unchanged; verify_fields=verify_by_id.get(step.name))
6. FlowDocument + PipelineDocument(original body); serialize; write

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
      # "script" in body → error; translated agents == ["planning"] → error
    stage_agent = wf.agent if wf else None         # includes extend-entry agent
    pipeline_steps = [
      _verify_step_from_pipeline(base_name, i, g, stage_agent, global_agent)
      FOR i, g IN enumerate(pipeline_gates) ]
    wf_steps = [ _verify_step_from_authored(base_name, i, g)
                 FOR i, g IN enumerate(wf_gates) ]
    verify = FlowVerify(
      steps = pipeline_steps + wf_steps,
      **settings_translation(settings),            # None ⇒ list form
      pipeline_step_count = len(pipeline_steps),
      workflow_stage_name = base_name IF wf_steps ELSE None )
    FOR produced_id IN produced_ids: verify_by_id[produced_id] = verify

_verify_step_from_pipeline(stage_name, index, step, stage_agent, global_agent):
  IF (step.script is None) == (step.prompt is None):
    → StructuralError (see message below)
  payload = step.script IF step.script is not None ELSE step.prompt
  IF payload is not a str OR payload.strip() is empty:
    → StructuralError (see message below)
  IF step.script is not None:
    → FlowVerifyStep(name=step.name, run=step.script, timeout="1h")
  agent = first value that is not None in (stage_agent, global_agent, "claude")
  command = "claude" IF agent == "claude"
            ELSE "/home/goga/bin/{agent}-as-claude.sh"
  → FlowVerifyStep(name=step.name, command=command,
                   prompt=step.prompt, timeout=None)
```

**Proposed canonical messages**:
- script stage: `gates are forbidden on a script stage in {base_name}`
- planning-only: `gates are forbidden on a planning-only stage in {base_name}`
- defensive pipeline step:
  `pipeline gate step must carry exactly one of script/prompt in stage {base_name}.gates[{index}]`

The source-neutral site (bare `{base_name}` instead of
`workflow.stages.{base_name}`) follows from the combined-list check: a
pipeline-only gate must be nameable the same way. Two existing test
expectations in `test_compile_flow_gates.py` are updated accordingly.

**Errors:** `StructuralError` for authoring/defect conditions (propagated
unchanged to the caller); `TypeError` internal invariants stay as-is.

**Edge Cases**:
- Workflow-less compile with pipeline gates: effective is empty — prompt
  gates resolve `global_agent` then bare `claude`; settings stay `None`
  (list form).
- Empty pipeline list + non-empty workflow list → workflow-only gate
  (prefix 0, exact workflow owner) — the serialized shape is identical.
- Non-empty pipeline list + empty workflow list → pipeline-only gate
  (prefix = full length, name `None`).
- Duplicate names within or across sources → independent entries.
- Loop copies → the same `FlowVerify` object mapped to every produced id.
- Skipped stage → removed before 4.11; no gate, no compatibility error.
- Extend-stage → `gates=None` on the embedded step; its workflow gates come
  from `effective[own name]`; it never inherits another stage's pipeline
  gates.
- `global_agent="claude"` → bare alias (not a wrapper path).

### `FlowVerify` — source boundary

**Responsibility**: carry the compiled gate plus in-memory metadata locating
the workflow suffix.

**Algorithm:**
```
Fields (fixed order): steps, max_failures=None, review_patience=None,
                      fresh_correction=None,
                      pipeline_step_count=0, workflow_stage_name=None
Invariants:
- pipeline-only gate: pipeline_step_count == len(steps), name None
- workflow-only compiled gate: pipeline_step_count == 0, name = base stage
- gate with a named workflow owner: workflow check at authored index i
  occupies compiled index pipeline_step_count + i; the suffix length
  equals the owning workflow stage's checks length
- direct constructor defaults: pipeline_step_count == 0, name None
```

**Errors:** none (pure data).

**Edge Cases**:
- Direct construction without the new fields (tests, tools) → defaults
  retain the legacy lookup path.
- The boundary never influences settings, key order, or the list/container
  form — those remain a function of the authored settings alone.
- `serialize_flow._verify_repr` never reads the boundary → never emitted.

### `run_pipeline` — steps 13–15

**Responsibility**: resolve the effective global agent once, feed
compilation and the three run-side consumers.

**Algorithm:**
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

**Errors:** unchanged (`StructuralError` propagation; wrapper `ValueError`
channels).

**Edge Cases**:
- No workflow / layer off → `config.pipeline.agent` holds the role (absent
  section → `None` → pipeline prompt gates fall to AFM's `claude`).
- Steps 16–24 keep their numbers; internal references to the global-agent
  resolution now point at step 13.

### `apply_gate_env_wrappers` — source-aware delivery

**Responsibility**: deliver workflow gate-step env on the combined list by
addressing the workflow suffix through the compiler-recorded boundary.

**Algorithm:**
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

**Errors:** `ValueError` — illegal env key (pre-write), claimed entry with
no compiled target at its addressed index, stage block without a verify
section (existing channels).

**Edge Cases**:
- Mixed gate with duplicate labels → index-based addressing keeps every
  entry distinct.
- A pipeline-only ID resembling a loop copy contributes no claim. A
  workflow-only gate with such an ID resolves exclusively by its recorded
  owner and can contribute a claim only for that owner's env instructions.
- Both emission forms (list / settings container) patch identically —
  entry indent read from the serialized text.
- Rebuilt gates preserve settings and boundary — a second delivery pass
  would address the same suffix again.

## Cross-cutting Concerns

- **Error handling**: two strict channels, unchanged. Authoring-time defects
  (parser + compiler defensive checks) raise `StructuralError`
  (`parse_dsl.py`) with path-shaped messages (`stage <name>.gates[<i>]`);
  delivery-time defects raise `ValueError` (`gate_env_wrappers.py`) naming
  the stage, step, and key. No retries, no recovery, no silent coercion.
  The compiler never works around a contract error — it fails before
  emission.
- **Logging**: `logger.info("compile_flow: %s → %s", …)` and
  `logger.info("wrote gate env wrappers", extra={"stages": sorted(…)})` —
  paths and stage ids only. Env values, credential values, and authored
  payloads are never logged or included in error text. `run_pipeline`
  logs the composition at `debug` (stage ids, provenance) as today.
- **Validation**: three scoped layers — (1) parse-time authored grammar
  (`parse_dsl` pass 4b: the full vocabulary/type/non-emptiness rules);
  (2) compile-time defensive model checks (`compile_flow`: exactly-one-
  nonempty on programmatic pipeline steps, the workflow step guards,
  script/planning-only stage exclusions over the combined list, raw-key
  rejection); (3) delivery-time env-name validation (POSIX shape, before
  any write), followed by preflight of the in-memory and serialized target
  for every claim. General stage-body fields stay open-ended.
- **Caching**: none (pure transformation per compile; closures are written
  fresh per run under the container-local temp base).
- **Concurrency**: single-threaded compile and delivery; wrapper files are
  owner-only (`0o700`) and uniquely named per stage/index/label; no shared
  mutable state crosses the cell boundary. Canonical assembly deep-copies the
  gate for each final stage, and delivery rebuilds from those copies.

## Usages Analysis

### `convention` (compiler + pipeline local Usages)
- **What it provides**: mandatory Python conventions — relative intra-package
  imports, `dataclasses` with `kw_only=True`, empty defaults, logging
  discipline, test layout.
- **Where used**: `PipelineGateStep` (dataclass rules), `parse_dsl` pass 4b
  (error message style), `compile_flow` restructuring, facade export.
- **Why chosen**: project-wide mandatory practice for every code change.
- **How exactly**: new modules use `from .pipeline_gate_step import
  PipelineGateStep`; dataclass fields `kw_only=True`; messages follow the
  existing `f"… in stage {name}…"` shape.

### `beautiful_yaml`
- **What it provides**: serializer parameters and the custom
  `SafeDumper`-derived flow style.
- **Where used**: `serialize_flow` — unchanged by this design (the boundary
  is invisible to it).
- **Why chosen**: guarantees the byte-identical gate-free output and the
  fixed verify key order.
- **How exactly**: no changes; `_verify_repr` keeps picking engine fields
  explicitly.

### `afm`
- **What it provides**: the verified AFM engine contract — the emitted
  `verify` schema (steps/name/run/command/timeout/prompt +
  max_failures/review_patience/fresh_correction container), retry/fail-fast/
  verdict/waiver/credential semantics, the bare-`claude` verifier credential
  exception, older-engine load rejection.
- **Where used**: compiler gates emission, `FlowVerifyStep` translation,
  `run_pipeline` credential carriage, gate env closures.
- **Why chosen**: the engine is the authority for everything emitted; goga
  performs no engine-interplay validation and no gate execution.
- **How exactly**: emit only engine fields; the withheld credential pair is
  re-injected only in a `claude` AI step's closure beneath authored env.
  The engine's verify forms and execution rules follow the
  [AFM stage verification documentation](https://akopichin.github.io/afm/verify/).

### Imported Usages
- `gates` from `goga/pipeline/workflow` — the workflow authoring vocabulary
  consumed by the compiler (grammar, explicit-agent rule, timeout rules, env
  behavior, retry settings). Path:
  `goga/pipeline/workflow/.usages/gates.md`. Traceable cross-cell link: the
  compiler's workflow-step conversion and the anti-pattern restatement.
- `parse-workflow` from `goga/pipeline/workflow` — parse-time guarantees the
  compiler relies on defensively (script/agent exclusivity, prompt binding,
  `gates` rejection in extend entries). Path:
  `goga/pipeline/workflow/.usages/parse-workflow.md`.
- `memory`, `assistants` from `goga/pipeline/workflow` — unchanged consumers
  (memory emission, collaboration assembly); no gates interaction beyond
  ordering (4.10 before 4.11).
- `compile-flow`, `parse-dsl`, `serialize-flow` from
  `goga/pipeline/compiler` — consumer guides for the pipeline cell; already
  rewritten to the current-state contract by the apply-architecture stage.
- `run-flow` from `goga/afm`, `project-configuration` from `goga/config`,
  `resolve-wrapper-path` from `goga/agents` — unchanged feeds used by the
  run path this design touches only at the global-agent ordering.

## `.usages/` Update

### Cell: `goga/pipeline/compiler`

#### Existing Files — Consistency
- **`parse-dsl`** → `goga/pipeline/compiler/.usages/parse-dsl.md`
  - Status: current (rewritten by apply-architecture: "Stage-body completion
    gates" section, field table, error semantics, Errors-table rows,
    `step.gates` in the example).
  - Additions needed: none.
  - Updates needed: none (keep it parser-focused — gate composition stays
    out of this file by design).
- **`compile-flow`** → `goga/pipeline/compiler/.usages/compile-flow.md`
  - Status: current (effective order, pipeline steps with the agent chain
    and the `global_agent` example, workflow steps and the retry-settings
    table, lifecycle and errors).
  - Additions needed: none. Updates needed: none.

### Cell: `goga/pipeline`

#### Existing Files — Consistency
- **`run-pipeline`** → `goga/pipeline/.usages/run-pipeline.md` — current
  (four global-agent consumers, pipeline-prompt fallback vs standalone
  workflow strictness, ambient globals, pipeline-gate env prohibition).
- **`gate-env`** → `goga/pipeline/.usages/gate-env.md` — updated during
  design review to describe exact workflow ownership and workflow suffix
  addressing, including the fallback for legacy direct construction.
- Additions needed: none. Updates needed: none. No new files — the changes
  stay inside the existing functional domains (per the one-domain-per-file
  rule).

### Cell: `goga/pipeline/workflow`

#### Existing Files — Consistency
- **`gates`** → `goga/pipeline/workflow/.usages/gates.md` — current
  (anti-pattern section no longer claims pipeline stage bodies forbid
  gates; grammar sections untouched). No pipeline grammar added (correct —
  this is workflow-specific authoring documentation).

### Project practice
- `.goga/usages/cooks/afm.md` — current (`### goga's stance` seven bullets);
  engine-owned semantics elsewhere untouched. No further changes.

## Test Stack Trace

### General Setup

All compiler tests use absolute `tmp_path / "pipeline.yml"` and
`tmp_path / "flow.yml"`. Unless a case overrides it, write this pipeline
fixture with a map body:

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
For PARSE cases pass the text directly to `parse_dsl`. For COMPILE cases
call `compile_flow(pipeline_path, flow_path, workflow=workflow_doc)`,
where `workflow_doc` is `None` unless stated, or the result of calling
`parse_workflow` on the specified workflow YAML. Read `verify` through
the matching `FlowStage.fields` and check serialized step values through
`yaml.safe_load(flow_path.read_text())`. Use byte assertions only where
serialization or byte preservation is under test.

For DELIVER cases make `FlowStage(id=stage_id, name=stage_id,
depends_on=None, fields={"verify": gate})`, write the matching flow with
`serialize_flow`, and patch `_GATE_WRAPPER_BASE` to the initially absent
`tmp_path / "wrappers"` (called `wrapper_dir` below). Give shell entries
timeout `"1h"` and their stated script as `run`. Build the matching
`WorkflowDocument` through the parser unless the test deliberately
supplies an invalid programmatic model. Set credential fixtures only to
synthetic values and assert file permissions with `stat.S_IMODE`.

### Source File Registry

Files under test (new behavior in bold):

- `goga/pipeline/compiler/`**`pipeline_gate_step.py`** (new),
  **`phase_step.py`**, **`stage_step.py`**, **`parse_dsl.py`**,
  **`compile_flow.py`**, **`flow_verify.py`**, `flow_verify_step.py`,
  `serialize_flow.py`, `__init__.py` (facade export)
- `goga/pipeline/`**`run_pipeline.py`**, **`gate_env_wrappers.py`**
- Unchanged but exercised: `goga/pipeline/workflow/*`,
  `goga/pipeline/stage_env_wrappers.py`, `goga/pipeline/afm_config.py`

Test files to extend (existing suites, no new files):

- `tests/pipeline/compiler/test_parse_dsl.py`
- `tests/pipeline/compiler/test_data_models.py`
- `tests/pipeline/compiler/test_compile_flow_gates.py`
- `tests/pipeline/compiler/test_flow_verify_contract.py`
- `tests/pipeline/compiler/test_serialize_flow_verify_slot.py`
- `tests/pipeline/test_gate_env_wrappers_logic.py`
- `tests/pipeline/test_run_pipeline_workflow.py`
- `tests/pipeline/test_run_pipeline.py`

---

### Positive Tests

#### `test_stage_gates_parse_into_typed_steps_both_formats`

**Setup**: Use each fixture body format with gates `[{name: tests, script: pytest -q}, {name: review, prompt: Review the change.}]`.

**Input**: PARSE each fixture.

**Trace**: The stream loads two documents; name/title (and map depends_on) validate; pass 4a returns None; pass 4b constructs two typed steps; the parser copies the remaining body.

**Assertions**: `fmt is BodyFormat.PHASES` or `BodyFormat.STAGES` respectively; `step.gates == [PipelineGateStep(name="tests", script="pytest -q"), PipelineGateStep(name="review", prompt="Review the change.")]`; `"gates" not in step.body`.

**Sufficiency**: Pins grammar parity, typed fields, authored order, and extraction in both formats.

#### `test_list_script_joins_with_newlines`

**Setup**: Replace the base gate with `{name: checks, script: [pytest tests/pipeline, ruff check .]}`.

**Input**: PARSE the map fixture.

**Trace**: Pass 4b validates both strings and joins them in list order.

**Assertions**: `step.gates == [PipelineGateStep(name="checks", script="pytest tests/pipeline\nruff check .")]`.

**Sufficiency**: Detects dropped, reordered, or space-joined script lines.

#### `test_empty_gates_list_parses_to_none`

**Setup**: Replace the build gates with `[]` in each format.

**Input**: PARSE each fixture.

**Trace**: The key is present, the value is an empty list, and extraction removes the raw key and returns None.

**Assertions**: `step.gates is None`; `"gates" not in step.body`.

**Sufficiency**: Pins the normalization required for both formats.

#### `test_pipeline_only_gates_compile_verify_in_order`

**Setup**: Use map gates `[{name: tests, script: pytest -q}, {name: review, prompt: Review the change.}]`.

**Input**: COMPILE with `workflow=None, global_agent=None`.

**Trace**: Parse yields two typed gates. The identity map supplies build to 4.11; compatibility passes; converters produce shell then bare-claude AI steps; the serializer selects the list form.

**Assertions**: `verify.steps == [FlowVerifyStep(name="tests", run="pytest -q", timeout="1h"), FlowVerifyStep(name="review", command="claude", prompt="Review the change.")]`. YAML verify equals `[{"name": "tests", "run": "pytest -q", "timeout": "1h"}, {"name": "review", "command": "claude", "prompt": "Review the change."}]`; the returned original step retains both typed source gates and carries no verify field.

**Sufficiency**: Exercises the core workflow-less pipeline compilation path.

#### `test_combined_gates_pipeline_first_workflow_second`

**Setup**: Use the base fixture and workflow `stages: {build: {gates: [{name: wf, script: make verify}]}}`.

**Input**: COMPILE with the parsed workflow.

**Trace**: Reconstruction retains the pipeline step; the effective override supplies wf; 4.11 concatenates and converts both; serialization omits provenance.

**Assertions**: `[(g.name, g.run) for g in verify.steps] == [("base", "make check"), ("wf", "make verify")]`; prefix 1 and source name `"build"`; YAML verify contains only the two engine step mappings.

**Sufficiency**: Detects order reversal, missing provenance, and emitted metadata.

#### `test_duplicate_names_remain_independent`

**Setup**: Rename the base gate to `checks`; add workflow `stages: {build: {gates: [{name: checks, script: make verify}, {name: checks, script: make lint}]}}`.

**Input**: COMPILE with the parsed workflow.

**Trace**: Three source entries arrive at 4.11; concatenation and conversion preserve all positions.

**Assertions**: `[(g.name, g.run) for g in verify.steps] == [("checks", "make check"), ("checks", "make verify"), ("checks", "make lint")]`; prefix 1.

**Sufficiency**: Detects deduplication across and within sources.

#### `test_pipeline_prompt_gate_agent_resolution_chain`

**Setup**: Use `{name: review, prompt: Review the change.}`. Parameterize `(stage_agent, global_agent, command)` as `("reviewer", "coder", "/home/goga/bin/reviewer-as-claude.sh")`, `(None, "coder", "/home/goga/bin/coder-as-claude.sh")`, `(None, None, "claude")`, and `("", "coder", "/home/goga/bin/-as-claude.sh")`. A non-None stage value is supplied via the workflow override.

**Input**: COMPILE with each workflow and explicit `global_agent`.

**Trace**: The converter selects the first non-None value from effective stage, global, and AFM default, then composes the wrapper path or bare alias.

**Assertions**: `verify.steps == [FlowVerifyStep(name="review", command=command, prompt="Review the change.")]`; `"timeout" not in serialized_verify[0]`.

**Sufficiency**: Proves precedence with both values present and distinguishes None from an accepted empty string.

#### `test_extend_stage_authors_own_workflow_gates_no_pipeline_inheritance`

**Setup**: Use the base fixture with workflow `extend: {harden: {after: [build], title: Harden}}` and `stages: {harden: {gates: [{name: g, script: "true"}]}}`.

**Input**: COMPILE with the parsed workflow.

**Trace**: Extend creates harden with gates=None and dependency build. The stages override contributes only harden's workflow gate. The original parsed body still has only build.

**Assertions**: `[s.name for s in pipeline_doc.body.steps] == ["build"]`. build has only `("base", "make check")` with prefix 1 and source None. harden has only `("g", "true")` with prefix 0 and source `"harden"`. harden depends on `["build"]`.

**Sufficiency**: An extend entry cannot supply a stage agent to a pipeline prompt gate because an extend step has no pipeline gates.

#### `test_settings_apply_to_pipeline_only_gates`

**Setup**: Use the base fixture and workflow `gates: {patience: 0, max_iterations: 3, fresh_correction: false}`, with no workflow stage entries.

**Input**: COMPILE with the parsed workflow.

**Trace**: The combined list has a single shell check. Only authored settings become verify settings. Zero and false are values, so the container form is emitted.

**Assertions**: `list(serialized_verify) == ["steps", "max_failures", "review_patience", "fresh_correction"]`; the last three values equal 3, 0, and False, with `fresh_correction is False`.

**Sufficiency**: Detects settings applied only to workflow gates or silently dropped as falsey.

#### `test_loop_copies_carry_combined_gate_and_boundary`

**Setup**: Run each body format with workflow `stages: {build: {loop: 2, gates: [{name: wf, script: make verify}]}}`.

**Input**: COMPILE each fixture.

**Trace**: Loop expansion carries the typed gate into both copies. 4.11 builds one ordered gate per base; canonical assembly deep-copies the value into each final stage.

**Assertions**: `[s.id for s in flow_doc.stages] == ["build-1", "build-2"]`; build-2 depends on `["build-1"]`; both verify values have steps base/make check and wf/make verify, prefix 1 and source `"build"`.

**Sufficiency**: Exercises both copy constructors and provenance across final IDs.

#### `test_gate_free_pipeline_compiles_byte_identical`

**Setup**: Reuse `_BASE_STAGES_REPEATABLE`, `_GATE_FREE_WORKFLOW` and
`_GATE_FREE_GOLDEN` from `test_compile_flow_gates.py`.

**Input**: COMPILE `_BASE_STAGES_REPEATABLE` with
`parse_workflow(_GATE_FREE_WORKFLOW)`.

**Trace**: The parser returns None for all gates; 4.11 contributes an empty map and canonical serialization writes the existing output.

**Assertions**: `flow_path.read_bytes() == _GATE_FREE_GOLDEN.encode()`; absent verify for every stage and `all(step.gates is None for step in pipeline_doc.body.steps)`.

**Sufficiency**: Compares against the actual pre-feature output instead of merely looking for an absent key.

#### `test_run_pipeline_resolves_global_agent_before_compile`

**Setup**: Use the existing run harness with pipeline deploy and port 50321. Parameterize on effective workflow/config: workflow agent reviewer and config coder; workflow disabled and config coder; no workflow and absent pipeline config. Capture compile and wrapper/config call arguments using the harness mocks.

**Input**: `run_pipeline("deploy", project_dir, user_dir, 50321, no_workflow=disabled)`.

**Trace**: Configuration and workflow overlays resolve before compile; the same effective agent is passed to compile, stage wrappers and write_afm_config, whose existing client and assistant consumers use the value.

**Assertions**: `exit_code == 0`; captured compile keyword equals reviewer, coder, or None for the respective fixture; the stage wrapper and config writer receive that same value, with compile called first.

**Sufficiency**: Pins the run-only propagation ordering and verifies fallback and missing configuration.

#### `test_mixed_gate_env_patches_only_workflow_suffix`

**Setup**: DELIVER build with prefix 1, source build and no settings. Use four identically labeled compiled entries `checks`: pipeline shell `make check`, workflow shell `make lint` without env, workflow shell `make verify` with `{"A": "1"}`, and workflow AI claude with prompt `Review` and `{"B": "2"}`. Set the synthetic captured API value to `fixture-key`.

**Input**: `apply_gate_env_wrappers([stage], workflow, flow_path)`.

**Trace**: Exact owner lookup finds build. The workflow indices 1 and 2 address compiled indices 2 and 3; preflight prepares both patches; closures are rendered and the gate is rebuilt.

**Assertions**: Returned entries 0 and 1 are the original objects. Entries 2/3 have the new wrapper path in run/command, respectively; the fourth retains prompt Review. Source and prefix survive. Serialized entries 0/1 equal their original values; 2/3 point at the wrappers. Script closure contains `export A=1` and `make verify`; AI closure puts `export ANTHROPIC_API_KEY=fixture-key` before `export B=2`. Both wrappers and their base have mode `0o700`.

**Sufficiency**: Catches addressing by label instead of index, fencepost errors, and a missing explicit-claude env closure.

### Negative Tests

#### `test_non_list_gates_rejected`

**Setup**: Replace the build gates value with `null`, `"x"`, and `{a: 1}`.

**Input**: PARSE each fixture.

**Trace**: Pass 4b sees the key and rejects the value before iterating.

**Assertions**: `StructuralError` matching `^non-list gates in stage build\.gates$`.

**Sufficiency**: Separates authored null and other non-list values from absence.

#### `test_gate_item_grammar_rejected`

**Setup**: Replace the build gates with a list containing one row below. Payloads are YAML.

| Item | Expected cause |
|---|---|
| `pytest` | non-mapping gate step |
| `{name: g, script: run, timeout: 1h}` | unknown key timeout |
| `{name: g, script: run, agent: x}` | unknown key agent |
| `{name: g, script: run, env: {A: "1"}}` | unknown key env |
| `{name: g, script: run, typo: 1}` | unknown key typo |
| `{script: run}`, `{name: 3, script: run}`, `{name: "", script: run}`, `{name: " ", script: run}` | invalid gate name |
| `{name: g}`, `{name: g, script: run, prompt: Review}`, `{name: g, script: null, prompt: Review}` | exactly one of script/prompt |
| `{name: g, script: 42}`, `{name: g, script: ""}`, `{name: g, script: " "}`, `{name: g, script: null}` | invalid script |
| `{name: g, script: []}`, `{name: g, script: [run, ""]}`, `{name: g, script: [run, " "]}`, `{name: g, script: [run, 42]}` | invalid script list |
| `{name: g, prompt: 42}`, `{name: g, prompt: ""}`, `{name: g, prompt: " "}`, `{name: g, prompt: null}` | invalid prompt |

**Input**: PARSE each generated fixture.

**Trace**: The mapping, key set, label, key presence, and selected payload checks run in that order. The listed first violation fails before constructing a typed gate.

**Assertions**: `StructuralError` containing `stage build.gates[0]` and the corresponding cause. Unknown-key variants also identify the exact key and list the three valid keys.

**Sufficiency**: Pins item-level error causes and guards against confusing key selection with validation of a selected null.

#### `test_gates_on_script_stage_rejected_pipeline_only`

**Setup**: Add stage-body `script: make all` to the base fixture.

**Input**: COMPILE with workflow None.

**Trace**: 4.11 runs with an identity map, finds the typed gate and rejects the effective script body.

**Assertions**: `StructuralError` with `gates are forbidden on a script stage in build`; `not flow_path.exists()`.

**Sufficiency**: Proves the script exclusion applies on the new workflow-less path.

#### `test_gates_on_planning_only_stage_rejected_combined`

**Setup**: Add `roles: [planner]` or `roles: [planning]` to the base fixture. Workflow is `stages: {build: {gates: [{name: wf, script: make verify}]}}`.

**Input**: COMPILE each fixture with the parsed workflow.

**Trace**: The gate list combines both sources. Both role spellings translate to exactly `["planning"]` and fail the compatibility check.

**Assertions**: `StructuralError` with `gates are forbidden on a planning-only stage in build`; `not flow_path.exists()`.

**Sufficiency**: Pins compatibility before composing any combined check.

#### `test_defensive_rejection_of_degenerate_programmatic_pipeline_step`

**Setup**: Construct `PipelineGateStep(name="g", **values)` for `{"script": ""}`, `{}`, `{"script": "", "prompt": "Review"}`, `{"script": "make check", "prompt": "Review"}`, and `{"prompt": 42}`.

**Input**: `_verify_step_from_pipeline("build", 0, step, None, "claude")`.

**Trace**: Both/absent cases fail presence validation; empty and integer payloads fail string validation. No invalid step reaches construction.

**Assertions**: `StructuralError` with `pipeline gate step must carry exactly one of script/prompt in stage build.gates[0]`.

**Sufficiency**: Catches a truthiness check that could send an empty script into the run branch.

#### `test_raw_gates_key_in_extend_body_rejected`

**Setup**: Use the base fixture with `WorkflowDocument(extend={"harden": WorkflowExtendStage(after=["build"], body={"title": "Harden", "gates": []})})`. Construct directly to bypass workflow parsing.

**Input**: COMPILE with the programmatic workflow.

**Trace**: Embedding carries the raw key into the working body; 4.11 sees no typed gates on harden, and the canonical stage check rejects the raw key.

**Assertions**: `StructuralError` matching `gates key is forbidden in stage body; use gates in workflow.stages`; `not flow_path.exists()`.

**Sufficiency**: Keeps the compiler defense at the boundary where extend content can bypass parsing.

#### `test_raw_verify_key_still_forbidden`

**Setup**: Replace base gates with stage-body `verify: make test`.

**Input**: COMPILE with workflow None.

**Trace**: parse_dsl leaves verify in the verbatim body; canonical fields call the authored-output-key guard.

**Assertions**: `parse_dsl(text)[2].steps[0].body["verify"] == "make test"`;
compile raises `StructuralError` with
`verify key is forbidden in stage body; use gates in workflow.stages`.
`not flow_path.exists()`.

**Sufficiency**: Pins the existing compile-only boundary.

#### `test_gate_env_missing_target_fails_before_any_write`

**Setup**: DELIVER build with pipeline shell base/make check followed by workflow shell gates wf1/make lint and wf2/make verify, both with env `{"A": "1"}`, prefix 1 and source build. In one variant remove wf2 from the in-memory gate while writing all three serialized entries. In the other keep all three in memory and serialize only the first two.

**Input**: `apply_gate_env_wrappers([stage], workflow, flow_path)` with saved `before = flow_path.read_bytes()`.

**Trace**: Indices 1 and 2 are claimed. Missing in-memory index 2 fails compiled validation in the first case. In the second case the patcher prepares the first change in memory and rejects the second because serialized index 2 has no target.

**Assertions**: `pytest.raises(ValueError)` with `"build"` and addressed index 2 for the model failure, or `"fewer than 3 verify steps"` for the serialized failure. `flow_path.read_bytes() == before`; `not wrapper_dir.exists()`.

**Sufficiency**: A failure on the second claim exposes premature writes for the first.

### Edge Case Tests

#### `test_empty_pipeline_and_empty_workflow_lists_emit_no_verify`

**Setup**: Set `gates: []` in both the build pipeline stage and workflow stages.build.

**Input**: COMPILE with the parsed workflow.

**Trace**: Both parsers normalize empty lists to None. 4.11 inserts no gate for build.

**Assertions**: `pipeline_doc.body.steps[0].gates is None`; `"verify" not in flow_doc.stages[0].fields`; the YAML stage carries no verify key.

**Sufficiency**: Replaces the obsolete raw-gates rejection test for an original stage with an empty gate list.

#### `test_empty_source_does_not_replace_other_gate_steps`

**Setup**: Parameterize build with pipeline `gates: []` and workflow `[{name: wf, script: make verify}]`, or pipeline `[{name: base, script: make check}]` and workflow `gates: []`.

**Input**: COMPILE each fixture with the parsed workflow.

**Trace**: One parser returns None, the other returns a one-element list, and 4.11 keeps the one existing step. Serialization produces the list form.

**Assertions**: `[(g.name, g.run) for g in verify.steps]` equals `[("wf", "make verify")]` or `[("base", "make check")]`; prefix 0 or 1 respectively; `isinstance(serialized_verify, list)`.

**Sufficiency**: Tests both directional extension boundaries.

#### `test_skipped_stage_gate_drops_silently`

**Setup**: Add body `script: make all` on the gated build stage and a second stage `ship: {title: Ship, depends_on: [build]}`. Pass workflow `stages: {build: {skip: true}}`.

**Input**: COMPILE with the parsed workflow.

**Trace**: The parser accepts the well-formed gate. Reconstruction skips build, reconnects ship, and reaches 4.11 with only ship. The incompatibility check cannot visit build.

**Assertions**: `[s.id for s in flow_doc.stages] == ["ship"]`; ship has no verify or dependency on build; the original parsed build retains its gate.

**Sufficiency**: Proves skip ordering without triggering the existing empty-body guard.

#### `test_pipeline_only_gate_no_env_claim_no_flow_touch`

**Setup**: DELIVER build with only base/make check, prefix 1 and source None. Workflow has stages.other with gate wf/make verify and env `{"A": "1"}`. Leave `flow_path` absent.

**Input**: `apply_gate_env_wrappers(stages, workflow, flow_path)`.

**Trace**: The positive prefix with absent source contributes no claim. Early return occurs before reading the missing flow file.

**Assertions**: `result is stages`; `not flow_path.exists()`; `not wrapper_dir.exists()`.

**Sufficiency**: Detects both a read and a write on a no-claim path.

#### `test_pipeline_only_id_resembling_loop_copy_not_claimed`

**Setup**: DELIVER build with workflow-only wf/make verify, prefix 0 and source build, and build-2 with pipeline-only base/make check, prefix 1 and source None. Workflow declares build/wf env `{"A": "1"}` and has no build-2 entry.

**Input**: `apply_gate_env_wrappers(stages, workflow, flow_path)`.

**Trace**: The build gate resolves by its exact ID; build-2 has no workflow owner. Only build is patched.

**Assertions**: `result[1] is stages[1]`; the YAML build-2 stage is unchanged and its run still equals `"make check"`; exactly one wrapper exists and it is referenced by build only.

**Sufficiency**: Detects false claims when an original ID resembles a loop-generated copy.

#### `test_workflow_only_stage_resembling_loop_copy_keeps_own_check`

**Setup**: two original stages `build` and `build-2`, both without pipeline gates. Workflow declares build/lint with `script: make lint` and `env: {FIXTURE: x}`, and build-2/test with `script: make test` and no env. Set the wrapper base to the absent fixture directory.

**Input**: COMPILE with that workflow, then call `apply_gate_env_wrappers(flow_doc.stages, workflow, flow_path)`.

**Trace**: 4.11 records a zero prefix for both gates and the respective owner names. Delivery claims only build because build-2 resolves directly to its own env-free entry. Serialized and in-memory patching leaves build-2 intact.

**Assertions**: input gates have source names `["build", "build-2"]` and prefixes `[0, 0]`. The rebuilt build step points to the only wrapper under wrapper_dir. `result[1] is flow_doc.stages[1]`, and serialized build-2/test keeps `run: make test`.

**Sufficiency**: reproduces the old false claim and verifies the compile-to-delivery ownership boundary for zero-prefix stages.

#### `test_zero_prefix_keeps_legacy_selection_for_direct_callers`

**Setup**: DELIVER directly constructed default-boundary verify gates on `build` and `build-2`, with one wf/make verify step each. Workflow has only stages.build with that gate and env `{"A": "1"}`.

**Input**: `apply_gate_env_wrappers(stages, workflow, flow_path)`.

**Trace**: Zero prefix and no owner allow legacy exact lookup for build and suffix lookup for build-2. Both address index 0.

**Assertions**: Both returned run values are distinct paths under wrapper_dir and both paths appear under their respective YAML stages. Each rebuilt gate retains prefix 0 and source None.

**Sufficiency**: Preserves addressing for callers constructing gates without metadata.

#### `test_boundary_never_serialized_both_forms`

**Setup**: COMPILE a mixed gate using the base fixture plus workflow wf/make verify. Parameterize the workflow with no settings and with `gates: {max_iterations: 3}`.

**Input**: COMPILE each fixture with the parsed workflow.

**Trace**: The compiler sets prefix 1 and owner build. The serializer explicitly selects engine keys in both branches.

**Assertions**: `verify.pipeline_step_count == 1`; `verify.workflow_stage_name == "build"`; neither metadata name appears in emitted text. The no-settings YAML is a list; the settings mapping has only `steps` and `max_failures`.

**Sufficiency**: Ensures a non-default source name and prefix remain in memory in both forms.

#### `test_rebuilt_gate_preserves_settings_and_boundary`

**Setup**: DELIVER build with base/make check and wf/make verify, prefix 1, owner build and settings `max_failures=3, review_patience=0, fresh_correction=False`. Workflow declares only wf with env `{"A": "1"}`.

**Input**: Pass those stages, the workflow and the serialized path to `apply_gate_env_wrappers`.

**Trace**: The workflow index 0 resolves to compiled index 1. The patch leaves the container settings lines intact; the rebuild copies metadata and settings.

**Assertions**: The returned settings and metadata equal `(3, 0, False, 1, "build")`; compare settings lines byte-for-byte before and after. Entry 0 is unchanged; entry 1 points to the written wrapper.

**Sufficiency**: Catches dropped falsey settings and lost provenance when rebuilding mixed gates.

#### `test_flow_verify_contract_defaults_and_order`

**Setup**: Import `dataclasses.fields`, `inspect.signature` and `FlowVerify`.

**Input**: `FlowVerify(steps=[])`, `fields(FlowVerify)`, and `signature(FlowVerify)`.

**Trace**: Dataclass construction populates defaults; introspection uses declaration order and the keyword-only signature.

**Assertions**: Default prefix is 0 and source is None. Field names equal `["steps", "max_failures", "review_patience", "fresh_correction", "pipeline_step_count", "workflow_stage_name"]` and all signature parameters are keyword-only.

**Sufficiency**: Pins positional order and existing direct constructor behavior.

#### `test_facade_exports_pipeline_gate_step`

**Setup**: Import the compiler module and the new data-model module.

**Input**: `from goga.pipeline.compiler import PipelineGateStep` and inspect the package's `__all__`.

**Trace**: Package initialization re-exports the class from the model module.

**Assertions**: The imported class is the class defined in pipeline_gate_step.py, `"PipelineGateStep" in compiler.__all__`, and the existing helpers stay private.

**Sufficiency**: Covers both direct package imports and the declared public facade.

#### `test_compile_flow_signature_gains_global_agent`

**Setup**: Import `inspect.signature` and facade `compile_flow`.

**Input**: `signature(compile_flow).parameters`.

**Trace**: Introspection reads all public parameters and defaults from the function declaration.

**Assertions**: Parameter names equal `["pipeline_path", "flow_path", "workflow", "root_dir", "project_name", "global_agent"]`; the last four default to None, and the first two have no default.

**Sufficiency**: Pins the appended scalar and existing callers' argument layout.

#### `test_workflow_ai_gate_never_uses_global_agent`

**Setup**: Use the base fixture. Bypass workflow parsing with `WorkflowDocument(stages={"build": WorkflowStage(gates=[WorkflowGateStep(name="wf", prompt="Review")])})`.

**Input**: COMPILE with the programmatic workflow and `global_agent="reviewer"`.

**Trace**: The pipeline shell step converts normally. The workflow converter receives the source model with neither script nor agent and raises its existing XOR error before serialization.

**Assertions**: `StructuralError` with `gates step must carry exactly one of script/agent in workflow.stages.build.gates[0]`; `not flow_path.exists()`.

**Sufficiency**: Isolates the compiler defense from the workflow parser and detects fallback leaking to a workflow step.

#### `test_global_agent_claude_composes_bare_alias`

**Setup**: Replace build gates with `[{name: review, prompt: Review}]`.

**Input**: COMPILE with `workflow=None, global_agent="claude"`.

**Trace**: No stage override exists; the explicit global name selects the bare-alias composition branch.

**Assertions**: `verify.steps == [FlowVerifyStep(name="review", command="claude", prompt="Review")]`; YAML command equals `"claude"`.

**Sufficiency**: Covers the explicit global tier independently of the default case.

## Additional Instructions for the Implementation Agent

- Implementation scope (the contract-vs-code gap this design closes), in
  dependency order:
  1. `goga/pipeline/compiler/pipeline_gate_step.py` (new) + facade export in
     `compiler/__init__.py` (`PipelineGateStep` in `__all__`).
  2. `phase_step.py` / `stage_step.py` — add `gates` field (docstrings
     updated: body excludes gates).
  3. `parse_dsl.py` — pass 4b (`_extract_step_gates`), `"gates"` added to
     `_PHASE_STEP_KEYS` / `_STAGE_STEP_KEYS`, canonical messages per the
     design.
  4. `flow_verify.py` — the two boundary fields (docstring: in-memory
     metadata, mixed-suffix law, rebuild preservation).
  5. `compile_flow.py` — `global_agent` parameter;
     `_make_expanded_copy` carries `gates` (deep copy, both formats);
     `_reconstruct_body` exposes `effective` + `expanded_ids`; the single
     `_gates_emission` call after the workflow/workflow-less branch;
     `_verify_step_from_pipeline` with the agent chain;
     `_gates_emission` combined-list rewrite with boundary recording;
     `_reject_gate_body` messages become source-neutral (`in {base_name}`);
     extend-step construction sites stay `gates=None` (constructor default).
  6. `run_pipeline.py` — steps 13–15 reorder; `global_agent` passed; the
     step-17 comment reference renumbered; no signature change.
  7. `gate_env_wrappers.py` — boundary-based selection; compiled-index
     addressing in closures, patch, and rebuild; settings + boundary
     preserved on rebuild; claims carry the per-stage prefix. Preflight
     every compiled address and prepare the text patch before writing any
     closures.
- Do not touch: `goga/pipeline/workflow/*` (CODEMANIFEST byte-identical),
  `serialize_flow.py` (the boundary is invisible to it), the retry/verdict/
  waiver/credential semantics, `pre_completion` computation, `afm_config.py`.
- Test updates required by the contract change (beyond the new tests):
  - `test_compile_flow_signature_unchanged_no_gates_parameter` → include
    `global_agent=None`.
  - `test_flow_verify_signature_matches_contract` / field-order tests → the
    two new fields.
  - `test_gates_and_verify_keys_forbidden_in_stage_body` → drop the
    `gates: []` parametrize case (now legal, normalized to `None`; covered
    by the new normalization test), keep the `verify` case.
  - `test_gates_on_script_stage_rejected` /
    `test_gates_on_planning_only_stage_rejected` → the source-neutral
    message text.
  - In `test_run_pipeline_resolves_user_source_when_only_in_user_dir`,
    extend the exact compile mock assertion with `global_agent=None`.
  - Existing workflow-only verification YAML stays byte-identical.
    Use recorded ownership for compiled workflow-only gates and retain
    zero-prefix legacy delivery for direct construction without a source.
- The `Dockerfile` codex version bump present in the working tree is
  unrelated to this design — leave it as-is; do not fold it into the gates
  change.
- Verification gates (mandatory): `pytest tests/pipeline/` fully green;
  `ruff check` clean. Record actual command output; a failure is an
  implementation blocker.
- The workflow cell's parser guarantees stay authoritative for workflow
  gates: the compiler only re-checks defensively what a programmatic
  contribution could violate (script/agent exclusivity, prompt binding,
  pipeline exactly-one-nonempty).
- Keep general stage-body fields open-ended — no new validation beyond the
  gates key and the defensive model checks (contract constraint).
