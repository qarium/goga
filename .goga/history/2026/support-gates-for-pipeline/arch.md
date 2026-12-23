# [ARCHITECTURE_PLAN]

## Topic

Pipeline-local completion gates with workflow extension

Plan path: `.goga/history/2026/support-gates-for-pipeline/arch.md`

The design extends the existing pipeline compiler with a restricted, typed
stage-local gate model. Pipeline checks are the ordered baseline and effective
workflow checks extend them. The workflow parser and model remain unchanged;
the existing engine `verify` model remains the only compiled output.

## Implementation Order

1. **`goga/pipeline/workflow` — existing cell, documentation-only modification.**
   It is the downward provider of `WorkflowDocument`, `WorkflowStage`,
   `WorkflowGateStep`, and `WorkflowGates`. Its CODEMANIFEST and implementation
   contract remain unchanged. Update its consumer documentation first so the
   provider no longer states the obsolete general prohibition on pipeline
   stage-body gates.
2. **`goga/pipeline/compiler` — existing cell, primary modification.** It
   depends on the workflow cell and owns pipeline parsing, typed source models,
   ordered gate composition, and `FlowVerify` emission. Define the non-emitted
   source boundary on `FlowVerify` before updating its consumer.
3. **`goga/pipeline` — existing cell, adjacent modification.** It depends on
   the compiler and workflow cells. Resolve the effective global agent once
   before compilation and pass it through the new scalar compiler parameter.
   Use the compiler's source boundary to address workflow checks during gate
   environment delivery.
4. **Project AFM practice — documentation update after the cell contracts.**
   Update `.goga/usages/cooks/afm.md` to describe the resulting current-state
   behavior without changelog language.
5. **Verification.** Run the complete pipeline test suites and lint only after
   all contract and consumer-documentation changes are implemented.

The plan modifies three existing cells. It retains the workflow parser,
overlay, hooks, serializer, and AFM contracts. Gate environment delivery
keeps the existing closure and file-patch behavior and uses source-aware
indices for the combined list.

## Artifacts

### 1. Cell: `goga/pipeline/workflow` — existing, documentation-only modification

#### CODEMANIFEST: `goga/pipeline/workflow/CODEMANIFEST`

No diff. The complete existing manifest remains authoritative and
byte-identical. In particular:

- `WorkflowGateStep` keeps `name`, `script`, `agent`, `timeout`, `prompt`, and
  `env` with exactly one of `script`/`agent`;
- `WorkflowStage.gates` remains `list[WorkflowGateStep] | None`;
- `WorkflowGates` remains the authored retry-settings model;
- `WorkflowDocument` remains the effective workflow carrier;
- no pipeline-local gate type or fallback field enters this cell.

#### Usage: `goga/pipeline/workflow/.usages/gates.md`

Preserve the complete existing file except its final `## Anti-patterns`
section. Replace that section with:

```md
## Anti-patterns

- Do not author `gates` in an extend-entry — it is a strict structural
  error; checks of a new stage are authored in the `stages` block by the new
  stage's name.

This cell does NOT act on gates — no command composition, no emission
decisions, no retry interpretation. The compiler translates the authored
vocabulary one-directionally into the engine's and emits the stage gate;
the engine runs it.
```

Do not add pipeline grammar to this workflow-specific authoring document.

### 2. Cell: `goga/pipeline/compiler` — existing, primary modification

#### CODEMANIFEST: `goga/pipeline/compiler/CODEMANIFEST`

##### Header diff

Keep the existing `Imports`, `Imports.Usages`, and local `Usages` unchanged:
`parse-workflow`, `memory`, `assistants`, `gates`, `convention`,
`beautiful_yaml`, and `afm` continue to resolve as they do now.

Replace the complete global gate narrative — from `Gates compilation:` through
the gate-free compatibility paragraph — with:

```text
Gates compilation: the cell accepts ordered completion-check steps from
original pipeline stages and from the effective workflow, and compiles their
concatenation into the engine's stage verify field. Pipeline steps are the
baseline and precede workflow steps; neither source overrides or deduplicates
the other. Pipeline gates use the restricted name/script/prompt vocabulary;
workflow gates retain their own authoring contract. The compiler owns ordered
composition, engine-vocabulary translation, stage compatibility checks, and
prompt-step agent composition. Retry settings remain workflow-authored and
apply to every nonempty effective check list. Gate-free compilation retains
its existing output.

Use `afm` for the emitted verify contract and `gates` for the consumed
workflow authoring vocabulary. The parser owns pipeline gate grammar;
`compile_flow` owns the composition algorithm and defensive model checks for
every compilation, with or without a workflow. Typed original-stage gates are
legal; a raw unextracted gates key and raw verify remain defensive structural
errors. Stage compatibility, skip removal, loop copies, and extend-stage
isolation use the combined effective list as specified by `compile_flow`.

The verify key remains in the canonical stage-fields slot after assistants.
A container-form block emits steps, then max_failures, review_patience, and
fresh_correction; a step emits name, then run/command, then timeout and prompt.
Workflow env never reaches the emitted step, and pipeline steps have no env.
The agent name claude composes as the bare alias, preserving the engine's
credential channel; every other agent composes as the in-container wrapper
path without host-side resolution.

The cell does not execute checks or interpret retry, verdict, waiver, or
credential semantics. It performs no engine-interplay validation and writes no
engine gate configuration. Pipelines without the new surface and existing
workflow-only gates remain byte-identical.
```

