# Parse DSL — goga/pipeline/compiler

## Overview

`parse_dsl` is the parsing half of the compilation pipeline, exposed
separately for advanced consumers. Use it when you need access to the
intermediate representation — e.g. to inspect the parsed DSL before
compilation, to apply custom transformations between parsing and
serialization, or to detect the body format programmatically. For the
common end-to-end case, prefer `compile_flow`.

## Usage

```python
from pathlib import Path
from goga.pipeline.compiler import parse_dsl

text = Path("/workspace/.goga/pipelines/feature-phases.yml").read_text()
header, fmt, body = parse_dsl(text)

print(header.name)  # "Goga feature"
print(header.description)  # "Feature implementation"
print(fmt)  # BodyFormat.PHASES or BodyFormat.STAGES
if header.roles is not None:
    print(header.roles.planner)  # inline override or None
for step in body.steps:
    print(step.name, step.title, step.gates)
```

## The header repeatable flag

The pipeline header accepts an optional strictly-bool `repeatable` key next
to `name`/`description`:

```yaml
name: Goga feature
description: Feature implementation
repeatable: true
---
```

- absent key or `repeatable: false` — the pipeline is not repeatable and
  compiles no `repeat` key;
- `repeatable: true` — the pipeline declares the cycle capability; the
  compiler then ALWAYS emits a `repeat` key (a workflow `repeat:` block
  supplies the authored tuning keys; otherwise the scalar `repeat: true`).

A non-bool value is a structural error "non-bool value in
header.repeatable". The flag never enters the flow-file directly — it is
the capability the compiled `repeat` directive is derived from; the cycle
tuning itself is authored in the workflow-file.

## The stage-body `assistants` map

A stage body (both body formats) may declare the stage's helper
assistants — a name-keyed map where each entry ships with the pipeline:

```yaml
---
- name: review
  title: Review
  prompt: Implement the feature
  assistants:
    auditor:
      prompt: Audit the diff.
      skills: [code-audit]
      when: finish
      gate: true
```

| Value key | Type | Default | Note |
|-----------|------|---------|------|
| `prompt` | str | — | the helper's instruction |
| `skills` | list[str] | — | the helper's own skills (delivered via the team member) |
| `when` | `start` \| `checkpoints` \| `finish` \| `message` | **required** | when the helper engages |
| `gate` | bool | `false` | `true` — the verdict must pass before the stage finishes |

Every declaration resolves content — `prompt` or `skills` must be
authored. The delivery keys `agent`, `env`, `delegate` are NOT part of
this vocabulary: authoring any of them is a structural error naming the
stage and the assistant — delivery is configured per project in the
workflow-file (`stages.<stage>.assistants.<name>`).

The parsed steps carry the declarations in a typed `assistants` field
(`PhaseStep`/`StageStep`); the key is extracted from the verbatim body.
The declarations attach to their own stage on EVERY run — with a
workflow-file or without one — and every loop-expanded copy carries
them. Assistants are forbidden on a stage whose body carries `script`
and on a planning-only stage. An `assistants` map in a workflow
extend-entry body is a structural error there (workflow-side rule).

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
    - name: checks
      script:
        - set -e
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

AFM uses the exit status of the joined shell script. The example uses
`set -e` to stop on the first failed command.

An empty `gates: []` equals absence and produces `step.gates is None`.
A non-list value such as `gates: null` raises `StructuralError` at
`stage <name>.gates`. Each malformed item raises `StructuralError` at
`stage <name>.gates[<i>]` with its zero-based index. This includes forbidden
or unknown keys, both or neither action key, and invalid action values
including null.

There is no top-level pipeline `gates` block. The unrelated boolean
`assistants.<assistant>.gate` keeps its own meaning. Parsing a gate does not
run it, choose its agent, or assign its timeout.

## YAML links and shared starting points

A pipeline-file parses as ONE YAML stream whose anchor registry survives
the `---` separator: declare an anchor in the header segment or in a
hidden body key (any top-level body key starting with `.`) and reuse it
in the body through aliases (`*name`) and merge keys (`<<:`).

