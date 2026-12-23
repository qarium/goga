"""Contract and logic tests for the ``compile_flow`` gates emission (step 4.11).

Covers the gates half of the compiler: the stage's COMBINED check list —
the pipeline stage's own typed ``gates`` (the baseline prefix, parsed by
``parse_dsl`` pass 4b) followed by the effective workflow stage gates (the
extension suffix) in authored order, concatenated never merged — is
translated into the engine's stage-completion gate, the ``verify`` field of
the flow-file —

- one ``FlowVerifyStep`` per authored workflow ``WorkflowGateStep``, in
  authored order: ``script`` → ``run`` with the timeout materialized to
  ``1h`` when not authored; ``agent`` → ``command`` composed agent-aware —
  the ``claude`` agent composes the bare alias ``claude`` (the engine
  withholds the author's Claude credentials from any AI verifier whose
  command is not exactly ``claude``), every other agent composes the
  in-container wrapper path (no agent-name existence check, no host-side
  resolution); ``name``/``prompt``/an authored ``timeout`` carried
  verbatim; an AI step materializes no timeout default;
- one ``FlowVerifyStep`` per typed pipeline ``PipelineGateStep``, in
  authored order, BEFORE the workflow steps: ``script`` → ``run`` with the
  fixed pipeline-script default ``timeout: 1h``; ``prompt`` → ``command``
  composed agent-aware along the chain ``effective stage agent →
  ``global_agent`` → ``claude`` — the resolved ``claude`` composes the bare
  alias, every other value (including an accepted empty string) the wrapper
  path — with NO timeout. ``global_agent`` is caller-resolved and backs
  pipeline prompt checks only; a workflow AI step keeps its explicit-agent
  requirement;
- the source boundary rides on the gate in memory only:
  ``pipeline_step_count`` is the pipeline prefix length (the workflow check
  at authored index ``i`` occupies compiled index ``pipeline_step_count +
  i``) and ``workflow_stage_name`` is the base stage id exactly when a
  workflow stage contributed steps — never serialized;
- the settings ride on every stage with a nonempty combined list (including
  a pipeline-only stage) and only when the workflow-level ``gates`` block
  authored any key (``patience`` → ``review_patience``, ``max_iterations``
  → ``max_failures``, ``fresh_correction`` unchanged) — with no settings
  block authored the verify value is the list form;
- the settings block without effective steps is inert (no verify key
  anywhere, no error);
- the ``verify`` key occupies the canonical fields slot after ``assistants``
  and is uniform across every loop-expanded copy (the same gate object
  mapped onto every produced id — loop copies carry the combined list too);
- gates on a script stage and on a planning-only stage (translated agents
  exactly ``["planning"]``) are strict pre-run errors naming the stage
  SOURCE-NEUTRALLY (the bare stage id — a pipeline-only gate must fail with
  ``workflow=None`` too) — checked once per stage name on the original,
  after skip removal (the gates of a skipped stage drop silently);
- a degenerate check step fails the compile with the parser's message —
  authored files hit the parser's own checks first, but a programmatic
  model (the tool-contribution path bypasses ``parse_workflow`` /
  ``parse_dsl``) can reach the compiler with a degenerate step (a workflow
  step with both/neither of ``script``/``agent``, or a pipeline step with a
  degenerate payload), and the guard fires instead of composing a
  ``None``-agent wrapper path or emitting a ``run``+``prompt`` step the
  engine rejects at load;
- an empty gates list equals absence — authored emptiness normalizes at
  parse on BOTH sources, and an empty programmatic list (a tool
  contribution carries it verbatim through the overlay merge) emits no
  verify key and cannot clear the other source's checks;
- a stage failing both an attachment check (4.10) and a gates check (4.11)
  reports the attachment error — the emission order is deterministic (the
  single gates call runs after the branch);
- an authoring ``gates`` key and a raw ``verify`` key in a stage body
  (pipeline-file stage OR embedded extend-stage body) are strict compile
  errors — typed gates are legal on original stages only;
- an extend-stage authors its own workflow gates — no pipeline-gate
  inheritance;
- a gate-free pipeline compiles byte-identically (no verify key anywhere);
- the effective-override merge passes the stages-block gates explicitly —
  a stage carrying BOTH an extend-entry and a stages-block entry keeps its
  gate;
- output-side only — the source bodies and the ``PipelineDocument`` mirror
  stay untouched (the mirror keeps the typed source gates).
"""

from __future__ import annotations

import inspect
import re
from pathlib import Path

import pytest
import yaml
from goga.pipeline.compiler import (
    FlowVerify,
    FlowVerifyStep,
    PipelineDocument,
    PipelineGateStep,
    StructuralError,
    compile_flow,
    parse_dsl,
)
from goga.pipeline.compiler.compile_flow import (
    _CANONICAL_KEY_ORDER,
    _assemble_verify,
    _canonical_fields,
    _effective_overrides,
    _gates_emission,
    _verify_step_from_pipeline,
)
from goga.pipeline.workflow import (
    WorkflowDocument,
    WorkflowExtendStage,
    WorkflowGateStep,
    WorkflowStage,
    parse_workflow,
)

# Base STAGES-format pipeline-file for the compiler tests — three stages,
# verbatim from the design.
_BASE_STAGES = (
    "name: demo\n"
    "description: Demo pipeline\n"
    "---\n"
    "brainstorm:\n"
    "  title: Brainstorm\n"
    "  prompt: Think\n"
    "build:\n"
    "  title: Build\n"
    "  prompt: Make\n"
    "review:\n"
    "  title: Review\n"
    "  prompt: Check\n"
)

# Single gated build stage (STAGES format) — the pipeline prefix of the
# combined-list tests: one typed pipeline gate ``base``/``make check``.
_GATED_BUILD_STAGES = (
    "name: demo\n"
    "description: Demo pipeline\n"
    "---\n"
    "build:\n"
    "  title: Build\n"
    "  prompt: Make\n"
    "  gates:\n"
    "    - name: base\n"
    "      script: make check\n"
)

# The same stage in the PHASES list format — the loop-copy boundary test
# pins format-agnosticism.
_GATED_BUILD_PHASES = (
    "name: demo\n"
    "description: Demo pipeline\n"
    "---\n"
    "- name: build\n"
    "  title: Build\n"
    "  prompt: Make\n"
    "  gates:\n"
    "    - name: base\n"
    "      script: make check\n"
)

# Repeatable base — the byte-identical golden rides the repeat block so the
# guard covers the whole top-level emission too.
_BASE_STAGES_REPEATABLE = (
    "name: demo\n"
    "description: Demo pipeline\n"
    "repeatable: true\n"
    "---\n"
    "brainstorm:\n"
    "  title: Brainstorm\n"
    "  prompt: Think\n"
    "build:\n"
    "  title: Build\n"
    "  prompt: Make\n"
    "review:\n"
    "  title: Review\n"
    "  prompt: Check\n"
)