Preserve the separate `pre_completion` prohibition from the replaced block:
an authored `pre_completion` key is a structural error because its value is
computed from gate assistants. Keep all other unrelated global annotations.

##### Body addition: `PipelineGateStep`

Add this public entity to the compiler contract and facade according to the
Python cell conventions:

```yaml
"PipelineGateStep(name: str, script: str | None = None, prompt: str | None = None)":
  location: pipeline_gate_step.py
  annotations: |
    Data model of one pipeline-file stage completion check. Constructed by
    `parse_dsl`; carried in authored order by `PhaseStep` and `StageStep`;
    consumed by `compile_flow`.

    `name`: the check's required non-empty dashboard label
    `script`: the shell check text, or None; a list-form payload arrives
              already joined with newlines into one multi-line string
    `prompt`: the AI-review instruction, or None

    Use `convention` for the data-model rules. Use @dataclass(kw_only=True).

    Requirements:
    - `name` is required; `script` and `prompt` default to None
    - Exactly one of `script`/`prompt` is not None on every parsed instance
    - Field order is fixed: name, script, prompt

    Constraints:
    - Do not validate the authored payload here; `parse_dsl` enforces grammar
    - Do not add agent, env, timeout, retry, or delivery fields
    - Do not compose a command or materialize a timeout here
  properties:
    "name -> str": |
      The required check label, carried verbatim after validation.
    "script -> str | None": |
      The shell check text, or None for a prompt check.
    "prompt -> str | None": |
      The AI-review instruction, or None for a script check.
```

This is a separate model from `WorkflowGateStep`; do not broaden or reuse the
workflow model for the restricted pipeline vocabulary.

##### Body diff: `PhaseStep`

Change the declaration to:

```yaml
"PhaseStep(name: str, title: str, body: dict[str, Any], assistants: dict[str, PipelineAssistant] | None = None, gates: list[PipelineGateStep] | None = None)":
```

Add the parameter contract:

```text
`gates`: the stage's ordered pipeline completion checks, or None when the
source omits gates or authors an empty list. The parser extracts this key
from the verbatim body. An extend-stage constructed by the compiler carries
no pipeline gates.
```

Update requirements so `body` excludes `name`, `title`, `assistants`, and
`gates`; source order is preserved; an empty gate list equals absence. Add:

```yaml
"gates -> list[PipelineGateStep] | None": |
  Ordered pipeline completion checks; None when absent or authored empty.
```

All existing depends_on-by-position and verbatim-body rules remain unchanged.

##### Body diff: `StageStep`

Change the declaration to:

```yaml
"StageStep(name: str, title: str, depends_on: list[str] | None, body: dict[str, Any], assistants: dict[str, PipelineAssistant] | None = None, gates: list[PipelineGateStep] | None = None)":
```

Add the same `gates` parameter and property contracts as `PhaseStep`. Update
the body exclusions to include `gates`. Preserve `depends_on` exactly,
including the distinction between `None` and an authored empty list.

Extend-created `PhaseStep` and `StageStep` instances receive `gates=None`.
Their own checks remain available only through their same-named effective
workflow stage entry.

##### Body diff: `parse_dsl`

Keep the signature and three return values unchanged:

```yaml
"parse_dsl(text: str) -> header: PipelineHeader, format: BodyFormat, body: PhasesBody | StagesBody":
```

Replace the blanket statement that no stage-step content is validated with a
scoped statement: general stage fields remain open-ended, while the typed
`assistants` and `gates` authoring surfaces have explicit structural grammars.

Add this pass after the existing assistants extraction and before return:

```text
4b. For each original stage in either body format, extract gates. An omitted
    key or an empty list becomes None. A present value that is not a list,
    including null, is a structural error at stage <name>.gates.
    Every item must be a mapping with only name, script, and prompt. Reject
    forbidden or unknown keys at stage <name>.gates[<i>], where i is the
    zero-based authored index. Require a non-empty string name and require
    exactly one key from script and prompt. Validate the selected key's value
    separately, rejecting null. Script is a non-empty string or a non-empty
    list of non-empty strings; join the list with newlines. Prompt is a
    non-empty string. Check non-emptiness without stripping the carried payload.
    Build ordered PipelineGateStep values and exclude gates from the verbatim body.
```

Use the existing `StructuralError` channel. Report list errors at
`stage <name>.gates` and item errors at `stage <name>.gates[<i>]`.
Distinguish these conditions:

- non-list `gates`;
- non-mapping step;
- unknown or forbidden key, listing valid keys `name, script, prompt`;
- missing, non-string, empty, or whitespace-only `name`;
- both or neither of `script`/`prompt`;
- non-string, empty, or whitespace-only scalar `script`;
- empty script list or a list containing a non-string, empty, or
  whitespace-only item;
- non-string, empty, or whitespace-only `prompt`.