```yaml
name: Goga feature
description: Feature implementation
.defaults: &stage_defaults
  skills:
    - goga-change
---
build:
  <<: *stage_defaults
  title: Build
verify:
  <<: *stage_defaults
  title: Verify
  depends_on: [build]
```

- Hidden declaration keys are dropped before stage assembly — a `.defaults`
  key is never a stage, whatever its content.
- A PHASES (list) body cannot carry a hidden top-level key — declare the
  anchor in the header segment instead; `<<:` merges work inside list
  items.
- Aliases keep sequential order: an alias authored before its anchor
  fails, and a duplicate anchor name across the segments fails too — both
  as the clean structural error "invalid YAML in pipeline-file".

## Parameters

- `text: str` — the full pipeline-file text (including the `---` separator
  and both segments).

## Return value

A 3-tuple:

- `header: PipelineHeader` — the parsed header (`name`, `description`,
  optional `roles: PipelineRoles | None`). `roles` is set to `None` when
  the header segment has no `roles:` block or an empty `roles:` mapping;
  otherwise it is a `PipelineRoles` instance whose three fixed-key fields
  (`planner`, `executor`, `reviewer`) carry inline prompt overrides or
  `None`.
- `fmt: BodyFormat` — the detected body format (`PHASES` for a list body,
  `STAGES` for a dict body).
- `body: PhasesBody | StagesBody` — the parsed body. Type matches `fmt`:
  `PhasesBody` when `fmt == BodyFormat.PHASES`, `StagesBody` otherwise.

## Side Effects

`parse_dsl` performs no file I/O. It takes a string and returns in-memory
objects. Pure (modulo exceptions).

## Preconditions

- The input must contain a `---` separator line. Files without it
  (already-afm format) raise "missing body separator".

## Errors

| Condition                                       | Exception                                 |
|-------------------------------------------------|-------------------------------------------|
| `---` separator missing                         | structural error "missing body separator" |
| Invalid YAML anywhere (incl. a broken alias or a duplicate anchor) | structural error "invalid YAML in pipeline-file" |
| Extra `---` line inside the body                | structural error "extra body separator" |
| Header missing `name` or `description`          | structural error "header missing name/description" |
| Legacy `agents` key in header                    | structural error "agents key is forbidden in header; use roles" |
| Unknown key in header `roles` block (incl. `summary`) | structural error "unknown role in header.roles: <key>; valid keys: planner, executor, reviewer" |
| Non-str value in header `roles.<key>`            | structural error "non-str value in header.roles.<key>" |
| Body shape is neither list nor dict             | structural error "unsupported body format" |
| Present `gates` value is not a list | `StructuralError` naming `stage <name>.gates` |
| Malformed gate item | `StructuralError` naming `stage <name>.gates[<i>]` |

`parse_dsl` does NOT raise on empty body — that check lives in `compile_flow`.
An absent `roles` block and an empty `roles:` mapping are both represented
as `roles = None` (no structural error). The legacy `agents` key in the
header is a structural error (never represented as None).

## Anti-patterns

- Do not expect `parse_dsl` to apply `depends_on` rules. The body it returns
  preserves source `depends_on` (or its absence) verbatim — the compiler
  applies position-based rules in `compile_flow`.
- Do not validate `depends_on` references through this routine. Dangling ids,
  cycles, and duplicates are afm's responsibility.
- Do not mutate the returned `PipelineHeader` or `PipelineRoles` — consumers
  treat them as read-only.
- `interactive` is NOT a header field, and parse_dsl does NOT touch it — it is
  an open-ended stage-body field carried verbatim in the body. The
  `communication` → `interactive` translation happens in `compile_flow`, not
  here.
- For the common end-to-end case, prefer `compile_flow` — it composes
  `parse_dsl` and `serialize_flow` correctly and applies the per-format
  `depends_on` rules.
