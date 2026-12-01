# compile_flow — pipeline-file → afm flow-file compiler

`compile_flow` compiles a goga DSL pipeline-file into an afm flow-file. It parses
and detects the body format, applies per-stage workflow overrides + loop-expansion
+ skip-removal, assembles each `FlowStage` in canonical key order, serializes via
`serialize_flow`, writes the flow-file, and returns (PipelineDocument, FlowDocument).

## Stage-body field translation (canonical order)

Output FlowDocument top-level keys, canonical order:
prompt, root_dir, name, description, repeat, memory, collaboration, team, stages.

Output FlowStage fields, canonical order:
interactive, auto_approve, auto_run, command, prompt, description, buttons, agents, supervisor,
supervisor_prompt, skills, script_before, script, script_after, script_timeout, reflect,
memory_use, pre_completion, assistants, verify, <unknown A-Z>.

Authoring key → output key (the authoring key is consumed, not passed through):
- communication → interactive (value true/false)
- trigger → auto_run (manual ⇒ auto_run: false; on_success/absent ⇒ no key)
- before_script → script_before
- script → script
- after_script → script_after
- timeout → script_timeout (verbatim str; requires script; omitempty)
- notes (workflow.stages.<name>) → buttons (map verbatim; slot right after
  description; omitempty)
- reflect (workflow.stages.<name>.reflect, reflect method) → reflect
  (map {file, mode}; slot right after script_timeout; omitempty)
- memory (workflow.stages.<name>.memory, alignment method) → memory_use
  (bool; True on a participating stage, explicit false on every
  non-participating one when the block is emitted; omitempty)
- roles → agents (via translate_role; default ["auto"] when absent/empty). In a body
  carrying `script`, NO agents key is emitted at all (afm rejects the combination) —
  neither the default nor a translated roles value — while the roles elements are still
  validated (a non-str element → structural error, same as without script)