Do not coerce scalar values. Join an authored script list with `\n` and carry
the resulting multi-line string in `PipelineGateStep.script`. Validate content
using a non-mutating emptiness check; preserve accepted payloads verbatim.

Add requirements that both formats use identical grammar, authored order is
preserved, `gates: []` becomes `None`, and the extracted key never remains in
`body`. Add constraints that there is no top-level pipeline gates block, the
boolean `assistants.<assistant>.gate` is unrelated and unchanged, raw `verify`
remains a compiler prohibition, and no other open-ended stage field acquires
new validation.

##### Body diff: `compile_flow`

Change the declaration by appending one optional parameter:

```yaml
"compile_flow(pipeline_path: Path, flow_path: Path, workflow: WorkflowDocument | None = None, root_dir: str | None = None, project_name: str | None = None, global_agent: str | None = None) -> documents: tuple[PipelineDocument, FlowDocument]":
```

Add the parameter annotation:

```text
`global_agent`: optional effective global agent resolved by the caller —
                the workflow global agent, otherwise the configured pipeline
                agent. The compiler consumes this value only for pipeline
                prompt checks. None selects the AFM default agent when no
                stage agent applies. The compiler performs no configuration
                reads and does not resolve this tier again.
```

In the parent Algorithm 4, scope the `workflow` condition to workflow
reconstruction. Keep Algorithm 4.11 outside that conditional, after the
assistant cross-reference pass and before Algorithm 5. Preserve typed
`gates` when constructing loop copies in both formats so the first copy
retains the source list. Replace Algorithm 4.11 with:

```text
4.11. Check gates after skip removal, loop expansion, and assistant checks,
      with or without workflow reconstruction:
      - Consume the working steps, the effective stage overrides, and the
        base-stage-to-final-id mapping from reconstruction. Without a
        workflow, use the parsed steps, empty overrides, and one final id
        per original id.
      - Retain the existing stage-body guard for raw unextracted gates and
        raw verify, including those in a programmatic extend-stage body.
      - For each surviving base stage, read the typed pipeline list from its
        first produced step and the workflow list from its effective override.
        Extend-stages have an empty pipeline list. Concatenate pipeline
        checks in authored order followed by workflow checks in authored order.
      - Validate the script-stage and planning-only exclusions against the
        first produced step's effective body when its list is nonempty.
        Report a strict structural error naming the base stage. Check each
        group once, including extend-stages with their own workflow gates,
        and assign the result to every final id in that group.
```

Replace Stage gates assembly with:

```text
- Stage gates assembly: when the combined effective check list is nonempty,
  build one `FlowVerify`:
  * Emit every `PipelineGateStep` first. Script becomes `run` with timeout
    "1h". Prompt becomes an AI step with the authored prompt and no timeout;
    resolve its agent from the effective stage agent (including an applicable
    extend-entry agent), then `global_agent`, then the AFM default claude.
    Compose claude as the bare alias and every other name as the existing
    in-container wrapper path.
  * Emit every `WorkflowGateStep` second, in authored order, through the
    existing conversion rules. Explicit workflow agent remains mandatory;
    `global_agent` never backs a workflow AI step.
  * Defensively reject malformed programmatic steps before composition:
    pipeline steps must carry exactly one nonempty script/prompt; workflow
    steps retain their existing script/agent and prompt-binding guards.
  * Carry authored `WorkflowGates` settings on every nonempty combined list,
    including pipeline-only gates. With no authored settings every setting
    stays None and serialization remains the list form.
  * Record the pipeline prefix length and, for a mixed list, its workflow
    source stage name on the in-memory `FlowVerify`. Carry these values with
    the gate on every loop copy so gate environment delivery can address
    exactly the workflow steps. The serializer emits only engine fields.
  * Preserve duplicate names and both source orders. Apply the equivalent
    gate to every loop copy; omit it on skipped stages. Keep compiled values
    in `FlowDocument` and preserve the original parsed `PipelineDocument`.
```

The effective ordered checks are exactly the ordered concatenation of the
original step's gates (or no steps when the field is None) followed by the
effective workflow stage's gates (or no steps when that field is None).
This is concatenation, not a name-keyed merge. Repeated names within or across
sources remain independent entries.

For each pipeline gate:

- a script step creates a `FlowVerifyStep` with the authored name and script
  in `run`, and timeout "1h";
- a prompt step creates a `FlowVerifyStep` with the authored name and prompt,
  the resolved agent command in `command`, and timeout None;
- agent resolution is effective stage agent, then `global_agent`, then
  `claude`;
- the existing command composition rule is used: bare `claude` for that agent,
  `/home/goga/bin/<agent>-as-claude.sh` otherwise;
- no pipeline gate carries `env`, an authored timeout, or retry settings.

For each workflow gate, preserve the existing conversion and defensive checks
without fallback. An authored workflow timeout still wins; a workflow shell
step without one still receives `1h`; workflow AI steps still receive no
timeout default; workflow `env` remains absent from serialized verify steps.

Apply `WorkflowGates` whenever the combined list is nonempty:
`patience → review_patience`, `max_iterations → max_failures`, and
`fresh_correction` unchanged. Authored zero remains a value. With no authored
settings, all `FlowVerify` settings remain `None`. A settings block without
any effective steps remains inert.