# The full-string golden of the gate-free compilation (captured against the
# pre-feature output in the REPL): a workflow carrying a top-level prompt, a
# repeat block, a per-stage agent override, and a notes instruction — every
# companion emission active, no gate anywhere. Byte-identical means exactly
# this text.
_GATE_FREE_GOLDEN = (
    "prompt: |-\n"
    "  Ship it.\n"
    "name: demo\n"
    "description: Demo pipeline\n"
    "repeat:\n"
    "  max_cycles: 3\n"
    "collaboration:\n"
    "  mode: assistants\n"
    "stages:\n"
    "- id: brainstorm\n"
    "  name: Brainstorm\n"
    "  prompt: Think\n"
    "  agents: [auto]\n"
    "- id: build\n"
    "  name: Build\n"
    "  command: /home/goga/bin/codex-as-claude.sh\n"
    "  prompt: Make\n"
    "  buttons:\n"
    "    deploy: Ship the artifact.\n"
    "  agents: [auto]\n"
    "- id: review\n"
    "  name: Review\n"
    "  prompt: Check\n"
    "  agents: [auto]\n"
)

_GATE_FREE_WORKFLOW = (
    "prompt: Ship it.\n"
    "repeat:\n"
    "  max_cycles: 3\n"
    "stages:\n"
    "  build:\n"
    "    agent: codex\n"
    "    notes:\n"
    "      deploy: Ship the artifact.\n"
)


def _compile(
    tmp_path: Path,
    pipeline_text: str,
    workflow_text: str | None = None,
    global_agent: str | None = None,
    workflow_doc: WorkflowDocument | None = None,
) -> tuple[PipelineDocument, object, str]:
    """Write the pipeline (and optional workflow), compile, return documents + text.

    Mirrors the ``_compile`` helper of ``test_compile_flow_memory.py``; the
    gates tests assert on the serialized text and on the returned
    ``FlowDocument`` stages. ``workflow_doc`` (a programmatic model,
    bypassing ``parse_workflow``) wins over ``workflow_text``.
    """
    pipeline_path = tmp_path / "pipeline.yml"
    pipeline_path.write_text(pipeline_text)
    flow_path = tmp_path / "flow.yml"

    workflow = workflow_doc

    if workflow is None and workflow_text is not None:
        workflow = parse_workflow(workflow_text)

    pipeline_doc, flow_doc = compile_flow(pipeline_path, flow_path, workflow=workflow, global_agent=global_agent)

    return pipeline_doc, flow_doc, flow_path.read_text()


class TestCompileFlowGatesContract:
    """Contract tests — the gates surface declared by the compiler CODEMANIFEST."""

    def test_compile_flow_signature_gains_global_agent(self) -> None:
        """``compile_flow`` gains the trailing ``global_agent`` parameter (default ``None``).

        The public parameter list becomes ``pipeline_path, flow_path, workflow,
        root_dir, project_name, global_agent`` — the caller-resolved effective
        global agent, consumed only by the pipeline prompt converter.
        """
        signature = inspect.signature(compile_flow)

        assert list(signature.parameters) == [
            "pipeline_path",
            "flow_path",
            "workflow",
            "root_dir",
            "project_name",
            "global_agent",
        ]
        for name in ("workflow", "root_dir", "project_name", "global_agent"):
            assert signature.parameters[name].default is None
        assert signature.parameters["pipeline_path"].default is inspect.Parameter.empty
        assert signature.parameters["flow_path"].default is inspect.Parameter.empty

    def test_gates_helpers_not_on_facade(self) -> None:
        """``_gates_emission`` & co. are module-internal, not facade names."""
        from goga.pipeline.compiler import __all__ as facade_all

        assert "_gates_emission" not in facade_all
        assert "_assemble_verify" not in facade_all

    def test_gates_helpers_exist_in_module(self) -> None:
        """The step-4.11 helpers exist with the contract shape."""
        assert callable(_gates_emission)
        assert callable(_assemble_verify)

    def test_canonical_key_order_ends_with_verify_slot(self) -> None:
        """``verify`` is the LAST canonical slot, immediately after ``assistants``."""
        assert _CANONICAL_KEY_ORDER[-1] == "verify"
        assert _CANONICAL_KEY_ORDER.index("verify") == _CANONICAL_KEY_ORDER.index("assistants") + 1
        assert _CANONICAL_KEY_ORDER.index("assistants") == _CANONICAL_KEY_ORDER.index("pre_completion") + 1

    def test_canonical_fields_accepts_verify_fields(self) -> None:
        """``_canonical_fields`` gains the trailing ``verify_fields`` parameter (default None)."""
        parameters = list(inspect.signature(_canonical_fields).parameters)

        assert parameters == ["body", "stage_name", "notes", "memory_fields", "assistants_fields", "verify_fields"]
        assert inspect.signature(_canonical_fields).parameters["verify_fields"].default is None