An authoring auto_run key is rejected ("auto_run key is forbidden in stage body;
use trigger: manual") — auto_run is a runtime key, authored as trigger. An
authoring reflect or memory_use key is likewise rejected ("reflect key is
forbidden in stage body; use reflect in workflow.stages" / "memory_use key is
forbidden in stage body; use memory in workflow.stages") — the memory stage
keys are compiled exclusively from the workflow instructions.

## Repeat compilation (repeatable pipelines)

One rule, no exceptions: a repeatable pipeline ALWAYS compiles a `repeat`
key — without the key the engine starts no cycle.

| Workflow authoring | Compiled `repeat` |
|---|---|
| `repeat: {max_cycles: 3}` | `repeat: {max_cycles: 3}` |
| `repeat: {keep_runs: 5}` | `repeat: {keep_runs: 5}` |
| `repeat: {max_cycles: 3, keep_runs: 5}` | both keys, order `max_cycles, keep_runs` |
| no block / no workflow-file / `--no-workflow` | `repeat: true` |

- Authored keys only — goga materializes no defaults (`max_cycles: 0` and
  `keep_runs: 0` are authored values and compile verbatim).
- A workflow `repeat:` block on a non-repeatable pipeline is a compile-time
  structural error "workflow repeat block requires a repeatable pipeline;
  author repeatable: true in the pipeline header".
- The compiled `repeat` sits immediately after `description`, before
  `memory`.
- afm owns every cycle semantic (unlimited default cycles, `keep_runs: 2`
  default, stop-on-failed-cycle, pruning) — the compile path never
  duplicates them and the run stays a single `afm run`.

## trigger (stage-body: on_success | manual) & manual (workflow: bool)

`trigger` is a full stage-body field (pipeline-file stage or extend-stage body);
`manual` is a workflow stages-block instruction (strictly bool). Together they
control the manual (human-triggered) launch mode of a stage, compiled into the
afm per-stage key `auto_run: false`.

Stage body:

- `trigger: manual` → the flow stage carries `auto_run: false` in the canonical
  slot immediately after `auto_approve`
- `trigger: on_success` (explicit) or no trigger → no `auto_run` key
  (byte-identical output for pipelines without trigger/manual)
- any other value (incl. `on_failure`) → structural error "trigger must be one
  of: on_success, manual"
- authoring `auto_run` in a stage body → structural error "auto_run key is
  forbidden in stage body; use trigger: manual"

Workflow `stages.<name>.manual` (applied after embed and skip-removal):

| manual | Effect |
|--------|--------|
| (absent) | the stage body's trigger decides |
| `true` | force manual — `auto_run: false` over any trigger; idempotent on an already-manual stage (no error) |
| `false` | cancel the RESULTING manual state (pipeline-file body OR extend body) — the `auto_run` key disappears; on a non-manual stage → structural error "manual: false on non-manual stage <name>" |

Interactions:

- `skip: true` wins — the stage is removed entirely; trigger/manual never apply
- loop-expansion: every copy of a manual stage carries `auto_run: false`
- `PipelineDocument` is unaffected (output-side only; source bodies never mutated)

## notes (workflow directive: map str→str) → buttons (flow-file)

`notes` is a per-stage workflow instruction carrying note buttons — a map of
"note name → prompt text". The compiler translates it into the afm per-stage
key `buttons`.

- authoring source is SINGLE: `workflow.stages.<name>.notes`. An authoring
  `buttons` key in a stage body (pipeline-file stage or extend-stage body) is a
  structural error — "buttons key is forbidden in stage body; use notes in
  workflow.stages"
- a non-empty notes map assembles `buttons` (the map verbatim — keys and values
  unchanged) into the canonical slot immediately after `description`
- `notes: {}` (empty map) equals absence — no `buttons` key in the output
- `notes` applies per stage name to extend-stages as well (note buttons of a new
  stage are authored as `stages.<new-stage-name>.notes`; `notes` in an
  extend-entry is rejected by the workflow parser)
- loop-expanded copies carry the same `buttons`
- `skip: true` wins — the stage is removed before the notes application
- a name absent from both the pipeline body and the extend-stages raises the
  existing structural error "unknown stage name in workflow.stages: <name>"
- `PipelineDocument` is unaffected (output-side only; source bodies never mutated)
- interpretation of the buttons belongs to afm — the compiler only assembles and
  serializes the field

## approve (workflow directive: auto | plan | dialog)

`approve` is a per-stage / extend-entry workflow field — a declarative directive
with three accepted values: `auto`, `plan`, `dialog` (any other value, or a
non-str, is rejected by `parse_workflow` before compilation). For a stage whose
effective `approve` is set, the compiler reads the trigger fields from THAT
STAGE'S BODY (pipeline-file body for an existing stage; the extend-stage body for
an extend-stage) and applies up to two INDEPENDENT effects, each fired by its own
body trigger AND driven by its own subset of directives:

| Effect | Body trigger | Directives that drive it |
|--------|--------------|--------------------------|
| SUPPRESS interactive | communication: true (the communication→interactive translation is skipped; no interactive key; communication: false is unaffected → interactive: false) | auto, plan |
| EMIT auto_approve: true | roles contains planner (canonical slot next to interactive) | auto, dialog |

Directive → effects matrix:

| `approve`  | suppress interactive | emit auto_approve |
|------------|:--------------------:|:-----------------:|
| (absent)   | —                    | —                 |
| `auto`     | ✓                    | ✓                 |
| `plan`     | ✓                    | —                 |
| `dialog`   | —                    | ✓                 |

So `auto` drives BOTH effects; `plan` drives only the interactive suppression
(the communication effect — a `planner` stage does NOT emit `auto_approve`);
`dialog` drives only the `auto_approve` emission (the roles effect —
`communication: true` still becomes `interactive: true`). Each effect fires on
its own trigger AND its own directive subset; an effective `approve` whose subset
is empty, or whose trigger is absent, is a no-op. Effects apply uniformly to
every loop-expanded copy. The directive is read from the workflow; the triggers
from the body — the compiler joins them. PipelineDocument is unaffected
(output-side only).

## Stage script directives

before_script, script, after_script are stage-body directives that translate
(word-order reversal) to script_before, script, script_after. Each payload is
a string or the script's lines — a list:

```yaml
build:
  title: Build
  before_script: [echo prep1, echo prep2]
  script:
    - pytest ./
    - ruff check .
```

- a string payload passes verbatim
- a non-empty list of non-empty strings joins with newlines into ONE
  multi-line string — shell-identical to authoring the same text as a block
  scalar; the serializer emits the multi-line result as a block literal
- any other value → structural error "before_script|script|after_script must
  be a string or a non-empty list of non-empty strings in stage <name>"
  (the message names the authored key)

Structural error: a stage body that carries script together with prompt
and/or skills is rejected at compile time — "script is mutually exclusive with
prompt/skills in stage <name>". before_script/after_script are compatible
with prompt/skills/script (no error).

Structural error: a stage body that carries script together with a verbatim
`command` key is rejected at compile time — "script is mutually exclusive
with command in stage <name>". The stage action is one — the agent exec
target (`command`) or the script.

Structural error: a workflow stage-level agent instruction on a script stage
is rejected at compile time — "agent is forbidden on a script stage in
workflow.<name>: <agent>". A script stage runs its script; the workflow
agent override applies to agent stages only. before_script/after_script and
`timeout` stay compatible with the workflow agent override on non-script
stages.

## Stage timeout directive

`timeout` is a string stage-body directive (pipeline-file stage or extend-stage
body) translated to the afm per-stage key `script_timeout`.

- `timeout: "30m"` with `script` in the same body → the flow stage carries
  `script_timeout: 30m` in the canonical slot immediately after `script_after`
- a non-string value (int/bool/null/list/map) → structural error naming the stage
- `timeout` without `script` (before_script/after_script do not open the
  directive — script_timeout scopes to the script action) → structural error
  naming the stage
- the value passes verbatim — goga does not validate the Go duration grammar;
  a malformed string (e.g. "3 min") reaches the flow-file as-is and fails in
  afm at runtime
- the key is emitted only when authored (omitempty); a pipeline without
  `timeout` compiles byte-identically (no script_timeout key anywhere)
- direct authoring of `script_timeout` in a stage body is not forbidden
  (same stance as direct `script_before`); when both `timeout` and a direct
  `script_timeout` are authored, the translated `timeout` value wins
- loop-expanded copies inherit `script_timeout` verbatim; `PipelineDocument`
  is unaffected (output-side only)

## Gates compilation (`verify`)

A stage carrying authored check steps compiles a stage-level completion
gate — the engine `verify` field, in the canonical slot after `assistants`.

Translation (authored → engine):

| Authored | Emitted | Note |
|----------|---------|------|
| `script` | `run` | shell step; timeout materializes `1h` when not authored |
| `agent` | `command` | agent-aware: `claude` → the bare alias `claude` (the engine withholds the author's Claude credentials from any AI verifier whose command is not exactly the bare alias — the claude wrapper is invocation-shape, so the bare alias is protocol-equivalent and authenticates); any other agent → `/home/goga/bin/<agent>-as-claude.sh` — composed directly, no existence checks |
| `patience` | `review_patience` | settings, authored keys only |
| `max_iterations` | `max_failures` | settings, authored keys only |
| `fresh_correction` | `fresh_correction` | unchanged |
| `name`/`prompt`/authored `timeout` | same | verbatim |

- No workflow-level settings block → the gate is the steps alone (list
  form); any authored setting key → the container form (steps + settings).
  The settings block without per-stage steps is inert.
- Steps compile in authored order; every loop-expanded copy carries the
  same gate; a skipped stage emits nothing; an empty gates list equals
  absence (authored emptiness normalizes to `None` at parse, and the
  emission guard treats an empty programmatic list the same — no `verify`
  key, no body check).
- Pre-run strict errors (naming the stage): gates on a stage whose body
  carries `script`; gates on a planning-only stage (translated agents
  exactly `["planning"]`); an authoring `gates` or raw `verify` key in a
  stage body — `verify` is compiled-only, authored through
  `workflow.stages`. A check step carrying both or neither of
  `script`/`agent`, or carrying `prompt` alongside `script` (the engine
  accepts `prompt` on AI steps only), fails with the parser's message —
  authored files hit the parser first, but a programmatic workflow (a tool
  contribution) reaches the compiler unvalidated.
- Value grammar (durations, name text) passes verbatim — the engine
  reports malformed values at preflight. goga performs no cross-field
  checks of engine constraints and never executes or interprets the gate.
- A step's authored `env` map never reaches the emission (the engine's
  verify-step schema has no `env` field) — the compiler emits an
  env-carrying step exactly like an env-free one; the pipeline run
  coordination's gate wrapper generation delivers the env downstream (and
  re-injects the credential pair the engine withholds from the closure form
  of a `claude` step).
