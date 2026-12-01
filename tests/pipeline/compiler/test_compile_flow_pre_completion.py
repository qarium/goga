"""Logic tests for the ``compile_flow`` pre-completion correction budget.

Covers the computed ``pre_completion`` stage block — the correction budget
that lets the gate assistants (the gated ``finish`` attachments, compiled to
``trigger: pre_completion``) process more than one round of findings:

- the budget materializes as (gate-assistant count times 10) and rides only on
  stages carrying at least one gate assistant — advisory, checkpoints,
  message, and ungated-``finish`` attachments never count and never turn
  the key on (byte-identity for gate-assistant-free compiles);
- a pipeline-declared gate assistant emits the budget without any workflow
  (the two-surface rule of step 4.10);
- loop-expanded copies share one budget (uniform across copies);
- the budget slots between the memory keys and ``assistants`` in the
  canonical field order and serializes as the ordered ``max_failures`` map;
- the budget is independent of the verify settings — a stage carrying both
  emits ``pre_completion.max_failures`` and ``verify.max_failures`` side by
  side;
- the block is compiled-only: an authored ``pre_completion`` key in a stage
  body is a structural error naming the compiled origin.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from goga.pipeline.compiler import FlowPreCompletion, StructuralError, compile_flow
from goga.pipeline.workflow import WorkflowDocument, WorkflowExtendStage, parse_workflow

# Base STAGES-format pipeline-file for the tests — two stages.
_BASE_STAGES = (
    "name: demo\n"
    "description: Demo pipeline\n"
    "---\n"
    "build:\n"
    "  title: Build\n"
    "  prompt: Make\n"
    "review:\n"
    "  title: Review\n"
    "  prompt: Check\n"
)


def _compile(
    tmp_path: Path,
    pipeline_text: str,
    workflow_text: str | None = None,
) -> tuple[str, str]:
    """Write the pipeline (and optional workflow), compile, return (text, flow text)."""
    pipeline_path = tmp_path / "pipeline.yml"
    pipeline_path.write_text(pipeline_text)
    flow_path = tmp_path / "flow.yml"

    workflow = None
    if workflow_text is not None:
        workflow = parse_workflow(workflow_text)

    compile_flow(pipeline_path, flow_path, workflow=workflow)

    return workflow_text or "", flow_path.read_text()


def _compile_doc(tmp_path: Path, pipeline_text: str, workflow_text: str | None = None):
    """Compile and return the ``FlowDocument`` (the model side of the same run)."""
    pipeline_path = tmp_path / "pipeline.yml"
    pipeline_path.write_text(pipeline_text)
    flow_path = tmp_path / "flow.yml"

    workflow = parse_workflow(workflow_text) if workflow_text is not None else None
    _pipeline_doc, flow_doc = compile_flow(pipeline_path, flow_path, workflow=workflow)

    return flow_doc


class TestPreCompletionEmission:
    """The computed budget — presence, formula, surfaces, and slot."""

    def test_gated_finish_emits_budget_of_count_times_ten(self, tmp_path: Path) -> None:
        """One gate assistant materializes ``max_failures: 10`` in the canonical slot."""
        flow_doc = _compile_doc(
            tmp_path,
            _BASE_STAGES,
            "assistants:\n"
            "  reviewer:\n"
            "    prompt: Review.\n"
            "stages:\n"
            "  build:\n"
            "    assistants:\n"
            "      reviewer:\n"
            "        gate: true\n"
            "        when: finish\n",
        )

        stage = flow_doc.stages[0]

        assert stage.fields["pre_completion"] == FlowPreCompletion(max_failures=10)

        keys = list(stage.fields)

        assert keys.index("pre_completion") == keys.index("agents") + 1
        assert keys.index("assistants") == keys.index("pre_completion") + 1

    def test_two_gate_assistants_double_the_budget(self, tmp_path: Path) -> None:
        """Two gate assistants of one stage materialize ``max_failures: 20``."""
        _src, text = _compile(
            tmp_path,
            _BASE_STAGES,
            "assistants:\n"
            "  reviewer:\n"
            "    prompt: Review.\n"
            "  auditor:\n"
            "    prompt: Audit.\n"
            "stages:\n"
            "  build:\n"
            "    assistants:\n"
            "      reviewer:\n"
            "        gate: true\n"
            "        when: finish\n"
            "      auditor:\n"
            "        gate: true\n"
            "        when: finish\n",
        )

        assert "  pre_completion:\n    max_failures: 20\n" in text

    def test_mixed_attachments_count_only_pre_completion_entries(self, tmp_path: Path) -> None:
        """A required ``start``, an advisory ``checkpoints``, and an ungated ``finish`` never count."""
        flow_doc = _compile_doc(
            tmp_path,
            _BASE_STAGES,
            "assistants:\n"
            "  guard:\n"
            "    prompt: Guard.\n"
            "  watcher:\n"
            "    prompt: Watch.\n"
            "  reporter:\n"
            "    prompt: Report.\n"
            "  gatekeeper:\n"
            "    prompt: Gate.\n"
            "stages:\n"
            "  build:\n"
            "    assistants:\n"
            "      guard:\n"
            "        gate: true\n"
            "        when: start\n"
            "      watcher:\n"
            "        when: checkpoints\n"
            "      reporter:\n"
            "        when: finish\n"
            "      gatekeeper:\n"
            "        gate: true\n"
            "        when: finish\n",
        )

        # Only the gated ``finish`` (the pre-completion participant) counts —
        # the required ``start`` gate and the advisory engagements do not.
        assert flow_doc.stages[0].fields["pre_completion"] == FlowPreCompletion(max_failures=10)

    def test_budget_of_skipped_gate_assistant_stage_drops(self, tmp_path: Path) -> None:
        """A gate-assistant stage removed by ``skip: true`` never emits the budget."""
        _src, text = _compile(
            tmp_path,
            _BASE_STAGES,
            "assistants:\n"
            "  reviewer:\n"
            "    prompt: Review.\n"
            "stages:\n"
            "  build:\n"
            "    skip: true\n"
            "    assistants:\n"
            "      reviewer:\n"
            "        gate: true\n"
            "        when: finish\n",
        )

        assert "pre_completion" not in text

    def test_gate_assistant_free_stage_compiles_without_the_key(self, tmp_path: Path) -> None:
        """Attachments without a gated ``finish`` emit no budget — byte-identical stage blocks."""
        _src, text = _compile(
            tmp_path,
            _BASE_STAGES,
            "assistants:\n"
            "  watcher:\n"
            "    prompt: Watch.\n"
            "  reporter:\n"
            "    prompt: Report.\n"
            "  aide:\n"
            "    prompt: Aide.\n"
            "stages:\n"
            "  build:\n"
            "    assistants:\n"
            "      watcher:\n"
            "        when: checkpoints\n"
            "      reporter:\n"
            "        when: finish\n"
            "      aide:\n"
            "        when: message\n",
        )

        assert "pre_completion" not in text

    def test_pipeline_declared_gate_assistant_emits_budget_without_workflow(self, tmp_path: Path) -> None:
        """A pipeline stage-body declaration emits the budget with no workflow at all."""
        pipeline = (
            "name: demo\n"
            "description: Demo pipeline\n"
            "---\n"
            "build:\n"
            "  title: Build\n"
            "  prompt: Make\n"
            "  assistants:\n"
            "    reviewer:\n"
            "      prompt: Review.\n"
            "      when: finish\n"
            "      gate: true\n"
        )
        flow_doc = _compile_doc(tmp_path, pipeline)

        assert flow_doc.stages[0].fields["pre_completion"] == FlowPreCompletion(max_failures=10)

    def test_budget_uniform_across_loop_copies(self, tmp_path: Path) -> None:
        """Loop-expanded copies share the budget — one block per copy, one count per stage."""
        _src, text = _compile(
            tmp_path,
            _BASE_STAGES,
            "assistants:\n"
            "  reviewer:\n"
            "    prompt: Review.\n"
            "stages:\n"
            "  build:\n"
            "    loop: 3\n"
            "    assistants:\n"
            "      reviewer:\n"
            "        gate: true\n"
            "        when: finish\n",
        )

        assert text.count("  pre_completion:\n    max_failures: 10\n") == 3

    def test_budget_slots_after_memory_keys(self, tmp_path: Path) -> None:
        """The block slots between the memory keys and ``assistants`` (reflect present)."""
        flow_doc = _compile_doc(
            tmp_path,
            _BASE_STAGES,
            "memory:\n"
            "  path: shared.md\n"
            "  method: reflect\n"
            "assistants:\n"
            "  reviewer:\n"
            "    prompt: Review.\n"
            "stages:\n"
            "  build:\n"
            "    reflect:\n"
            "      file: build.md\n"
            "    assistants:\n"
            "      reviewer:\n"
            "        gate: true\n"
            "        when: finish\n",
        )

        keys = list(flow_doc.stages[0].fields)

        assert keys.index("reflect") < keys.index("pre_completion") < keys.index("assistants")

    def test_budget_coexists_with_verify_settings(self, tmp_path: Path) -> None:
        """The pre-completion budget and the verify settings are independent budgets."""
        _src, text = _compile(
            tmp_path,
            _BASE_STAGES,
            "assistants:\n"
            "  reviewer:\n"
            "    prompt: Review.\n"
            "gates:\n"
            "  max_iterations: 3\n"
            "stages:\n"
            "  build:\n"
            "    assistants:\n"
            "      reviewer:\n"
            "        gate: true\n"
            "        when: finish\n"
            "    gates:\n"
            "      - name: checks\n"
            "        script: make check\n",
        )

        # Both blocks ride the stage: the correction budget of the
        # pre-completion rounds and the verify retry bound are separate knobs.
        assert "  pre_completion:\n    max_failures: 10\n" in text
        assert "verify:\n" in text
        assert "    max_failures: 3\n" in text


class TestPreCompletionAuthoringGuard:
    """The compiled-only-key prohibition for the stage-body ``pre_completion`` key."""

    def test_authored_stage_body_key_is_structural_error(self, tmp_path: Path) -> None:
        """An authored ``pre_completion`` key in a stage body raises, naming the origin."""
        pipeline = (
            "name: demo\n"
            "description: Demo pipeline\n"
            "---\n"
            "build:\n"
            "  title: Build\n"
            "  prompt: Make\n"
            "  pre_completion:\n"
            "    max_failures: 5\n"
        )
        pipeline_path = tmp_path / "pipeline.yml"
        pipeline_path.write_text(pipeline)
        flow_path = tmp_path / "flow.yml"

        with pytest.raises(StructuralError) as excinfo:
            compile_flow(pipeline_path, flow_path)

        assert str(excinfo.value) == (
            "pre_completion key is forbidden in stage body; it is compiled from the stage's gate assistants"
        )

    def test_authored_extend_body_key_is_structural_error(self, tmp_path: Path) -> None:
        """An embedded extend-stage body hits the same prohibition (same ``_canonical_fields`` pass)."""
        pipeline_path = tmp_path / "pipeline.yml"
        pipeline_path.write_text(_BASE_STAGES)
        workflow = WorkflowDocument(
            extend={
                "extra": WorkflowExtendStage(
                    after=["build"],
                    body={"title": "Extra", "pre_completion": {"max_failures": 5}},
                ),
            },
        )

        with pytest.raises(
            StructuralError,
            match="pre_completion key is forbidden in stage body; it is compiled from the stage's gate assistants",
        ):
            compile_flow(pipeline_path, tmp_path / "flow.yml", workflow=workflow)