class TestCompileFlowGatesEmission:
    """Step 4.11 / 5 — the verify emission and its slot across the authored forms."""

    def test_gated_stage_compiles_verify_with_steps_and_materialized_timeout(self, tmp_path: Path) -> None:
        """A shell gate step compiles to the list form with the ``1h`` timeout default."""
        workflow_text = "stages:\n  build:\n    gates:\n      - name: compile\n        script: make all\n"
        _pipeline_doc, flow_doc, text = _compile(tmp_path, _BASE_STAGES, workflow_text)

        build_stage = next(stage for stage in flow_doc.stages if stage.id == "build")
        verify = build_stage.fields["verify"]

        assert "verify:\n" in text
        assert "  - name: compile\n" in text
        assert "    run: make all\n" in text
        assert "    timeout: 1h\n" in text
        assert text.index("verify:") > text.index("prompt:")
        assert "max_failures" not in text
        assert "steps:" not in text
        assert isinstance(verify, FlowVerify)
        assert verify.steps[0].name == "compile"
        assert verify.steps[0].run == "make all"
        assert verify.steps[0].command is None
        assert verify.steps[0].timeout == "1h"
        assert verify.max_failures is None
        assert verify.review_patience is None
        assert verify.fresh_correction is None

    def test_list_form_gate_script_compiles_to_joined_run(self, tmp_path: Path) -> None:
        """A list-form gate ``script`` compiles to the newline-joined multi-line ``run``.

        The parser joins the authored lines into one script string, so the
        emitted shell step carries the same multi-line payload a block
        scalar authors — serialized as a block literal.
        """
        workflow_text = (
            "stages:\n"
            "  build:\n"
            "    gates:\n"
            "      - name: checks\n"
            "        script:\n"
            "          - pytest ./\n"
            "          - ruff check .\n"
        )
        _pipeline_doc, flow_doc, text = _compile(tmp_path, _BASE_STAGES, workflow_text)

        build_stage = next(stage for stage in flow_doc.stages if stage.id == "build")
        verify = build_stage.fields["verify"]

        assert verify.steps[0].run == "pytest ./\nruff check ."
        assert "    run: |-\n      pytest ./\n      ruff check ." in text

    def test_ai_step_command_composed_from_agent_wrapper_path(self, tmp_path: Path) -> None:
        """An AI gate step composes the wrapper-path command and keeps its authored fields verbatim."""
        workflow_text = (
            "stages:\n"
            "  build:\n"
            "    gates:\n"
            "      - name: Check\n"
            "        agent: codex\n"
            "        prompt: Be strict.\n"
            "        timeout: 15m\n"
        )
        _pipeline_doc, _flow_doc, text = _compile(tmp_path, _BASE_STAGES, workflow_text)

        assert "- name: Check\n" in text
        assert "command: /home/goga/bin/codex-as-claude.sh\n" in text
        assert "timeout: 15m\n" in text
        assert "prompt: 'Be strict.'\n" in text or "prompt: Be strict.\n" in text
        # The authored timeout rides verbatim — the shell default never fires on an AI step.
        assert "timeout: 1h" not in text

    def test_ai_step_claude_agent_composes_bare_alias_command(self, tmp_path: Path) -> None:
        """A ``claude`` AI gate step composes the bare alias — the engine's verifier credential exception.

        The engine withholds the author's Claude credentials from any AI
        verifier whose command is not exactly ``claude``, so the wrapper-path
        form (which every other agent keeps) would never authenticate. The
        authored env map changes nothing here — it never reaches the emission
        (the gate wrapper delivery consumes it post-compile).
        """
        workflow_text = (
            "stages:\n"
            "  build:\n"
            "    gates:\n"
            "      - name: AI review\n"
            "        agent: claude\n"
            "        prompt: Check.\n"
            "        env:\n"
            "          REVIEW_STRICTNESS: strict\n"
        )
        _pipeline_doc, flow_doc, text = _compile(tmp_path, _BASE_STAGES, workflow_text)

        build_stage = next(stage for stage in flow_doc.stages if stage.id == "build")

        assert build_stage.fields["verify"].steps[0].command == "claude"
        assert "command: claude\n" in text
        assert "/home/goga/bin/claude-as-claude.sh" not in text
        assert "env:" not in text

    def test_ai_step_materializes_no_timeout_default(self, tmp_path: Path) -> None:
        """An AI gate step without an authored timeout carries no timeout key at all."""
        workflow_text = (
            "stages:\n  build:\n    gates:\n      - name: Review\n        agent: codex\n        prompt: Check.\n"
        )
        _pipeline_doc, _flow_doc, text = _compile(tmp_path, _BASE_STAGES, workflow_text)

        assert "timeout:" not in text

    def test_settings_block_authors_container_form_on_every_gated_stage(self, tmp_path: Path) -> None:
        """An authored settings key switches EVERY gated stage to the container form."""
        workflow_text = (
            "gates:\n"
            "  max_iterations: 2\n"
            "  fresh_correction: true\n"
            "stages:\n"
            "  brainstorm:\n"
            "    gates:\n"
            "      - name: unit\n"
            "        script: pytest -q\n"
            "  review:\n"
            "    gates:\n"
            "      - name: lint\n"
            "        script: ruff check .\n"
        )
        _pipeline_doc, _flow_doc, text = _compile(tmp_path, _BASE_STAGES, workflow_text)

        assert text.count("steps:\n") == 2
        assert "max_failures: 2\n" in text
        assert "fresh_correction: true\n" in text
        assert "review_patience" not in text

    def test_loop_expanded_copies_carry_the_same_gate(self, tmp_path: Path) -> None:
        """Every loop-expanded copy ``NAME-i`` carries its base's gate — uniform across copies."""
        workflow_text = "stages:\n  review:\n    loop: 2\n    gates:\n      - name: tests\n        script: pytest -q\n"
        _pipeline_doc, flow_doc, text = _compile(tmp_path, _BASE_STAGES, workflow_text)

        copies = [stage for stage in flow_doc.stages if stage.id.startswith("review")]

        assert text.count("verify:\n") == 2
        assert "- id: review-1\n" in text
        assert "- id: review-2\n" in text
        assert len(copies) == 2
        assert copies[0].fields["verify"] == copies[1].fields["verify"]

    def test_settings_block_alone_compiles_inert(self, tmp_path: Path) -> None:
        """A settings block without per-stage steps emits nothing — no verify key, no error."""
        _pipeline_doc, _flow_doc, text = _compile(tmp_path, _BASE_STAGES, "gates:\n  patience: 2\n")

        assert "verify" not in text

    def test_phases_gated_stage_carries_verify(self, tmp_path: Path) -> None:
        """The PHASES list body emits the gate identically — format-agnostic."""
        pipeline_text = "name: demo\ndescription: Demo pipeline\n---\n- name: build\n  title: Build\n  prompt: Make\n"
        workflow_text = "stages:\n  build:\n    gates:\n      - name: compile\n        script: make all\n"
        _pipeline_doc, flow_doc, text = _compile(tmp_path, pipeline_text, workflow_text)

        assert "verify:\n" in text
        assert flow_doc.stages[0].fields["verify"].steps[0].run == "make all"

    def test_pipeline_only_gates_compile_verify_in_order(self, tmp_path: Path) -> None:
        """A workflow-less compile emits the typed pipeline gates as the verify steps, in authored order.

        The pipeline checks are the baseline: a script step emits ``run``
        with the materialized ``1h`` timeout, a prompt step composes the bare
        ``claude`` alias (no agent tiers supplied). The original parsed step
        retains both typed source gates and carries no compiled verify.
        """
        pipeline_text = (
            "name: demo\n"
            "description: Demo pipeline\n"
            "---\n"
            "build:\n"
            "  title: Build\n"
            "  prompt: Make\n"
            "  gates:\n"
            "    - name: tests\n"
            "      script: pytest -q\n"
            "    - name: review\n"
            "      prompt: Review the change.\n"
        )
        pipeline_doc, flow_doc, text = _compile(tmp_path, pipeline_text)

        build_stage = next(stage for stage in flow_doc.stages if stage.id == "build")
        verify = build_stage.fields["verify"]

        assert verify.steps == [
            FlowVerifyStep(name="tests", run="pytest -q", timeout="1h"),
            FlowVerifyStep(name="review", command="claude", prompt="Review the change."),
        ]
        assert yaml.safe_load(text)["stages"][0]["verify"] == [
            {"name": "tests", "run": "pytest -q", "timeout": "1h"},
            {"name": "review", "command": "claude", "prompt": "Review the change."},
        ]

        build_step = next(step for step in pipeline_doc.body.steps if step.name == "build")
        assert build_step.gates == [
            PipelineGateStep(name="tests", script="pytest -q"),
            PipelineGateStep(name="review", prompt="Review the change."),
        ]
        assert "verify" not in build_step.body

    def test_combined_gates_pipeline_first_workflow_second(self, tmp_path: Path) -> None:
        """The combined list keeps the authored order — pipeline checks first, workflow checks second."""
        workflow_text = "stages:\n  build:\n    gates:\n      - name: wf\n        script: make verify\n"
        _pipeline_doc, flow_doc, text = _compile(tmp_path, _GATED_BUILD_STAGES, workflow_text)

        build_stage = next(stage for stage in flow_doc.stages if stage.id == "build")
        verify = build_stage.fields["verify"]

        assert [(g.name, g.run) for g in verify.steps] == [("base", "make check"), ("wf", "make verify")]
        assert verify.pipeline_step_count == 1
        assert verify.workflow_stage_name == "build"
        assert yaml.safe_load(text)["stages"][0]["verify"] == [
            {"name": "base", "run": "make check", "timeout": "1h"},
            {"name": "wf", "run": "make verify", "timeout": "1h"},
        ]

    def test_duplicate_names_remain_independent(self, tmp_path: Path) -> None:
        """Equal check labels stay independent entries — concatenated, never merged by name."""
        pipeline_text = (
            "name: demo\n"
            "description: Demo pipeline\n"
            "---\n"
            "build:\n"
            "  title: Build\n"
            "  prompt: Make\n"
            "  gates:\n"
            "    - name: checks\n"
            "      script: make check\n"
        )
        workflow_text = (
            "stages:\n"
            "  build:\n"
            "    gates:\n"
            "      - name: checks\n"
            "        script: make verify\n"
            "      - name: checks\n"
            "        script: make lint\n"
        )
        _pipeline_doc, flow_doc, _text = _compile(tmp_path, pipeline_text, workflow_text)

        verify = flow_doc.stages[0].fields["verify"]

        assert [(g.name, g.run) for g in verify.steps] == [
            ("checks", "make check"),
            ("checks", "make verify"),
            ("checks", "make lint"),
        ]
        assert verify.pipeline_step_count == 1

    @pytest.mark.parametrize(
        ("stage_agent", "global_agent", "command", "workflow_text"),
        [
            pytest.param(
                "reviewer",
                "coder",
                "/home/goga/bin/reviewer-as-claude.sh",
                "stages:\n  build:\n    agent: reviewer\n",
                id="stage-agent-first-tier",
            ),
            pytest.param(
                None,
                "coder",
                "/home/goga/bin/coder-as-claude.sh",
                None,
                id="global-agent-second-tier",
            ),
            pytest.param(
                None,
                None,
                "claude",
                None,
                id="claude-fallback-tier",
            ),
            pytest.param(
                "",
                "coder",
                "/home/goga/bin/-as-claude.sh",
                "stages:\n  build:\n    agent: ''\n",
                id="empty-stage-agent-is-a-value",
            ),
        ],
    )
    def test_pipeline_prompt_gate_agent_resolution_chain(
        self,
        tmp_path: Path,
        stage_agent: str | None,
        global_agent: str | None,
        command: str,
        workflow_text: str | None,
    ) -> None:
        """A pipeline prompt gate resolves its agent along the chain stage agent → global_agent → claude.

        The first non-``None`` tier wins (an accepted empty string IS a
        value and composes the wrapper path verbatim); the prompt form is
        timeout-free — no timeout key reaches the emitted mapping.
        """
        pipeline_text = (
            "name: demo\n"
            "description: Demo pipeline\n"
            "---\n"
            "build:\n"
            "  title: Build\n"
            "  prompt: Make\n"
            "  gates:\n"
            "    - name: review\n"
            "      prompt: Review the change.\n"
        )
        _pipeline_doc, flow_doc, text = _compile(tmp_path, pipeline_text, workflow_text, global_agent=global_agent)

        build_stage = next(stage for stage in flow_doc.stages if stage.id == "build")
        verify = build_stage.fields["verify"]

        assert verify.steps == [FlowVerifyStep(name="review", command=command, prompt="Review the change.")]
        serialized_verify = yaml.safe_load(text)["stages"][0]["verify"]
        assert "timeout" not in serialized_verify[0]

    def test_extend_stage_authors_own_workflow_gates_no_pipeline_inheritance(self, tmp_path: Path) -> None:
        """An extend-stage authors its own workflow gates — no pipeline-gate inheritance.

        The extend-step is constructed with ``gates=None``: harden's checks
        come only from the workflow entry under its own name (prefix 0,
        source ``harden``), while build keeps only its pipeline prefix
        (source ``None`` — no workflow stage entry under ``build``).
        """
        workflow_text = (
            "extend:\n"
            "  harden:\n"
            "    after:\n"
            "      - build\n"
            "    title: Harden\n"
            "stages:\n"
            "  harden:\n"
            "    gates:\n"
            "      - name: g\n"
            "        script: 'true'\n"
        )
        pipeline_doc, flow_doc, _text = _compile(tmp_path, _GATED_BUILD_STAGES, workflow_text)

        assert [s.name for s in pipeline_doc.body.steps] == ["build"]

        build_stage = next(stage for stage in flow_doc.stages if stage.id == "build")
        harden_stage = next(stage for stage in flow_doc.stages if stage.id == "harden")

        build_verify = build_stage.fields["verify"]
        assert [(g.name, g.run) for g in build_verify.steps] == [("base", "make check")]
        assert build_verify.pipeline_step_count == 1
        assert build_verify.workflow_stage_name is None

        harden_verify = harden_stage.fields["verify"]
        assert [(g.name, g.run) for g in harden_verify.steps] == [("g", "true")]
        assert harden_verify.pipeline_step_count == 0
        assert harden_verify.workflow_stage_name == "harden"

        assert harden_stage.depends_on == ["build"]

    def test_settings_apply_to_pipeline_only_gates(self, tmp_path: Path) -> None:
        """The workflow-level settings block applies to a stage with pipeline checks only."""
        workflow_text = "gates:\n  patience: 0\n  max_iterations: 3\n  fresh_correction: false\n"
        _pipeline_doc, flow_doc, text = _compile(tmp_path, _GATED_BUILD_STAGES, workflow_text)

        build_stage = next(stage for stage in flow_doc.stages if stage.id == "build")
        verify = build_stage.fields["verify"]

        serialized_verify = yaml.safe_load(text)["stages"][0]["verify"]
        assert list(serialized_verify) == ["steps", "max_failures", "review_patience", "fresh_correction"]
        assert serialized_verify["max_failures"] == 3
        assert serialized_verify["review_patience"] == 0
        assert serialized_verify["fresh_correction"] is False
        assert verify.fresh_correction is False

    @pytest.mark.parametrize(
        ("pipeline_text", "fmt_id"),
        [
            pytest.param(_GATED_BUILD_STAGES, "stages", id="stages-format"),
            pytest.param(_GATED_BUILD_PHASES, "phases", id="phases-format"),
        ],
    )
    def test_loop_copies_carry_combined_gate_and_boundary(
        self,
        tmp_path: Path,
        pipeline_text: str,
        fmt_id: str,
    ) -> None:
        """Every loop-expanded copy carries the combined check list and the same boundary."""
        workflow_text = "stages:\n  build:\n    loop: 2\n    gates:\n      - name: wf\n        script: make verify\n"
        _pipeline_doc, flow_doc, _text = _compile(tmp_path, pipeline_text, workflow_text)

        assert [s.id for s in flow_doc.stages] == ["build-1", "build-2"]
        assert flow_doc.stages[1].depends_on == ["build-1"]

        for stage in flow_doc.stages:
            verify = stage.fields["verify"]
            assert [(g.name, g.run) for g in verify.steps] == [("base", "make check"), ("wf", "make verify")]
            assert verify.pipeline_step_count == 1
            assert verify.workflow_stage_name == "build"

    def test_gate_free_pipeline_compiles_byte_identical(self, tmp_path: Path) -> None:
        """A gate-free pipeline compiles byte-identically — the golden survives the combined emission."""
        pipeline_path = tmp_path / "pipeline.yml"
        pipeline_path.write_text(_BASE_STAGES_REPEATABLE)
        flow_path = tmp_path / "flow.yml"

        pipeline_doc, flow_doc = compile_flow(
            pipeline_path,
            flow_path,
            workflow=parse_workflow(_GATE_FREE_WORKFLOW),
        )

        assert flow_path.read_bytes() == _GATE_FREE_GOLDEN.encode()
        assert all("verify" not in stage.fields for stage in flow_doc.stages)
        assert all(step.gates is None for step in pipeline_doc.body.steps)

    def test_global_agent_claude_composes_bare_alias(self, tmp_path: Path) -> None:
        """A ``global_agent`` of ``claude`` composes the bare alias for a pipeline prompt gate."""
        pipeline_text = (
            "name: demo\n"
            "description: Demo pipeline\n"
            "---\n"
            "build:\n"
            "  title: Build\n"
            "  prompt: Make\n"
            "  gates:\n"
            "    - name: review\n"
            "      prompt: Review\n"
        )
        _pipeline_doc, flow_doc, text = _compile(tmp_path, pipeline_text, global_agent="claude")

        build_stage = next(stage for stage in flow_doc.stages if stage.id == "build")
        verify = build_stage.fields["verify"]

        assert verify.steps == [FlowVerifyStep(name="review", command="claude", prompt="Review")]
        assert yaml.safe_load(text)["stages"][0]["verify"][0]["command"] == "claude"