- A gate-free workflow compiles byte-identically.

## Collaboration emission

Collaboration compiles from both authoring surfaces — the workflow's
collaboration instructions and the pipeline-file stage-body
declarations — into three output surfaces:

- the top-level `collaboration` block is emitted into EVERY compiled flow
  — `mode: assistants` always, `max_depth` only when the workflow's
  `delegation:` block authors a depth; it sits between `memory` and
  `team`
- the `team` list is emitted from the workflow catalog in authored order,
  then the pipeline-declared members in pipeline body stage order
  (loop-expanded copies collapse to their base stage's first occurrence;
  vetoed and stage-skipped declarations never join) — omitted entirely
  when both sources are empty
- a stage emits its `assistants` list when it carries at least one
  effective attachment — the canonical slot after `pre_completion`; within
  the list, pipeline declarations first (authored order), then workflow
  entries (authored order); uniform across every loop-expanded copy; a
  skipped stage attaches nothing
- a stage carrying at least one gate assistant (a gated `finish` — the
  pre-completion review participant) also carries the computed correction
  budget `pre_completion: {max_failures: <gate assistants × 10>}` — the
  canonical slot between `memory_use` and `assistants`. The budget is
  computed, never authored: an authored `pre_completion` key in a stage
  body is a structural error ("pre_completion key is forbidden in stage
  body; it is compiled from the stage's gate assistants"). Only the
  pre-completion participants count (advisory, checkpoints, message, and
  ungated `finish` attachments never do); every loop-expanded copy carries
  the same budget; a stage with no gate assistant emits no key — a
  gate-assistant-free workflow compiles byte-identically

Compilation checks (structural errors naming the location): a name
collision across the effective namespace (catalog, inline, pipeline
declarations, overlay contributions); an attachment naming no member of
the namespace (a pipeline-declared name is visible only to its own
stage's entry); a missing `when` on an entry naming no pipeline
declaration of the stage; the same assistant name twice in one stage's
list; an attachment from any source on a stage whose translated body
carries `script`; an attachment from any source on a planning-only stage
(translated agents exactly `["planning"]`); a workflow declaration
resolving no effective prompt and no skills. The checks run over the
working body after skip removal and loop expansion, with or without a
workflow document. A workflow entry addressing a pipeline-declared name
of its own stage is a `{skip: true}` veto or an additive extension
(when/gate override with inheritance, prompt append with one blank line,
skills expand with deduplication, agent/env/delegate delivery
configuration).

## Key presence

Stages without approve, without notes, without script directives, without
communication/roles changes, and without a manual-effective trigger produce
no auto_approve / buttons / auto_run / script_* / script_timeout keys — those
keys appear only when their source directive is present.