Replace obsolete requirements that forbid all stage-body `gates` with the
following current-state requirements:

- typed gates are legal only on original parsed pipeline steps;
- a raw unextracted body `gates` key is still rejected defensively, and an
  extend body cannot author gates;
- raw pipeline `verify` remains forbidden and compiled-only;
- script-only and planning-only checks use the combined effective list after
  skip removal;
- a skipped stage emits no gate and produces no gate compatibility error;
- every loop-expanded copy receives the combined list;
- an extend-stage never inherits another stage's pipeline gates;
- pipeline-only and combined gates receive workflow retry settings;
- no settings means the existing list form;
- gate-free pipelines and existing workflow-only gates compile
  byte-identically;
- `PipelineDocument` remains the original parsed representation and contains
  typed source gates, never compiled `verify`.

Replace the broad `compile_flow` constraint that limits step-content validation
to name/title, and any other blanket prohibition on defensive gate
re-validation, with:

```text
- Do not duplicate full authored grammar validation in `compile_flow`:
  `parse_dsl` and the workflow parser own their authoring grammars; the
  compiler performs only the defensive model checks needed before emission.
- Keep every non-gate stage field open-ended; add no content validation beyond
  the existing stage checks and the gate-specific defensive checks.
- Do not leak the verify gate into `PipelineDocument` — output-side only.
```

Keep the constraints against project-config/environment reads, host-side agent
resolution, engine-constraint interpretation, gate execution, retry/verdict/
waiver semantics, and engine configuration emission.

##### Body diff: carriage and output model descriptions

Keep all signatures and properties unchanged for `PhasesBody`, `StagesBody`,
`PipelineDocument`, `FlowVerifyStep`, `FlowStage`, `FlowDocument`,
`serialize_flow`, and `StructuralError`.

Make only these current-state description updates where necessary:

- `PipelineDocument.body` includes typed original stage gates while remaining
  free of workflow reconstruction and output defaults;
- `FlowVerifyStep` may be built from either authoring source; its `command`
  annotation and property allow the bare `claude` alias as well as the
  in-container wrapper path, and its timeout description covers the pipeline
  script default and timeout-free pipeline prompt form;
- `FlowVerify.steps` carries pipeline steps followed by workflow steps;
- `FlowStage.fields["verify"]` appears for any nonempty effective check list.

##### Body diff: `FlowVerify` source boundary

Append two optional fields to the existing declaration and properties:

```yaml
"FlowVerify(steps: list[FlowVerifyStep], max_failures: int | None = None, review_patience: int | None = None, fresh_correction: bool | None = None, pipeline_step_count: int = 0, workflow_stage_name: str | None = None)":
  properties:
    "pipeline_step_count -> int": |
      Number of leading steps authored in the pipeline. Zero retains the
      workflow-only contract and supports existing direct construction.
    "workflow_stage_name -> str | None": |
      Base identifier of the declaring workflow stage for a mixed list, as
      resolved before loop suffixes. None for pipeline-only and workflow-only
      lists.
```

Update the entity annotations to describe both constructor parameters and
require that a mixed gate's workflow suffix match the named stage's workflow
checks in length and order. The corresponding workflow check at authored
index i occupies compiled index pipeline_step_count + i. A pipeline-only
gate has pipeline_step_count equal to the complete step count. The source
boundary is in-memory metadata and does not determine settings, key order,
or list/container form. Preserve the metadata when rebuilding a gate after
environment delivery.

##### Footer diff

None. Preserve `Author: Goga`, `CreatedAt: 15/07/26`, and the existing pure
transformer description.

#### Usage: `goga/pipeline/compiler/.usages/parse-dsl.md`

Preserve all existing sections. Extend the usage example by printing
`step.gates` alongside the step name/title. Add this section after the
stage-body assistants section:

````md
## Stage-body completion gates

Both body formats accept an optional `gates` list on an original stage. Use
it for checks that belong to the pipeline itself. The parsed step exposes
these checks as `step.gates: list[PipelineGateStep] | None`; the `gates` key
is removed from the step's verbatim `body`.

Phases-list example:

```yaml
name: Example phases
description: Implement with baseline completion checks.
---
- name: implement
  title: Implement
  prompt: Implement the feature.
  gates:
    - name: tests
      script:
        - pytest tests/pipeline
        - ruff check .
    - name: review
      prompt: Review the implementation for correctness.
```

Stages-map example:

```yaml
name: Example stages
description: Implement with baseline completion checks.
---
implement:
  title: Implement
  prompt: Implement the feature.
  gates:
    - name: tests
      script: pytest tests/pipeline
```

Each step accepts exactly these fields:

| Key | Type | Required | Meaning |
|---|---|---|---|
| `name` | non-empty string | yes | dashboard label |
| `script` | non-empty string or non-empty list of non-empty strings | xor `prompt` | shell check; list items are joined with newlines |
| `prompt` | non-empty string | xor `script` | AI-review instruction |