class TestCompileFlowGatesRejections:
    """Step 4.11 — the gates cross-reference checks over the working body."""

    @pytest.mark.parametrize(
        ("pipeline_gate", "workflow", "duplicate_id"),
        [
            (True, None, "build"),
            (True, "stages: {build: {loop: 2}}", "build-1"),
            (False, "stages: {build: {gates: [{name: check, script: pytest}]}}", "build"),
        ],
    )
    def test_duplicate_phase_names_with_gates_fail_before_write(
        self, tmp_path: Path, pipeline_gate: bool, workflow: str | None, duplicate_id: str
    ) -> None:
        """An id shared by two phases would lose or misdirect the first phase's checks."""
        phases = [
            {"name": "build", "title": "First", "prompt": "Build"},
            {"name": "build", "title": "Second", "prompt": "Publish"},
        ]
        if pipeline_gate:
            phases[0]["gates"] = [{"name": "check", "script": "pytest"}]

        pipeline = "name: Demo\ndescription: Demo pipeline\n---\n" + yaml.safe_dump(phases)

        with pytest.raises(StructuralError, match=f"duplicate stage id '{duplicate_id}' from 'build'"):
            _compile(tmp_path, pipeline, workflow)

        assert not (tmp_path / "flow.yml").exists()

    def test_extend_cannot_reuse_a_gated_stage_id(self, tmp_path: Path) -> None:
        """An extension and an original stage cannot share a workflow check's target."""
        pipeline = (
            "name: Demo\ndescription: Demo pipeline\n---\na: {title: A, prompt: Do A}\nx: {title: X, prompt: Do X}\n"
        )
        workflow = "extend: {x: {after: [a], agent: codex}}\nstages: {x: {gates: [{name: g, script: pytest -q}]}}\n"

        with pytest.raises(StructuralError, match="duplicate stage id 'x' from 'x'"):
            _compile(tmp_path, pipeline, workflow)

        assert not (tmp_path / "flow.yml").exists()

    def test_duplicate_phase_names_without_gates_retain_existing_output(self, tmp_path: Path) -> None:
        """The gate address check leaves gate-free phase sequences alone."""
        pipeline = (
            "name: Demo\ndescription: Demo pipeline\n---\n"
            "- {name: build, title: First, prompt: Build}\n"
            "- {name: build, title: Second, prompt: Publish}\n"
        )

        _, _, text = _compile(tmp_path, pipeline)

        stages = yaml.safe_load(text)["stages"]
        assert [(stage["id"], stage["name"]) for stage in stages] == [("build", "First"), ("build", "Second")]
        assert all("verify" not in stage for stage in stages)

    @pytest.mark.parametrize("gated_stage", ["build", "build-2"])
    def test_gate_stage_id_collision_is_rejected(self, tmp_path: Path, gated_stage: str) -> None:
        """A loop copy must never share a gate address with an original stage."""
        body = {
            "build": {"title": "Build", "prompt": "Build the package."},
            "build-2": {"title": "Publish", "prompt": "Publish the package."},
        }
        body[gated_stage]["gates"] = [{"name": "test", "script": "make check"}]
        pipeline_path = tmp_path / "pipeline.yml"
        pipeline_path.write_text("name: Demo\ndescription: Demo pipeline\n---\n" + yaml.safe_dump(body))
        flow_path = tmp_path / "flow.yml"
        workflow = parse_workflow("stages:\n  build:\n    loop: 2\n")

        with pytest.raises(StructuralError, match="duplicate stage id 'build-2' from 'build', 'build-2'"):
            compile_flow(pipeline_path, flow_path, workflow=workflow)

        assert not flow_path.exists()

    def test_gates_on_script_stage_rejected(self, tmp_path: Path) -> None:
        """A gate on a stage compiling to a script stage is a strict error naming the stage."""
        pipeline_text = "name: T\ndescription: T\n---\ns:\n  title: S\n  script: make check\n"
        workflow_text = "stages:\n  s:\n    gates:\n      - name: g\n        script: pytest\n"

        with pytest.raises(
            StructuralError,
            match=re.escape("gates are forbidden on a script stage in s"),
        ):
            _compile(tmp_path, pipeline_text, workflow_text)

    @pytest.mark.parametrize(
        "roles_line",
        [
            pytest.param("  roles: [planner]\n", id="alias-planner"),
            pytest.param("  roles: [planning]\n", id="already-afm-planning"),
        ],
    )
    def test_gates_on_planning_only_stage_rejected(self, tmp_path: Path, roles_line: str) -> None:
        """A gate on a planning-only stage errors — the comparison is TRANSLATED (both role spellings)."""
        pipeline_text = "name: T\ndescription: T\n---\np:\n  title: P\n  prompt: Think\n" + roles_line
        workflow_text = "stages:\n  p:\n    gates:\n      - name: g\n        script: pytest\n"

        with pytest.raises(
            StructuralError,
            match=re.escape("gates are forbidden on a planning-only stage in p"),
        ):
            _compile(tmp_path, pipeline_text, workflow_text)

    @pytest.mark.parametrize(
        ("stage_body", "message"),
        [
            pytest.param(
                "  verify: make test\n",
                "verify key is forbidden in stage body; use gates in workflow.stages or a pipeline stage",
                id="verify",
            ),
        ],
    )
    def test_verify_key_forbidden_in_pipeline_stage_body(
        self,
        tmp_path: Path,
        stage_body: str,
        message: str,
    ) -> None:
        """A pipeline-file stage body rejects the compiled verify key with authoring guidance."""
        pipeline_text = (
            "name: demo\ndescription: Demo pipeline\n---\nbuild:\n  title: Build\n  prompt: Make\n" + stage_body
        )

        with pytest.raises(StructuralError, match=re.escape(message)):
            _compile(tmp_path, pipeline_text)

    def test_verify_key_forbidden_in_extend_body(self, tmp_path: Path) -> None:
        """An embedded extend-stage body hits the same prohibition (same ``_canonical_fields`` pass)."""
        pipeline_path = tmp_path / "pipeline.yml"
        pipeline_path.write_text(_BASE_STAGES)
        workflow = WorkflowDocument(
            extend={
                "extra": WorkflowExtendStage(
                    after=["build"],
                    body={"title": "Extra", "verify": "make test"},
                ),
            },
        )

        with pytest.raises(
            StructuralError,
            match=re.escape("verify key is forbidden in stage body; use gates in workflow.stages"),
        ):
            compile_flow(pipeline_path, tmp_path / "flow.yml", workflow=workflow)

    def test_gates_of_skipped_stage_drop_silently(self, tmp_path: Path) -> None:
        """A gate on a skipped stage never reaches the checks — it drops silently with the stage."""
        workflow_text = (
            "stages:\n  review:\n    skip: true\n    gates:\n      - name: tests\n        script: pytest -q\n"
        )
        _pipeline_doc, flow_doc, text = _compile(tmp_path, _BASE_STAGES, workflow_text)

        assert "verify" not in text
        assert all("verify" not in stage.fields for stage in flow_doc.stages)

    @pytest.mark.parametrize(
        "step",
        [
            pytest.param(lambda: WorkflowGateStep(name="g"), id="neither"),
            pytest.param(
                lambda: WorkflowGateStep(name="g", script="pytest", agent="codex"),
                id="both",
            ),
        ],
    )
    def test_degenerate_gate_step_rejected_defensively(self, tmp_path: Path, step) -> None:
        """A step carrying both or neither of ``script``/``agent`` fails the compile.

        Authored files hit the parser's own exclusivity check first; a
        PROGRAMMATIC workflow (a tool contribution rides the overlay merge
        without a parse) can reach the compiler with a degenerate step.
        The guard names the authoring site with the parser's message —
        never a wrapper path composed over a ``None`` agent.
        """
        pipeline_path = tmp_path / "pipeline.yml"
        pipeline_path.write_text(_BASE_STAGES)
        workflow = WorkflowDocument(stages={"build": WorkflowStage(gates=[step()])})

        with pytest.raises(
            StructuralError,
            match=re.escape("gates step must carry exactly one of script/agent in workflow.stages.build.gates[0]"),
        ):
            compile_flow(pipeline_path, tmp_path / "flow.yml", workflow=workflow)

    def test_prompt_on_script_gate_step_rejected_defensively(self, tmp_path: Path) -> None:
        """A script step carrying ``prompt`` fails the compile.

        Authored files hit the parser's own prompt binding first; a
        PROGRAMMATIC workflow (a tool contribution rides the overlay merge
        without a parse) can reach the compiler with the degenerate pair —
        the model types allow it (both are ``str | None``). The guard names
        the authoring site with the parser's message instead of emitting a
        ``run``+``prompt`` step the engine rejects at load (``prompt`` is
        valid on AI steps only).
        """
        pipeline_path = tmp_path / "pipeline.yml"
        pipeline_path.write_text(_BASE_STAGES)
        workflow = WorkflowDocument(
            stages={"build": WorkflowStage(gates=[WorkflowGateStep(name="g", script="pytest", prompt="Why?")])},
        )

        with pytest.raises(
            StructuralError,
            match=re.escape("prompt is forbidden on a script gate step in workflow.stages.build.gates[0]"),
        ):
            compile_flow(pipeline_path, tmp_path / "flow.yml", workflow=workflow)

    def test_attachment_error_precedes_gates_error(self, tmp_path: Path) -> None:
        """A stage failing both 4.10 and 4.11 reports the attachment error — deterministic order.

        The reconstruction tuple evaluates the attachments emission before
        the gates emission (the single gates call runs after the branch), so
        a script stage carrying both an assistant attachment and a gate
        fails with the attachment message.
        """
        pipeline_text = "name: T\ndescription: T\n---\ns:\n  title: S\n  script: make check\n"
        workflow_text = (
            "stages:\n"
            "  s:\n"
            "    assistants:\n"
            "      helper:\n"
            "        when: checkpoints\n"
            "        prompt: Help.\n"
            "    gates:\n"
            "      - name: g\n"
            "        script: pytest\n"
        )

        with pytest.raises(
            StructuralError,
            match=re.escape("assistant is forbidden on a script stage in workflow.stages.s: helper"),
        ):
            _compile(tmp_path, pipeline_text, workflow_text)

    def test_gates_on_script_stage_rejected_pipeline_only(self, tmp_path: Path) -> None:
        """A pipeline gate on a script stage fails with ``workflow=None`` too — the message is source-neutral."""
        pipeline_text = (
            "name: demo\n"
            "description: Demo pipeline\n"
            "---\n"
            "build:\n"
            "  title: Build\n"
            "  script: make all\n"
            "  gates:\n"
            "    - name: base\n"
            "      script: make check\n"
        )
        pipeline_path = tmp_path / "pipeline.yml"
        pipeline_path.write_text(pipeline_text)
        flow_path = tmp_path / "flow.yml"

        with pytest.raises(
            StructuralError,
            match=re.escape("gates are forbidden on a script stage in build"),
        ):
            compile_flow(pipeline_path, flow_path)

        assert not flow_path.exists()

    @pytest.mark.parametrize(
        "roles_line",
        [
            pytest.param("  roles: [planner]\n", id="alias-planner"),
            pytest.param("  roles: [planning]\n", id="already-afm-planning"),
        ],
    )
    def test_gates_on_planning_only_stage_rejected_combined(self, tmp_path: Path, roles_line: str) -> None:
        """A combined gate list on a planning-only stage errors — the message is source-neutral."""
        pipeline_text = (
            "name: demo\n"
            "description: Demo pipeline\n"
            "---\n"
            "build:\n"
            "  title: Build\n"
            "  prompt: Make\n" + roles_line + "  gates:\n"
            "    - name: base\n"
            "      script: make check\n"
        )
        workflow_text = "stages:\n  build:\n    gates:\n      - name: wf\n        script: make verify\n"
        pipeline_path = tmp_path / "pipeline.yml"
        pipeline_path.write_text(pipeline_text)
        flow_path = tmp_path / "flow.yml"

        with pytest.raises(
            StructuralError,
            match=re.escape("gates are forbidden on a planning-only stage in build"),
        ):
            compile_flow(pipeline_path, flow_path, workflow=parse_workflow(workflow_text))

        assert not flow_path.exists()

    @pytest.mark.parametrize(
        "values",
        [
            pytest.param({"script": ""}, id="empty-script"),
            pytest.param({}, id="neither"),
            pytest.param({"script": "", "prompt": "Review"}, id="both-empty-script"),
            pytest.param({"script": "make check", "prompt": "Review"}, id="both"),
            pytest.param({"prompt": 42}, id="non-str-prompt"),
        ],
    )
    def test_defensive_rejection_of_degenerate_programmatic_pipeline_step(self, values: dict) -> None:
        """A degenerate programmatic ``PipelineGateStep`` fails the pipeline-step conversion.

        The parser enforces exclusivity and the string grammars on authored
        files; the conversion re-checks both for a programmatic instance
        (a tool contribution can construct one directly). Both/absent fail
        the presence validation; an empty or non-str payload fails the
        string validation — the same error path names the same site.
        """
        step = PipelineGateStep(name="g", **values)

        with pytest.raises(
            StructuralError,
            match=re.escape("pipeline gate step must carry exactly one of script/prompt in stage build.gates[0]"),
        ):
            _verify_step_from_pipeline("build", 0, step, None, "claude")

    def test_raw_gates_key_in_extend_body_rejected(self, tmp_path: Path) -> None:
        """A raw ``gates`` key surviving into an extend-stage body is a compile error.

        Typed gates are legal on ORIGINAL stages only (the parser extracts
        them there); an extend body authors no gates — its checks come from
        the workflow entry under its own name.
        """
        pipeline_path = tmp_path / "pipeline.yml"
        pipeline_path.write_text(_GATED_BUILD_STAGES)
        flow_path = tmp_path / "flow.yml"
        workflow = WorkflowDocument(
            extend={"harden": WorkflowExtendStage(after=["build"], body={"title": "Harden", "gates": []})},
        )

        with pytest.raises(
            StructuralError,
            match=re.escape("gates key is forbidden in stage body; use gates in workflow.stages"),
        ):
            compile_flow(pipeline_path, flow_path, workflow=workflow)

        assert not flow_path.exists()

    def test_raw_verify_key_still_forbidden(self, tmp_path: Path) -> None:
        """A raw ``verify`` key stays in the verbatim body and the compile still rejects it.

        The parse keeps the raw key in the step body verbatim (pass 4b
        extracts only the typed ``gates``); the compiler's forbidden-key
        check rejects it as a compiled-only key.
        """
        text = (
            "name: demo\ndescription: Demo pipeline\n---\nbuild:\n  title: Build\n  prompt: Make\n  verify: make test\n"
        )
        pipeline_path = tmp_path / "pipeline.yml"
        pipeline_path.write_text(text)
        flow_path = tmp_path / "flow.yml"

        _header, _fmt, body = parse_dsl(text)

        assert body.steps[0].body["verify"] == "make test"

        with pytest.raises(
            StructuralError,
            match=re.escape("verify key is forbidden in stage body; use gates in workflow.stages"),
        ):
            compile_flow(pipeline_path, flow_path)

        assert not flow_path.exists()

    def test_workflow_ai_gate_never_uses_global_agent(self, tmp_path: Path) -> None:
        """A workflow AI gate without its own agent fails even when ``global_agent`` is supplied.

        ``global_agent`` backs pipeline prompt checks only — a workflow AI
        step keeps its explicit-agent requirement (the conversion guard fires
        before any command composition).
        """
        pipeline_path = tmp_path / "pipeline.yml"
        pipeline_path.write_text(_GATED_BUILD_STAGES)
        flow_path = tmp_path / "flow.yml"
        workflow = WorkflowDocument(
            stages={"build": WorkflowStage(gates=[WorkflowGateStep(name="wf", prompt="Review")])},
        )

        with pytest.raises(
            StructuralError,
            match=re.escape("gates step must carry exactly one of script/agent in workflow.stages.build.gates[0]"),
        ):
            compile_flow(pipeline_path, flow_path, workflow=workflow, global_agent="reviewer")

        assert not flow_path.exists()


