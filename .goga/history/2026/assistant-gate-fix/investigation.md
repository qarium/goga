# Trace Report

## Call Flow

```
compile_flow(pipeline_path, flow_path, workflow?, root_dir?, project_name?)
 ├─ parse_dsl → (PipelineHeader, BodyFormat, PhasesBody|StagesBody)
 ├─ [workflow path] _reconstruct_body(fmt, body, workflow)
 │    ├─ ... steps 4.1–4.9 ...
 │    ├─ _collaboration_emission (step 4.10)
 │    │    ├─ _pipeline_declaration_index(expanded, expanded_ids)
 │    │    ├─ _assistant_namespace(workflow, pipeline_decls)
 │    │    ├─ _assemble_stage_attachments(base, ids, effective, decls, bodies, declarations, catalog, warned)
 │    │    │    └─ _attachment_trigger(gate, when)  →  "pre_completion" ⇔ gate ∧ when=="finish"
 │    │    │       → list[FlowAssistant]  (assistants_by_id[produced_id])
 │    │    ├─ _team_members(workflow) + pipeline-declared members
 │    │    └─ _CollaborationEmission(block, team, assistants_by_id)
 │    └─ _gates_emission (step 4.11) → verify_by_id
 ├─ per step: _canonical_fields(body, name, notes=…, memory_fields=…,
 │                               assistants_fields=assistants_by_id.get(name),
 │                               verify_fields=verify_by_id.get(name))
 │    ├─ _reject_authoring_output_keys(body)          ← authoring prohibitions
 │    ├─ _inject_defaults / translations
 │    ├─ _assemble_buttons / _assemble_memory_keys
 │    ├─ _assemble_assistants(source, assistants_fields)   ← canonical slot after memory_use
 │    ├─ _assemble_verify(source, verify_fields)           ← canonical LAST slot
 │    └─ canonical-order loop (deep-copies each field)
 │         → FlowStage.fields
 └─ serialize_flow(doc)
      └─ _build_stage_repr(stage)
           ├─ "assistants" → [_assistant_repr(entry)]  (profile, title, instruction, mode, trigger)
           ├─ "verify"     → _verify_repr(gate)
           └─ other keys verbatim (SafeDumper defaults)
```

## Data Flow

Workflow-file `stages.<name>.assistants.<a>.{gate,when}` (and pipeline-file stage-body `assistants:<a>: {gate, when}`) → `WorkflowAssistant`/`PipelineAssistant` → `_assemble_stage_attachments` computes the effective gate/when per attachment → `_attachment_trigger` maps `gate=true ∧ when=finish` to `trigger: "pre_completion"` (mode `required`) → `FlowAssistant` list shared by every loop-expanded copy → `_canonical_fields(assistants_fields=…)` → `FlowStage.fields["assistants"]` → `_assistant_repr` → flow-file YAML → consumed by the `afm` engine (the only delivery channel; `run_pipeline` writes the text verbatim and `goga/afm.run_flow` launches `afm run` unchanged).

## Manifest Algorithm Mapping

| CODEMANIFEST contract | Code path |
|---|---|
| Step 4.10 — attachment assembly, gated finish → `pre_completion` trigger | `_collaboration_emission` → `_assemble_stage_attachments` → `_attachment_trigger` (compile_flow.py:200-217) |
| Stage assistants assembly — canonical slot after `memory_use`, uniform across loop copies | `_assemble_assistants` (compile_flow.py:426-442), called at compile_flow.py:728 |
| Canonical `FlowStage` fields order … memory_use, assistants, verify | `_CANONICAL_KEY_ORDER` (compile_flow.py:85-106) |
| Authoring prohibitions for compiled-only keys | `_reject_authoring_output_keys` (compile_flow.py:301-333) |
| Serializer emits stage fields as-is; assistants/verify rebuilt | `_build_stage_repr` (serialize_flow.py:218-260) |

## Cross-Cell Traversals

| Source Cell | Target Cell | Type | Path |
|---|---|---|---|
| goga/pipeline/compiler | goga/pipeline/workflow | data | imports `WorkflowAssistant`/`WorkflowStage`/`WorkflowDocument` — read-only instruction source |
| goga/pipeline/compiler | (external afm engine) | data | flow-file text — the single delivery channel |
| goga/pipeline (run_pipeline) | goga/pipeline/compiler | call | `compile_flow(...)` then writes flow text; no transformation of stage fields |

## Inconsistencies

| Type | Location | Expected | Actual |
|---|---|---|---|
| Missing emission | compile_flow.py / CODEMANIFEST collaboration section | A per-stage `pre_completion` correction budget so gate assistants can process more than one round of findings | No `pre_completion` key is emitted anywhere; the engine default `max_failures: 1` applies — one correction round per attempt |

No manifest↔code inconsistencies otherwise: the canonical order, the trigger mapping, and the serializer contract all match the implementation.

## Trace Graph

```
authoring (gate:true + when:finish)
        │ both surfaces
        ▼
_assemble_stage_attachments ──► FlowAssistant(trigger=pre_completion, mode=required) ─┐
                                                                                      │ per produced id
        _canonical_fields ◄──────────────────────────── assistants_by_id ─────────────┘
                │
                ├─ fields["assistants"]      (existing)
                └─ fields["pre_completion"]  (MISSING — the change site)
                                │
                                ▼
                     serialize_flow → flow.yml → afm engine
                     (engine: pre_completion.max_failures, default 1)
```

---

# Investigation Report

## Task Summary

Gate assistants (attachments with `gate: true` + `when: finish`, compiled to `mode: required`, `trigger: pre_completion`) review the stage result in the engine's pre-completion rounds. The engine's default correction budget `pre_completion.max_failures: 1` allows exactly one correction round per attempt, so gate assistants process only one round's worth of findings before the stage fails. AFM exposes the per-stage `pre_completion: {max_failures: N}` flow-file setting to raise that budget. The task: make the goga compiler emit it with the limit = (number of the stage's gate assistants × 10).