An empty `gates: []` equals absence and produces `step.gates is None`.
A non-list value such as `gates: null` raises `StructuralError` at
`stage <name>.gates`. Each malformed item raises `StructuralError` at
`stage <name>.gates[<i>]` with its zero-based index. This includes forbidden
or unknown keys, both or neither action key, and invalid action values
including null.

There is no top-level pipeline `gates` block. The unrelated boolean
`assistants.<assistant>.gate` keeps its own meaning. Parsing a gate does not
run it, choose its agent, or assign its timeout.
````

Add to the Errors table:

```md
| Present `gates` value is not a list | `StructuralError` naming `stage <name>.gates` |
| Malformed gate item | `StructuralError` naming `stage <name>.gates[<i>]` |
```

Do not describe gate composition in this parser-focused document.

#### Usage: `goga/pipeline/compiler/.usages/compile-flow.md`

Preserve all unrelated sections. Replace the complete existing
`## Gates compilation (verify)` section with:

````md
## Gates compilation (`verify`)

A stage with at least one effective check compiles a `verify` field after
`assistants`. Checks may be authored on the original pipeline stage and in
the effective workflow. Pipeline checks are the baseline; workflow checks
extend them.

The effective order is always:

1. pipeline stage `gates`, in authored order;
2. `workflow.stages.<name>.gates`, in authored order.

The lists are concatenated, never merged by name. Duplicate names remain
independent checks. An empty or absent list adds nothing and cannot clear
the other source.

### Pipeline-authored steps

```yaml
implement:
  title: Implement
  prompt: Implement the feature.
  gates:
    - name: tests
      script: pytest -q
    - name: review
      prompt: Review the change for correctness.
```

A pipeline script step emits `run` and the default `timeout: 1h`. A pipeline
prompt step emits `command`, the authored `prompt`, and no authored/default
timeout. Its agent resolves in this order:

1. effective stage agent (workflow stage override, or the extend-entry agent
   where that authoring origin applies);
2. the `global_agent` argument;
3. AFM's default agent, `claude`.

`global_agent` is the caller-resolved effective global agent: the workflow's
global agent when present, otherwise the configured pipeline agent. Pass it
when compiling pipeline prompt checks that may need this tier:

```python
documents = compile_flow(
    pipeline_path,
    flow_path,
    workflow=workflow,
    global_agent="reviewer",
)
```

The agent named `claude` compiles to the bare `claude` command. Any other
agent compiles to `/home/goga/bin/<agent>-as-claude.sh`. Pipeline gate steps
do not accept `agent`, `env`, or `timeout`.

### Workflow-authored steps and retry settings

Workflow steps retain their existing translation: `script` becomes `run`,
an explicit `agent` becomes `command`, and authored `timeout` and `prompt`
are carried as before. A workflow AI step still requires its own explicit
agent; `global_agent` never supplies it. Workflow step `env` remains outside
the emitted verify-step schema and keeps its existing delivery behavior.

The optional workflow-level `gates` settings apply to every stage with a
nonempty combined check list, including a stage with pipeline checks only:

| Authored setting | Emitted setting |
|---|---|
| `patience` | `review_patience` |
| `max_iterations` | `max_failures` |
| `fresh_correction` | `fresh_correction` |

Only authored settings are emitted. With no settings, `verify` remains the
list form and AFM defaults apply. A settings block with no effective steps
is inert.

### Stage lifecycle and errors

- A skipped stage emits no gate.
- Every loop-expanded copy receives the combined check list.
- An extend-stage does not inherit pipeline gates from another stage; its
  checks come only from the workflow entry under its own stage name.
- Gates on a script-only or planning-only stage are structural errors naming
  the stage.
- Typed pipeline `gates` are legal on original stages. A raw unextracted
  `gates` key in a stage body, including an extend body, is rejected
  defensively; raw pipeline `verify` remains forbidden.
- Malformed programmatic gate models fail before invalid `run`/`command`
  combinations are emitted.

The compiler does not execute checks or interpret retry, verdict, waiver,
or credential behavior. Pipelines without gates compile byte-identically,
and existing workflow-only gates retain their output and ordering.
````

The document remains self-contained for a `compile_flow` consumer; do not add
run-coordination implementation details or references to peer-cell internals.

### 3. Cell: `goga/pipeline` — existing, adjacent modification

#### CODEMANIFEST: `goga/pipeline/CODEMANIFEST`

##### Header diff

Keep all Imports and Usages. Update the global run-settings paragraph with
the following agent, launch-environment, and card requirements:

```text
The run coordination resolves the effective global agent once from the
effective workflow document and effective project configuration: workflow
global agent, otherwise pipeline.agent. Resolution happens after the
workflow overlay and before compilation. The single value feeds pipeline
prompt-gate compilation, the AFM client command, the per-stage wrapper exec
fallback, and the assistant fallback. A pipeline prompt gate uses the
effective stage agent first, then this global value, then AFM's default.
Standalone workflow AI gates retain their explicit-agent requirement and
never consume the global fallback.

The launch env base merges effective pipeline.env with the workflow env by
key, with workflow taking precedence on shared keys. CLI entries layer above
the base, and reserved engine-variable keys drop silently. With the workflow
layer disabled or unresolved, configuration values supply the same consumers.
An absent pipeline section supplies agent None and an empty env map. The
card path performs no global agent resolution. It uses the compiler's stage
ids and titles; wrapper generation and launch layers belong to the run path.
```