class TestCompileFlowGatesEdge:
    """Edge cases — byte-identity, verbatim values, and the merged extend entry."""

    def test_gate_free_workflow_compiles_byte_identically(self, tmp_path: Path) -> None:
        """A workflow without gates compiles to exactly the pre-feature output (full-string golden)."""
        _pipeline_doc, _flow_doc, text = _compile(tmp_path, _BASE_STAGES_REPEATABLE, _GATE_FREE_WORKFLOW)

        assert text == _GATE_FREE_GOLDEN

    def test_malformed_timeout_passes_verbatim(self, tmp_path: Path) -> None:
        """A malformed gate timeout value passes verbatim — the grammar is engine-owned."""
        workflow_text = (
            "stages:\n  build:\n    gates:\n      - name: compile\n        script: make all\n        timeout: 30x\n"
        )
        _pipeline_doc, _flow_doc, text = _compile(tmp_path, _BASE_STAGES, workflow_text)

        assert "timeout: 30x" in text

    def test_empty_programmatic_gates_list_equals_absence(self, tmp_path: Path) -> None:
        """An empty gates list from a tool contribution emits nothing — empty equals absence.

        The parser normalizes authored emptiness to ``None``, but the
        overlay merge carries a tool's ``WorkflowStage(gates=[])``
        verbatim (``_is_set`` counts the empty list as authored). The
        emission guard treats the empty list exactly like absence: no
        verify key anywhere, and no spurious body check — a SCRIPT stage
        carrying an empty list is not a forbidden-gates error.
        """
        pipeline_text = (
            "name: demo\n"
            "description: Demo pipeline\n"
            "---\n"
            "build:\n"
            "  title: Build\n"
            "  prompt: Make\n"
            "check:\n"
            "  title: Check\n"
            "  script: make check\n"
        )
        pipeline_path = tmp_path / "pipeline.yml"
        pipeline_path.write_text(pipeline_text)
        flow_path = tmp_path / "flow.yml"
        workflow = WorkflowDocument(
            stages={
                "build": WorkflowStage(gates=[]),
                "check": WorkflowStage(gates=[]),
            },
        )

        _pipeline_doc, flow_doc = compile_flow(pipeline_path, flow_path, workflow=workflow)
        text = flow_path.read_text()

        assert "verify" not in text
        assert all("verify" not in stage.fields for stage in flow_doc.stages)

    def test_gates_pipeline_document_body_untouched(self, tmp_path: Path) -> None:
        """The ``PipelineDocument`` mirror keeps the authored body verbatim.

        No ``verify``/``gates`` key appears in the mirror's stage bodies —
        the gate lives only in ``FlowStage.fields`` (output-side only, the
        timeout-translation precedent).
        """
        workflow_text = "stages:\n  build:\n    gates:\n      - name: compile\n        script: make all\n"
        pipeline_doc, flow_doc, _text = _compile(tmp_path, _BASE_STAGES, workflow_text)

        build_step = next(step for step in pipeline_doc.body.steps if step.name == "build")
        build_stage = next(stage for stage in flow_doc.stages if stage.id == "build")

        assert "verify" not in build_step.body
        assert "gates" not in build_step.body
        assert "verify" in build_stage.fields

    def test_extend_plus_stages_entry_keeps_gate(self, tmp_path: Path) -> None:
        """A stage carrying BOTH an extend-entry and a stages-block entry keeps its gate."""
        pipeline_text = "name: demo\ndescription: Demo pipeline\n---\na:\n  title: A\n  prompt: Do A\n"
        workflow_text = (
            "extend:\n"
            "  x:\n"
            "    after:\n"
            "      - a\n"
            "    title: X\n"
            "    prompt: Do X\n"
            "    agent: codex\n"
            "stages:\n"
            "  x:\n"
            "    gates:\n"
            "      - name: g\n"
            "        script: pytest -q\n"
        )
        _pipeline_doc, flow_doc, text = _compile(tmp_path, pipeline_text, workflow_text)

        (x_stage,) = [stage for stage in flow_doc.stages if stage.id == "x"]

        assert "verify:" in text
        assert "command: /home/goga/bin/codex-as-claude.sh" in text
        assert "verify" in x_stage.fields

    def test_empty_pipeline_and_empty_workflow_lists_emit_no_verify(self, tmp_path: Path) -> None:
        """An empty list on BOTH sources emits nothing — empty equals absence on each side."""
        pipeline_text = (
            "name: demo\ndescription: Demo pipeline\n---\nbuild:\n  title: Build\n  prompt: Make\n  gates: []\n"
        )
        workflow_text = "stages:\n  build:\n    gates: []\n"
        pipeline_doc, flow_doc, text = _compile(tmp_path, pipeline_text, workflow_text)

        assert pipeline_doc.body.steps[0].gates is None
        assert "verify" not in flow_doc.stages[0].fields
        assert "verify" not in text

    @pytest.mark.parametrize(
        ("pipeline_gates_block", "workflow_gates_block", "expected", "prefix"),
        [
            pytest.param(
                "  gates: []\n",
                "    gates:\n      - name: wf\n        script: make verify\n",
                [("wf", "make verify")],
                0,
                id="pipeline-empty",
            ),
            pytest.param(
                "  gates:\n    - name: base\n      script: make check\n",
                "    gates: []\n",
                [("base", "make check")],
                1,
                id="workflow-empty",
            ),
        ],
    )
    def test_empty_source_does_not_replace_other_gate_steps(
        self,
        tmp_path: Path,
        pipeline_gates_block: str,
        workflow_gates_block: str,
        expected: list[tuple[str, str]],
        prefix: int,
    ) -> None:
        """An empty list on one source cannot clear the other source's checks."""
        pipeline_base = "name: demo\ndescription: Demo pipeline\n---\nbuild:\n  title: Build\n  prompt: Make\n"
        pipeline_text = pipeline_base + pipeline_gates_block
        workflow_text = "stages:\n  build:\n" + workflow_gates_block
        _pipeline_doc, flow_doc, text = _compile(tmp_path, pipeline_text, workflow_text)

        build_stage = flow_doc.stages[0]
        verify = build_stage.fields["verify"]

        assert [(g.name, g.run) for g in verify.steps] == expected
        assert verify.pipeline_step_count == prefix
        assert isinstance(yaml.safe_load(text)["stages"][0]["verify"], list)

    def test_skipped_stage_gate_drops_silently(self, tmp_path: Path) -> None:
        """A gated stage removed by skip drops its gate silently — no body check fires.

        The contradiction (a gate on a script stage) is resolved by the
        skip: the stage never reaches the emission, its dependents are
        reconnected, and the original parsed step keeps its typed gate.
        """
        pipeline_text = (
            "name: demo\n"
            "description: Demo pipeline\n"
            "---\n"
            "build:\n"
            "  title: Build\n"
            "  script: make all\n"
            "  gates:\n"
            "    - name: base\n"
            "      script: make check\n"
            "ship:\n"
            "  title: Ship\n"
            "  depends_on:\n"
            "    - build\n"
        )
        workflow_text = "stages:\n  build:\n    skip: true\n"
        pipeline_doc, flow_doc, _text = _compile(tmp_path, pipeline_text, workflow_text)

        assert [s.id for s in flow_doc.stages] == ["ship"]

        ship_stage = flow_doc.stages[0]
        assert "verify" not in ship_stage.fields
        assert "build" not in (ship_stage.depends_on or [])

        build_step = next(step for step in pipeline_doc.body.steps if step.name == "build")
        assert build_step.gates == [PipelineGateStep(name="base", script="make check")]


