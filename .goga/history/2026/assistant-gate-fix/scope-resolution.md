# Scope Resolution Report

## Task Summary

Gate assistants — attachments authored with `gate: true` + `when: finish` on either authoring surface, compiled to AFM stage entries with `mode: required`, `trigger: pre_completion` — review the stage result in the engine's pre-completion rounds. The engine's default correction budget is `pre_completion.max_failures: 1` (one correction per attempt), so a stage's gate assistants effectively process only one round's worth of findings before the stage fails. AFM exposes a per-stage `pre_completion: {max_failures: N}` setting in the flow-file. The task: make the goga compiler set that limit to (number of the stage's gate assistants × 10).

## Candidate Cells

| Cell | Reason | Priority |
|---|---|---|
| goga/pipeline/compiler | Owns the emission of per-stage fields (`assistants`, `verify`) into the flow-file — the `pre_completion` block must be assembled here (canonical key order, `_canonical_fields`, collaboration emission) and serialized | runtime participation (highest) |
| goga/pipeline/workflow | Owns the authoring vocabulary (`WorkflowAssistant.gate`/`when`) — candidate for a new authoring key; the task requires none (the limit is computed, not authored) | manifest relevance (low) |
| goga/pipeline | Owns run coordination + `afm_config` engine-configuration writes — candidate in case the setting also lives in engine config | dependency check (low) |

## Included Dependencies

| Cell | Behavioral Relevance |
|---|---|
| goga/pipeline/workflow | The `WorkflowAssistant` model the compiler consumes (`gate`/`when` drive the trigger mapping) — read-only input; no behavioral change expected |

## Excluded Dependencies

| Cell | Exclusion Reason |
|---|---|
| goga/afm | Infrastructural-only subprocess wrapper over the `afm` binary; no data-flow participation in per-stage settings |
| goga/pipeline (afm_config) | The `pre_completion` setting is flow-file-only (stage-level); the engine-configuration `collaboration` block carries no such key — no change |
| goga/pipeline/hooks (amendments/overlay) | The overlay merge preserves the workflow model but adds no emission semantics; no behavioral participation |

## Usage Relationships

| Usage | Relevance |
|---|---|
| `.goga/usages/cooks/afm.md` | Documents the engine contract for stage keys — must record the per-stage `pre_completion` block and goga's stance |
| `.goga/usages/conventions.md` | Python code style, docstring and test layout rules for the implementation |
| `goga/pipeline/workflow/.usages/assistants.md` | Authoring vocabulary of attachments — checked; makes no compiled-output claims needing an update |
| `.goga/usages/cooks/beautiful_yaml.md` | Serialization parameters — the new block rides the SafeDumper defaults (plain scalars), no new representer |

## Semantic Participation Summary

`goga/pipeline/compiler` is the only cell with behavioral participation: it already assembles the per-stage `assistants` list (step 4.10) whose gated-`finish` entries carry `trigger: pre_completion`, and it owns the canonical field order and the serialization of stage fields. The limit derivation (count × 10) and the emission of the `pre_completion` block belong exactly there. `goga/pipeline/workflow` participates as the read-only source of the gate/when vocabulary. The engine (`afm`) owns every round semantic — goga only sets the budget knob.

## Final Investigation Scope

- `goga/pipeline/compiler` — `compile_flow.py` (canonical key order + stage assembly), `serialize_flow.py` (docstring contract), CODEMANIFEST, `tests/pipeline/compiler/*`
- `.goga/usages/cooks/afm.md` — engine contract + goga stance
- `docs/features/pipelines/workflows.md`, `docs/features/pipelines/pipeline-file.md` — user docs describing the gated-`finish` compiled behavior

## Scope Risks

- Over-scoping: adding an authoring key for the limit — not requested; the task fixes the formula at gate assistants × 10
- Under-scoping: the canonical key order is restated in many docstrings/CODEMANIFEST annotations/tests — every mention must stay consistent
- Byte-identity: attachment-free and gate-assistant-free workflows must compile byte-identically (the new key appears only on stages carrying at least one gated-`finish` attachment)

## Notes

- The count basis: attachments with `trigger == "pre_completion"` — by construction exactly the gated `finish` attachments (`_attachment_trigger`), i.e. the gate assistants that process findings in rounds. Non-`finish` gated assistants (e.g. required `start`) take no part in pre-completion rounds and must not inflate the count.
- The block is emitted with `max_failures` only; no other `pre_completion` keys exist in the engine contract.