Preserve the closure and credential annotations, including the bare-`claude`
verifier channel. Document source-aware gate step addressing on
`apply_gate_env_wrappers`. Only workflow gate steps may carry `env`. Keep
secret and authored-env values out of logs and errors.

##### Body diff: `run_pipeline`

Keep the complete public declaration unchanged:

```yaml
"run_pipeline(name: str, project_dir: Path, user_dir: Path, port: int, workflow: str | None = None, no_workflow: bool = False, profile: str | None = None, skip: list[str] | None = None, parallel: int | None = None, fail_on_error: bool = False) -> exit_code: int":
```

After the effective workflow overlay and skip merge, move effective global-agent
resolution before the compile call. The resulting algorithm segment is:

```text
13. Resolve the effective global agent once from the overlay workflow
    document's agent, falling back to the effective configuration's
    pipeline.agent. The optional pipeline section has already normalized to
    its empty default. Retain this value for compilation and every later
    global-agent consumer.
14. Resolve the in-container project name with `resolve_project_name`
    (None when the git origin remote is unavailable). Call `compile_flow`
    with the overlay workflow, the absolute current directory in the
    container as root_dir, the resolved project_name, and the global_agent
    from step 13. Receive the documents tuple; structural errors propagate
    unchanged.
15. Apply `apply_stage_env_wrappers` over the compiled stages, the overlay
    workflow, the same effective global agent, and the flow path. Then call
    `apply_gate_env_wrappers` over those stages, the overlay workflow, and
    the flow path. Both retain their no-file-touch behavior when there are
    no applicable env declarations.
```

This is a one-for-one replacement of the former steps 13–15: keep later steps
16–24 at their existing numbers, update their internal references to the
global-agent resolution to step 13, and remove the former post-compile
resolution. The same resolved value continues to feed the AFM configuration
write and assistant fallback.

Update requirements so the effective global agent has exactly four
consumption points: pipeline prompt-gate compilation, AFM client command,
per-stage env-wrapper exec fallback, and assistant fallback. Replace the
statement that no gate can use the global agent with the source-specific rule:
pipeline prompt gates can; standalone workflow AI gates cannot.

Keep the public signature and one-time configuration and agent resolution.
Preserve credential behavior, gate-free output bytes, and gate-free launch
behavior.

##### Body diff: `apply_gate_env_wrappers`

Keep the public signature. Update selection and addressing in the existing
algorithm:

1. For a stage with a positive `FlowVerify.pipeline_step_count`, select
   its workflow gates by the exact `workflow_stage_name` supplied by
   compilation. A missing source name identifies a pipeline-only gate and
   contributes no claim. For a zero prefix, preserve the existing workflow-only
   exact-id and loop-suffix selection, including support for direct callers.
2. For an env-declaring workflow step, keep its authored index for looking
   up the step kind and rendering its closure. Address the serialized entry
   and rebuilt in-memory step at the pipeline prefix length plus the authored
   index. Resolve the workflow suffix before writing any closure or flow file.
   Retain the existing error channel if a claimed entry has no compiled target.
3. Apply the existing env validation, owner-only closure generation, credential
   handling, and targeted file patch. For both list and settings-container
   forms, preserve all pipeline entries and other untouched bytes. Return
   rebuilt gates with their settings and source boundary preserved.

Keep the env-free early return and use step indices for addressing, including
for duplicate names and for every loop copy.

##### Footer diff

None. Preserve the existing footer.

#### Usage: `goga/pipeline/.usages/run-pipeline.md`

Preserve all other sections. Replace `## Workflow-global run settings` with:

```md
## Workflow-global run settings

A workflow-file may carry two global run settings — `agent` (a string) and
`env` (a str→str map). When a workflow is in effect, its globals override
the configuration's own pipeline globals:

- The **effective global agent** is the workflow's `agent` when it carries
  one, else the effective `pipeline.agent`. It is resolved once after the
  effective workflow is assembled and before compilation. One value feeds
  four consumers: pipeline prompt-gate compilation, the AFM client command,
  the exec fallback of per-stage env wrappers, and the assistant fallback.
- The **effective launch env base** is `pipeline.env` key-wise merged with
  the workflow's `env` — a workflow key overrides the same-named config key,
  untouched config keys survive. CLI entries (`-e` / `GOGA_EXTRA_ENV`) stay
  above the base; engine-variable keys drop silently, as ever.

A pipeline prompt gate resolves its agent through the effective stage agent,
then this effective global agent, then AFM's default `claude`. This fallback
belongs only to pipeline-authored `prompt` steps. A workflow-authored AI gate
still requires its own explicit `agent` and never uses the global fallback.

The globals are ambient: stages, gate steps, and assistants inherit the
global env through the AFM launch layer exactly as they inherit
`pipeline.env`. Activation is workflow-scoped — with `--no-workflow`, a
silent auto-match miss, or no workflow-file, the configuration values feed
the same points and nothing changes. The `pipeline:` section is optional:
an absent section is the empty default.

Pipeline gate steps do not author `env`; existing workflow gate env wrappers
and the bare-`claude` credential behavior are unchanged.
```