## Candidate Cells

| Cell | Reason | Priority |
|---|---|---|
| goga/pipeline/compiler | Owns attachment assembly, canonical field order, and serialization — the only emission site | highest |
| goga/pipeline/workflow | Read-only source of the gate/when vocabulary; no change | low |

## Tracing Summary

See Trace Report above. The gated-`finish` data already flows to `_canonical_fields` as `assistants_fields`; the trigger value `"pre_completion"` is computed by `_attachment_trigger` and carried on every `FlowAssistant` — the count basis is available exactly where the block must be assembled.

## Data Flow Analysis

The `pre_completion` block is a pure compiler-side derivation from the stage's effective attachment list: `count(entry.trigger == "pre_completion") × 10`. It is output-side only — `PipelineDocument` and the source bodies stay untouched (the established posture for every compiled key). The engine consumes it from the flow-file; `run_pipeline`/`goga/afm` transform nothing.

## Manifest Algorithm Analysis

- The manifest's collaboration-emission section defines the gated-finish → `pre_completion` trigger override and mandates "every field materialized", but defines no `pre_completion` block — the manifest must gain the emission rule (limit formula, presence condition, canonical slot, uniformity across loop copies, byte-identity otherwise).
- The canonical key order is stated 6+ times across the manifest and docstrings — every statement gains `pre_completion` in the slot before `assistants` (matching the engine's own documented example order).
- The compiled-only-key prohibition family (`agents`, `interactive`, `auto_run`, `buttons`, `reflect`/`memory_use`, `assistants`, `gates`/`verify`) extends to `pre_completion` — an authored stage-body key would otherwise ride the unknown-key passthrough and open a silent channel contradicting the computed limit.

## Affected Usages

| Usage | Cell | Classification | Reason |
|---|---|---|---|
| `.goga/usages/cooks/afm.md` | project-level (referenced by compiler) | DIRECTLY AFFECTED | Must document the per-stage `pre_completion` block contract and goga's stance (computed limit, gate assistants × 10) |
| `.goga/usages/conventions.md` | project-level | INDIRECTLY AFFECTED | Governs the new module/test style; no content change |
| `goga/pipeline/workflow/.usages/assistants.md` | goga/pipeline/workflow | NOT AFFECTED | Authoring vocabulary only; no compiled-output claims |
| `.goga/usages/cooks/beautiful_yaml.md` | project-level | NOT AFFECTED | The block rides existing dumper defaults |

## Rejected Hypotheses

1. **The limit could be authored via the workflow `gates` settings block** — rejected: `WorkflowGates.max_iterations` compiles to `verify.max_failures`, a separate budget (AFM: "The correction budget is separate from `verify.max_failures`"); the task names a computed limit, not an authoring key.
2. **The setting lives in the engine configuration (`afm_config`)** — rejected: the AFM collaboration config carries `limits.max_tasks` (a whole-run task budget), not a per-stage correction budget; the per-stage `pre_completion` block is flow-file-only.
3. **Count all gated attachments regardless of `when`** — rejected: `pre_completion.max_failures` governs only pre-completion rounds; a required `start`/`message` assistant takes no part in them, so counting it would inflate an inert number. The count basis is `trigger == "pre_completion"` (exactly the gated `finish` attachments — the gate assistants that process findings in rounds).
4. **Emit the block on every stage** — rejected: inert noise on stages without pre-completion attachments; violates the cell's byte-identity guarantee for unaffected workflows.

## Confirmed Root Cause

The compiler never emits a `pre_completion` block, so every gated stage runs with the engine default `max_failures: 1` — one correction round per attempt; findings beyond the first round's correction fail the stage. Evidence chain: `_attachment_trigger` (compile_flow.py:200-217) produces the `pre_completion` trigger; no code path emits a `pre_completion` key (grep over `goga/`); the engine contract (AFM docs + live `afm validate` on 2026-12-01: accepts `pre_completion: {max_failures: 20}`, rejects `-1` with "max_failures must not be negative" and `"x"` with "expected an integer") confirms the stage-level setting is the intended knob.

## Confidence Level

HIGH — deterministic causality: the missing emission site is identified, the count basis is already computed and carried on `FlowAssistant.trigger`, and the engine-side effect was verified against the live `afm` binary.

## Breaking Change Assessment

1. Existing call with same arguments produces different behavior? — **NO** for signatures/returns; the compiled flow-file gains a key ONLY on stages with gated-`finish` attachments (the requested change). Workflows without gate assistants compile byte-identically.
2. Existing file paths change? — **NO**.
3. Output format change? — **YES, by request**: a new `pre_completion: {max_failures: N}` key on gated stages. This is the task's deliverable, not a regression.
4. Return value semantics change? — **NO** (same tuple, same types; `FlowStage.fields` gains a key on gated stages).
5. Manifest-defined guarantees altered? — **NO** — the canonical-order and byte-identity guarantees are preserved and extended (manifest updated in the same change, per triple consistency).
6. Existing tests break? — **YES, locally and intentionally**: compile tests whose golden substrings span the insertion point (e.g. `test_compile_flow_collaboration.py` reflect→assistants adjacency assertions) must be updated; serializer tests that build `FlowDocument` directly are unaffected (derivation is compiler-side). Verified baseline: 786 compiler tests pass pre-change.

One strictness increase ships with the change (flagged for plan approval): an authored `pre_completion` key in a stage body becomes a structural error (the compiled-only-key prohibition family). Previously it rode the unknown-key passthrough silently — an undocumented channel that would now collide with the computed value.