class TestCompileFlowGatesPlumbing:
    """Direct unit tests of the private step-4.11 helpers (the ``notes_by_id`` precedent)."""

    def test_effective_overrides_merged_branch_passes_gates(self) -> None:
        """A stage named in both ``extend`` and ``stages`` keeps its stages-block gates."""
        workflow = WorkflowDocument(
            stages={"x": WorkflowStage(gates=[WorkflowGateStep(name="g", script="pytest")])},
            extend={"x": WorkflowExtendStage(after=["y"], body={})},
        )

        effective = _effective_overrides(workflow)

        assert effective["x"].gates == [WorkflowGateStep(name="g", script="pytest")]

    def test_effective_overrides_extend_seeded_entry_carries_no_gates(self) -> None:
        """An extend-seeded entry carries the constructor default ``None`` — gates is stages-block-only."""
        workflow = WorkflowDocument(extend={"z": WorkflowExtendStage(after=["y"], body={})})

        effective = _effective_overrides(workflow)

        assert effective["z"].gates is None

    def test_assemble_verify_noop_on_none(self) -> None:
        """``None`` assembles nothing — an ungated stage carries no verify key."""
        source: dict[str, object] = {"prompt": "p"}

        _assemble_verify(source, None)

        assert source == {"prompt": "p"}

    def test_assemble_verify_assigns_the_gate(self) -> None:
        """A gate is assigned into the source — the canonical loop then slots it last."""
        source: dict[str, object] = {"prompt": "p"}
        verify = FlowVerify(steps=[])

        _assemble_verify(source, verify)

        assert source == {"prompt": "p", "verify": verify}