#### Usage: `goga/pipeline/.usages/gate-env.md`

Add a delivery note to the existing explanation of the serialized patch:

```md
For a stage with both pipeline and workflow checks, env delivery targets
the workflow suffix of the compiled verify list. The compiler records
where that suffix starts and which workflow stage owns it, including for
loop copies. Equal labels are independent. Pipeline-authored checks keep
their original run or command.
```

### 4. Project practice: `.goga/usages/cooks/afm.md` — existing, modification

Preserve the verified AFM engine contract. In Stage verification, replace
only `### goga's stance` and its bullets with:

```md
### goga's stance

- goga accepts baseline completion checks beside an original pipeline stage
  (`gates`) and context-specific checks in the effective workflow
  (`workflow.stages.<name>.gates`). Pipeline steps come first in authored
  order, workflow steps second in authored order. The lists concatenate:
  names are labels, not identities, and no override or deduplication occurs.
  An empty list adds nothing and cannot clear the other source.
- Pipeline steps use the restricted vocabulary `name` plus exactly one of
  `script` or `prompt`. `agent`, `env`, `timeout`, unknown keys, and malformed
  or empty payloads are structural errors naming the stage and step. Both
  pipeline body formats support the same grammar; there is no top-level
  pipeline `gates` block, and raw pipeline `verify` remains forbidden.
- Compilation is one-directional into `verify`: pipeline `script` becomes
  `run` with the goga-side default `1h`; pipeline `prompt` becomes an AI step
  with no authored/default timeout. Workflow translation remains `script` →
  `run`, explicit `agent` → `command`; the `claude` agent uses the bare alias
  and every other agent uses `/home/goga/bin/<agent>-as-claude.sh`.
- A pipeline prompt gate resolves its agent through the stage agent,
  extend-entry agent where applicable, effective workflow global agent,
  configured `pipeline.agent`, then AFM's default `claude`. A standalone
  workflow AI gate still requires its own explicit agent.
- Retry settings remain workflow-authored only: `patience` →
  `review_patience`, `max_iterations` → `max_failures`, and
  `fresh_correction` unchanged. Authored keys only are emitted. Settings ride
  every effectively gated stage, including pipeline-only gates; without
  settings the list form retains AFM defaults, and settings without steps
  are inert.
- Gates on script-only and planning-only stages are strict errors. Skipping
  a stage removes its gate; every loop-expanded copy carries the combined
  list; an extend-stage does not inherit pipeline gates and authors checks
  under its own workflow stage name.
- The flow-file remains the single gate delivery channel. Pipeline steps
  cannot author `env`; existing workflow gate env delivery and verifier
  credential rules are unchanged. goga does not execute checks or interpret
  retry, verdict, or waiver semantics. Gate-free pipelines compile
  byte-identically, and existing workflow-gate behavior is preserved.
```

Do not alter the verified engine-owned retry, fail-fast, verdict, waiver, or
credential rules elsewhere in the document.

## Dependency Map

```text
goga/pipeline/workflow  [model/parser unchanged]
  WorkflowDocument / WorkflowStage / WorkflowGateStep / WorkflowGates
                              |
                              v
goga/pipeline/compiler
  parse_dsl -> PipelineGateStep -> PhaseStep / StageStep
                              |
                              v
       compile_flow(global_agent) -> FlowVerify -> FlowDocument
                              |
                              v
goga/pipeline
  run_pipeline: workflow.agent else pipeline.agent
                |______________________________^
                (scalar argument; no reverse import)
```

The compiler continues to import workflow types. Run coordination imports the
compiler and workflow types. The new `global_agent` is a `str | None` value,
not a reverse compiler dependency on `goga/pipeline`. The existing compiler
to run-coordination output carries the `FlowVerify` source boundary needed
by `apply_gate_env_wrappers`. There are no circular cell dependencies.
The workflow hooks, build cell, and command cells keep their existing contracts.
The pipeline card still derives its display from compiled stage ids and titles.

## Verification Checklist

### Workflow documentation

- [ ] `goga/pipeline/workflow/CODEMANIFEST` is byte-identical.
- [ ] The workflow parser and authored/tool overlay behavior are unchanged.
- [ ] `workflow/.usages/gates.md` still documents the same workflow grammar,
      explicit-agent rule, timeout rules, env behavior, and retry settings.
- [ ] Its anti-pattern section forbids gates in extend entries without claiming
      that original pipeline stage bodies forbid gates.

### Parser and source models

- [ ] Both phases-list and stages-map accept equivalent valid gates.
- [ ] String and list-form scripts parse correctly; list items join with
      newlines in authored order.
- [ ] Prompt steps parse into `PipelineGateStep(prompt=...)` with `script=None`.
- [ ] `step.gates` preserves authored order and is excluded from `step.body`.
- [ ] `gates: []` produces `None` and does not create output.
- [ ] A non-list `gates` value, including null, raises `StructuralError` at
      the stage's gates path without an element index.
- [ ] Missing/empty/non-string names, both or neither action key, wrong
      payload types (including null), empty scripts/prompts, empty script
      lists, invalid list items, `agent`, `env`, `timeout`, and unknown fields
      raise `StructuralError` naming the stage and zero-based step index.
- [ ] No top-level pipeline gates block is introduced; raw `verify` remains
      forbidden; `assistants.<assistant>.gate` behavior is unchanged.
- [ ] `PipelineDocument` remains a faithful original source representation.

### Ordered compilation and output

- [ ] Pipeline-only gates compile into `verify` in authored order.
- [ ] Workflow-only gates compile exactly as before.
- [ ] Combined gates contain every pipeline step first and every workflow step
      second, including duplicate names from either source.
- [ ] Empty pipeline or workflow lists neither clear nor reorder the other
      source.
- [ ] Pipeline script steps emit `run` and `timeout: 1h`.
- [ ] Pipeline prompt steps emit `command` and `prompt` with no timeout.
- [ ] Existing workflow timeout and env-emission behavior is unchanged.
- [ ] Without retry settings, verify remains the existing list form.
- [ ] Authored workflow retry settings apply to pipeline-only and combined
      gates with authored keys only; zero values survive.
- [ ] Retry settings without effective steps emit nothing.
- [ ] Gate-free pipelines compile byte-identically to their previous output.
- [ ] Existing workflow-gate golden outputs remain byte-identical.

### Agent resolution

- [ ] A pipeline prompt gate uses the effective stage agent when present.
- [ ] With no stage agent it uses `global_agent`.
- [ ] `run_pipeline` computes `global_agent` as workflow global agent, else
      effective `pipeline.agent`, once after the workflow overlay and before
      compilation.
- [ ] The same value reaches compile, AFM client configuration, per-stage env
      wrapper fallback, and assistant fallback; no second resolution occurs.
- [ ] With no stage/global agent, a pipeline prompt gate uses bare `claude`.
- [ ] Agent `claude` uses the bare alias; every other resolved agent uses the
      existing in-container wrapper path.
- [ ] A standalone workflow AI gate without explicit `agent` still fails as
      before and never consumes `global_agent`.
- [ ] Extend-entry agent fallback remains in its existing effective-stage
      position without transferring pipeline gates to extend-stages.

### Stage lifecycle and compatibility errors

- [ ] Pipeline-only and combined gates on script-only stages raise strict
      errors naming the stage, including a pipeline-only compilation with
      `workflow=None`.
- [ ] Pipeline-only and combined gates on planning-only stages raise strict
      errors naming the stage, including a pipeline-only compilation with
      `workflow=None`.
- [ ] A skipped stage emits no gate and its gates do not trigger compatibility
      errors.
- [ ] Loop copies in both body formats retain typed pipeline gates and
      receive the same ordered combined checks with one validation per
      surviving base stage.
- [ ] Extend-stages use their own same-named workflow gates. An extend-stage
      with workflow gates on a script or planning-only body fails the same
      compatibility check as an original stage.
- [ ] Update the obsolete `gates: []` rejection case in
      `tests/pipeline/compiler/test_compile_flow_gates.py` to assert empty-list
      normalization and absence of emitted verify when both sources are empty.
      Keep raw verify rejection and cover raw gates on a programmatically
      constructed extend body.
- [ ] Raw unextracted `gates` and raw `verify` keys remain defensive structural
      errors.

### Run coordination and security

- [ ] `run_pipeline`'s public signature is unchanged.
- [ ] Effective global-agent resolution occurs before `compile_flow` and the
      new argument is passed as `str | None`.
- [ ] A mixed list patches only the env-declaring workflow step at its
      compiled index in both the returned model and the serialized flow.
      Cover duplicate labels, mixed script and AI steps, both verify forms,
      and loop copies, including a pipeline-only id that resembles a loop
      copy of another stage.
- [ ] The source boundary never reaches emitted YAML. Pipeline-only checks
      introduce no wrapper files, and wrapper-free runs touch no flow bytes
      during gate environment delivery.
- [ ] Run coordination preserves the existing container root, project name,
      launch environment precedence, and stage-wrapper behavior.
- [ ] Existing workflow env wrappers still re-inject exactly
      `ANTHROPIC_API_KEY` and `ANTHROPIC_BASE_URL` for a `claude` closure; no
      secret or authored env value appears in logs or errors.

### Documentation quality

- [ ] Compiler CODEMANIFEST describes current behavior rather than a changelog
      and keeps algorithms on `parse_dsl`/`compile_flow` where executed.
- [ ] `parse-dsl.md` and `compile-flow.md` are self-contained consumer guides
      with matching contract names and working examples.
- [ ] `run-pipeline.md` distinguishes pipeline prompt fallback from standalone
      workflow AI strictness and names all four global-agent consumers.
- [ ] `.goga/usages/cooks/afm.md` keeps engine-owned semantics intact and
      describes the complete current goga authoring stance.

### Mandatory implementation verification

- [ ] Run the complete `pytest` suites under `tests/pipeline/`; all pass.
- [ ] Run `ruff check`; it is clean.
- [ ] Treat any failure as an implementation blocker and record the actual
      command output rather than claiming success.
