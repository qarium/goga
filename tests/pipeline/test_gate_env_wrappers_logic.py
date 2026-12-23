"""Logic tests of ``apply_gate_env_wrappers`` — the per-step gate env delivery scenarios."""

from __future__ import annotations

import difflib
import os
import stat
from pathlib import Path
from unittest import mock

import pytest
import yaml
from goga.pipeline import gate_env_wrappers
from goga.pipeline.compiler import FlowDocument, FlowStage, FlowVerify, FlowVerifyStep, compile_flow, serialize_flow
from goga.pipeline.gate_env_wrappers import apply_gate_env_wrappers
from goga.pipeline.workflow import WorkflowDocument, parse_workflow

# A STAGES pipeline-file with a gated stage, a loop-expanded stage, a gated
# stage whose verify section precedes a depends_on list, and a plain stage —
# the compile substrate of the delivery scenarios.
_PIPELINE_TEXT = """name: Deploy
description: d
---

build:
  title: Build

worker:
  title: Worker

ship:
  title: Ship
  depends_on: [build]

audit:
  title: Audit
"""


# A STAGES pipeline-file with one typed pipeline gate on ``build`` — the
# pipeline prefix of the real-compile lifecycle scenarios.
_GATED_PIPELINE_TEXT = """name: Deploy
description: d
---

build:
  title: Build
  gates:
    - name: base
      script: make check
"""

# A STAGES pipeline-file with an original stage literally named ``build-2`` —
# the id-lookalike substrate: no loop expansion, both stages gate-free.
_LOOKALIKE_PIPELINE_TEXT = """name: Deploy
description: d
---

build:
  title: Build

build-2:
  title: Rebuild
"""


@pytest.fixture
def wrapper_base(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Relocate the gate wrapper base into the tmp tree and return its path."""
    base = tmp_path / "goga-gate-env"
    monkeypatch.setattr(gate_env_wrappers, "_GATE_WRAPPER_BASE", base)

    return base


def _compile(tmp_path: Path, workflow_text: str) -> tuple[list[FlowStage], object, Path, str]:
    """Compile the fixture pipeline under ``workflow_text``; return stages, workflow, flow path, original text."""
    pipeline_path = tmp_path / "deploy.yml"
    pipeline_path.write_text(_PIPELINE_TEXT)

    flow_path = tmp_path / "flow.yml"
    workflow = parse_workflow(workflow_text)
    _, doc = compile_flow(pipeline_path, flow_path, workflow=workflow)

    return doc.stages, workflow, flow_path, flow_path.read_text()


def _compile_pipeline(
    tmp_path: Path,
    pipeline_text: str,
    workflow_text: str,
) -> tuple[list[FlowStage], WorkflowDocument, Path]:
    """Compile a stated pipeline text under a workflow through the real compiler.

    Args:
        tmp_path: The test's tmp tree — the pipeline and flow files land here.
        pipeline_text: The pipeline-file text (the design's general setup
            writes ``deploy.yml``).
        workflow_text: The workflow YAML parsed into the compile's workflow.

    Returns:
        The compiled flow stages, the parsed workflow, and the flow path.
    """
    pipeline_path = tmp_path / "deploy.yml"
    pipeline_path.write_text(pipeline_text)

    flow_path = tmp_path / "flow.yml"
    workflow = parse_workflow(workflow_text)
    _pipeline_doc, flow_doc = compile_flow(pipeline_path, flow_path, workflow=workflow)

    return flow_doc.stages, workflow, flow_path


def _deliver(
    tmp_path: Path,
    gates: dict[str, FlowVerify],
    workflow_text: str,
    *,
    write_flow: bool = True,
) -> tuple[list[FlowStage], WorkflowDocument, Path]:
    """Hand-build the compiled stages of a delivery scenario and write the flow.

    Args:
        tmp_path: The test's tmp tree — the flow file lands here.
        gates: The stage id → verify gate map; each stage carries exactly the
            ``verify`` field with the stated source boundary.
        workflow_text: The workflow YAML parsed into the delivery's workflow.
        write_flow: Serialize the gates into ``flow.yml`` — ``False`` supplies
            an absent path for a no-touch scenario.

    Returns:
        The stage list, the parsed workflow, and the flow path.
    """
    stages = [
        FlowStage(id=stage_id, name=stage_id, depends_on=None, fields={"verify": gate})
        for stage_id, gate in gates.items()
    ]
    flow_path = tmp_path / "flow.yml"

    if write_flow:
        flow_path.write_text(serialize_flow(FlowDocument(name="Deploy", description="d", stages=stages)))

    return stages, parse_workflow(workflow_text), flow_path


def _serialized_settings(text: str) -> list[str]:
    """Collect the container-form settings lines of a serialized flow text."""
    return [
        line
        for line in text.splitlines()
        if line.lstrip().startswith(("max_failures:", "review_patience:", "fresh_correction:"))
    ]


class TestClosureGeneration:
    """The generated sh closures carry the env layer and the authored payload."""

    def test_script_step_closure_exports_env_then_script(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """A script step's closure exports the env in authored order, then the script lines as-is."""
        stages, workflow, flow_path, _original = _compile(
            tmp_path,
            "stages:\n"
            "  build:\n"
            "    gates:\n"
            "      - name: tests\n"
            "        script: pytest -q\n"
            "        env:\n"
            "          FOO: bar\n"
            "          BAZ: qu x\n",
        )

        apply_gate_env_wrappers(stages, workflow, flow_path)

        wrapper = wrapper_base / "build+0+tests"
        assert wrapper.read_text() == "#!/bin/sh\nexport FOO=bar\nexport BAZ='qu x'\npytest -q\n"
        assert stat.S_IMODE(wrapper.stat().st_mode) == 0o700

    def test_agent_step_closure_exports_env_then_execs_wrapper(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """An agent step's closure exports the env, then execs the agent wrapper — the stage-env shape."""
        stages, workflow, flow_path, _original = _compile(
            tmp_path,
            "stages:\n"
            "  build:\n"
            "    gates:\n"
            "      - name: review\n"
            "        agent: codex\n"
            "        prompt: Review.\n"
            "        env:\n"
            "          MODEL: gpt\n",
        )

        apply_gate_env_wrappers(stages, workflow, flow_path)

        wrapper = wrapper_base / "build+0+review"
        assert wrapper.read_text() == '#!/bin/sh\nexport MODEL=gpt\nexec /home/goga/bin/codex-as-claude.sh "$@"\n'

    def test_wrapper_name_sanitized_for_unsafe_step_name(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """A step name that is not a safe file name flows through the shared sanitize helper."""
        stages, workflow, flow_path, _original = _compile(
            tmp_path,
            "stages:\n"
            "  build:\n"
            "    gates:\n"
            "      - name: unit tests\n"
            "        script: pytest\n"
            "        env:\n"
            "          E: '1'\n",
        )

        result = apply_gate_env_wrappers(stages, workflow, flow_path)

        step = result[0].fields["verify"].steps[0]
        wrapper = Path(step.run)

        assert wrapper.parent == wrapper_base
        assert wrapper.exists()
        assert "unit_tests-" in wrapper.name

    def test_two_env_steps_of_one_stage_get_distinct_wrappers(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """Steps sharing a stage never collide — the step index rides in the file name."""
        stages, workflow, flow_path, _original = _compile(
            tmp_path,
            "stages:\n"
            "  build:\n"
            "    gates:\n"
            "      - name: checks\n"
            "        script: pytest\n"
            "        env:\n"
            "          A: '1'\n"
            "      - name: checks\n"
            "        script: ruff check .\n"
            "        env:\n"
            "          B: '2'\n",
        )

        result = apply_gate_env_wrappers(stages, workflow, flow_path)

        first, second = result[0].fields["verify"].steps

        assert Path(first.run) != Path(second.run)
        assert Path(first.run).exists()
        assert Path(second.run).exists()

    def test_claude_agent_step_closure_reinjects_withheld_credentials(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """A claude AI step's closure re-injects the withheld pair beneath the authored env.

        The engine strips exactly ``ANTHROPIC_API_KEY``/``ANTHROPIC_BASE_URL``
        from any AI verifier whose command is not the bare alias ``claude``;
        the closure carries the captured pair again so the env-carrying
        reviewer authenticates, and the rebuilt step's command points at the
        wrapper.
        """
        stages, workflow, flow_path, _original = _compile(
            tmp_path,
            "stages:\n"
            "  build:\n"
            "    gates:\n"
            "      - name: review\n"
            "        agent: claude\n"
            "        prompt: Review.\n"
            "        env:\n"
            "          MODEL: opus\n",
        )

        with mock.patch.dict(
            os.environ,
            {"ANTHROPIC_API_KEY": "sk-test", "ANTHROPIC_BASE_URL": "https://proxy.example"},
        ):
            result = apply_gate_env_wrappers(stages, workflow, flow_path)

        wrapper = wrapper_base / "build+0+review"
        assert wrapper.read_text() == (
            "#!/bin/sh\n"
            "export ANTHROPIC_API_KEY=sk-test\n"
            "export ANTHROPIC_BASE_URL=https://proxy.example\n"
            "export MODEL=opus\n"
            'exec /home/goga/bin/claude-as-claude.sh "$@"\n'
        )
        assert result[0].fields["verify"].steps[0].command == str(wrapper)

    def test_claude_agent_step_authored_env_overrides_captured_pair(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """An authored ``ANTHROPIC_*`` value replaces the captured one — no duplicate export line.

        The per-step env layer sits above every global layer, so a key the
        author set never rides twice in the closure.
        """
        stages, workflow, flow_path, _original = _compile(
            tmp_path,
            "stages:\n"
            "  build:\n"
            "    gates:\n"
            "      - name: review\n"
            "        agent: claude\n"
            "        prompt: Review.\n"
            "        env:\n"
            "          ANTHROPIC_BASE_URL: https://own.example\n",
        )

        with mock.patch.dict(
            os.environ,
            {"ANTHROPIC_API_KEY": "sk-test", "ANTHROPIC_BASE_URL": "https://proxy.example"},
        ):
            apply_gate_env_wrappers(stages, workflow, flow_path)

        wrapper = wrapper_base / "build+0+review"
        assert wrapper.read_text() == (
            "#!/bin/sh\n"
            "export ANTHROPIC_API_KEY=sk-test\n"
            "export ANTHROPIC_BASE_URL=https://own.example\n"
            'exec /home/goga/bin/claude-as-claude.sh "$@"\n'
        )

    def test_claude_agent_step_without_pair_in_environment_skips_dead_lines(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """A process environment lacking the pair contributes no dead export lines.

        An environment that authenticates the stage agents elsewhere (no
        ambient ``ANTHROPIC_*`` variables) needs no re-injection — the
        closure keeps the plain authored-env shape.
        """
        stages, workflow, flow_path, _original = _compile(
            tmp_path,
            "stages:\n"
            "  build:\n"
            "    gates:\n"
            "      - name: review\n"
            "        agent: claude\n"
            "        prompt: Review.\n"
            "        env:\n"
            "          MODEL: opus\n",
        )

        with mock.patch.dict(os.environ, {}, clear=True):
            apply_gate_env_wrappers(stages, workflow, flow_path)

        wrapper = wrapper_base / "build+0+review"
        assert wrapper.read_text() == '#!/bin/sh\nexport MODEL=opus\nexec /home/goga/bin/claude-as-claude.sh "$@"\n'

    def test_non_claude_agent_step_closure_never_captures_credentials(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """A non-claude AI step's closure stays credential-free even with the pair ambient.

        The engine passes a non-claude agent's own auth environment through
        untouched, so only the ``claude`` form re-injects — this test pins the
        capture against a live ambient pair.
        """
        stages, workflow, flow_path, _original = _compile(
            tmp_path,
            "stages:\n"
            "  build:\n"
            "    gates:\n"
            "      - name: review\n"
            "        agent: codex\n"
            "        prompt: Review.\n"
            "        env:\n"
            "          MODEL: gpt\n",
        )

        with mock.patch.dict(
            os.environ, {"ANTHROPIC_API_KEY": "sk-test", "ANTHROPIC_BASE_URL": "https://proxy.example"}
        ):
            apply_gate_env_wrappers(stages, workflow, flow_path)

        wrapper = wrapper_base / "build+0+review"
        assert wrapper.read_text() == '#!/bin/sh\nexport MODEL=gpt\nexec /home/goga/bin/codex-as-claude.sh "$@"\n'


class TestVerifyStepPatch:
    """The targeted patch rewrites exactly the claimed steps' run/command fields."""

    def test_patches_only_the_claimed_script_step_line(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """An env step's run line is rewritten; a sibling env-free step and every other byte stay untouched."""
        stages, workflow, flow_path, original = _compile(
            tmp_path,
            "stages:\n"
            "  build:\n"
            "    gates:\n"
            "      - name: tests\n"
            "        script: pytest -q\n"
            "        env:\n"
            "          FOO: bar\n"
            "      - name: plain\n"
            "        script: echo ok\n",
        )

        apply_gate_env_wrappers(stages, workflow, flow_path)

        patched = flow_path.read_text()
        diff = [
            line
            for line in difflib.unified_diff(original.splitlines(), patched.splitlines(), lineterm="", n=0)
            if line[:1] in "+-" and line[:3] not in ("---", "+++")
        ]

        assert len(diff) == 2
        assert diff[0] == "-    run: pytest -q"
        assert diff[1].startswith("+    run: ")
        assert diff[1].endswith("/build+0+tests")

        document = yaml.safe_load(patched)
        steps = document["stages"][0]["verify"]

        assert [step["name"] for step in steps] == ["tests", "plain"]
        assert steps[0]["run"] == str(wrapper_base / "build+0+tests")
        assert steps[0]["timeout"] == "1h"
        assert steps[1]["run"] == "echo ok"

    def test_patches_agent_step_command_and_keeps_prompt_literal(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """An agent step's command line is rewritten; its prompt block literal stays byte-identical."""
        stages, workflow, flow_path, _original = _compile(
            tmp_path,
            "stages:\n"
            "  build:\n"
            "    gates:\n"
            "      - name: review\n"
            "        agent: codex\n"
            "        prompt: |\n"
            "          Review the diff.\n"
            "          run: never captures this line\n"
            "        env:\n"
            "          MODEL: gpt\n",
        )

        apply_gate_env_wrappers(stages, workflow, flow_path)

        patched = flow_path.read_text()

        assert "Review the diff.\n" in patched
        assert "run: never captures this line" in patched
        assert "/home/goga/bin/codex-as-claude.sh" not in patched

        document = yaml.safe_load(patched)
        step = document["stages"][0]["verify"][0]

        assert step["command"] == str(wrapper_base / "build+0+review")
        assert step["prompt"] == "Review the diff.\nrun: never captures this line\n"

    def test_multiline_script_value_replaced_whole(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """A block-literal run value — a paragraph break inside included — is consumed whole."""
        stages, workflow, flow_path, _original = _compile(
            tmp_path,
            "stages:\n"
            "  build:\n"
            "    gates:\n"
            "      - name: build-all\n"
            "        script: |\n"
            "          make all\n"
            "\n"
            "          make check\n"
            "        timeout: 30m\n"
            "        env:\n"
            "          MULTI: 'yes'\n",
        )

        apply_gate_env_wrappers(stages, workflow, flow_path)

        document = yaml.safe_load(flow_path.read_text())
        step = document["stages"][0]["verify"][0]

        assert step["run"] == str(wrapper_base / "build+0+build-all")
        assert step["timeout"] == "30m"
        assert "make check" not in flow_path.read_text()

    def test_container_form_entries_patched_at_deeper_indent(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """Under the container form (settings authored) the nested entries patch identically."""
        stages, workflow, flow_path, _original = _compile(
            tmp_path,
            "gates:\n"
            "  max_iterations: 2\n"
            "stages:\n"
            "  build:\n"
            "    gates:\n"
            "      - name: tests\n"
            "        script: pytest -q\n"
            "        env:\n"
            "          FOO: bar\n",
        )

        apply_gate_env_wrappers(stages, workflow, flow_path)

        document = yaml.safe_load(flow_path.read_text())
        gate = document["stages"][0]["verify"]

        assert gate["max_failures"] == 2
        assert gate["steps"][0]["run"] == str(wrapper_base / "build+0+tests")

    def test_verify_before_depends_on_tail_patches_cleanly(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """A claimed stage whose verify precedes a depends_on list patches without touching the list."""
        stages, workflow, flow_path, _original = _compile(
            tmp_path,
            "stages:\n"
            "  ship:\n"
            "    gates:\n"
            "      - name: audit\n"
            "        script: ./audit.sh\n"
            "        env:\n"
            "          AUDIT: strict\n",
        )

        apply_gate_env_wrappers(stages, workflow, flow_path)

        document = yaml.safe_load(flow_path.read_text())
        ship = next(stage for stage in document["stages"] if stage["id"] == "ship")

        assert ship["depends_on"] == ["build"]
        assert ship["verify"][0]["run"] == str(wrapper_base / "ship+0+audit")

    def test_loop_expanded_copies_each_claimed_with_own_wrapper(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """Every loop copy descended from a gated stage receives its own closure of the same env."""
        stages, workflow, flow_path, _original = _compile(
            tmp_path,
            "stages:\n"
            "  worker:\n"
            "    loop: 2\n"
            "    gates:\n"
            "      - name: tests\n"
            "        script: pytest\n"
            "        env:\n"
            "          W: '1'\n",
        )

        result = apply_gate_env_wrappers(stages, workflow, flow_path)

        document = yaml.safe_load(flow_path.read_text())
        by_id = {stage["id"]: stage for stage in document["stages"]}

        assert by_id["worker-1"]["verify"][0]["run"] == str(wrapper_base / "worker-1+0+tests")
        assert by_id["worker-2"]["verify"][0]["run"] == str(wrapper_base / "worker-2+0+tests")

        closures = {
            Path(step.run).read_text()
            for stage in result
            if "verify" in stage.fields
            for step in stage.fields["verify"].steps
        }

        assert closures == {"#!/bin/sh\nexport W=1\npytest\n"}


class TestInMemoryRebuild:
    """The returned stage list rebuilds exactly the claimed stages' verify gates."""

    def test_claimed_stage_rebuilt_others_same_objects(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """A claimed stage is a new object with a rebuilt gate; env-free stages are the SAME objects."""
        stages, workflow, flow_path, _original = _compile(
            tmp_path,
            "stages:\n"
            "  build:\n"
            "    gates:\n"
            "      - name: tests\n"
            "        script: pytest\n"
            "        env:\n"
            "          F: v\n"
            "  audit:\n"
            "    gates:\n"
            "      - name: lint\n"
            "        script: ruff check .\n",
        )

        result = apply_gate_env_wrappers(stages, workflow, flow_path)
        original_by_id = {stage.id: stage for stage in stages}
        result_by_id = {stage.id: stage for stage in result}

        assert result_by_id["build"] is not original_by_id["build"]
        assert result_by_id["audit"] is original_by_id["audit"]

        gate = result_by_id["build"].fields["verify"]

        assert isinstance(gate, FlowVerify)
        assert gate.steps[0] == FlowVerifyStep(name="tests", run=str(wrapper_base / "build+0+tests"), timeout="1h")
        assert original_by_id["build"].fields["verify"].steps[0].run == "pytest"

    def test_container_settings_carried_onto_the_rebuilt_gate(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """The rebuilt FlowVerify carries the compiled settings verbatim."""
        stages, workflow, flow_path, _original = _compile(
            tmp_path,
            "gates: {patience: 1, max_iterations: 3, fresh_correction: false}\n"
            "stages:\n"
            "  build:\n"
            "    gates:\n"
            "      - name: tests\n"
            "        script: pytest\n"
            "        env:\n"
            "          F: v\n",
        )

        result = apply_gate_env_wrappers(stages, workflow, flow_path)
        gate = result[0].fields["verify"]

        assert gate.max_failures == 3
        assert gate.review_patience == 1
        assert gate.fresh_correction is False


class TestClaimsAndInvariants:
    """The claim resolution and the env-free invariants."""

    def test_gated_but_env_free_stage_not_claimed(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """A stage with gates but no step env maps is untouched — byte-identical output, no closures."""
        stages, workflow, flow_path, original = _compile(
            tmp_path,
            "stages:\n"
            "  build:\n"
            "    gates:\n"
            "      - name: tests\n"
            "        script: pytest\n"
            "      - name: empty\n"
            "        script: echo ok\n"
            "        env: {}\n",
        )

        result = apply_gate_env_wrappers(stages, workflow, flow_path)

        assert result == stages
        assert flow_path.read_text() == original
        assert not wrapper_base.exists()

    def test_no_gate_env_workflow_never_reads_the_flow_file(self, tmp_path: Path) -> None:
        """Without claims the flow-file is neither read nor written — a missing path cannot abort the run."""
        stages, workflow, _flow_path, _original = _compile(
            tmp_path,
            "stages:\n  build:\n    prompt: x\n",
        )

        result = apply_gate_env_wrappers(stages, workflow, tmp_path / "missing.yml")

        assert result == stages

    def test_none_workflow_returns_input_unchanged(self, tmp_path: Path) -> None:
        """A None workflow (no workflow resolved) wraps nothing."""
        stages, _workflow, _flow_path, _original = _compile(tmp_path, "stages:\n  build:\n    prompt: x\n")

        result = apply_gate_env_wrappers(stages, None, tmp_path / "missing.yml")

        assert result == stages

    def test_illegal_env_name_rejected_before_any_file_written(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """A non-POSIX env key raises naming the stage, step, and key — before any wrapper file exists."""
        stages, workflow, flow_path, original = _compile(
            tmp_path,
            "stages:\n"
            "  build:\n"
            "    gates:\n"
            "      - name: good\n"
            "        script: echo ok\n"
            "        env:\n"
            "          FINE: '1'\n"
            "      - name: bad\n"
            "        script: echo bad\n"
            "        env:\n"
            "          BAD-KEY: '2'\n",
        )

        with pytest.raises(ValueError, match="invalid environment variable name in the build stage gate bad env"):
            apply_gate_env_wrappers(stages, workflow, flow_path)

        assert not wrapper_base.exists()
        assert flow_path.read_text() == original


class TestSourceBoundaryDelivery:
    """The recorded source boundary selects the claims and addresses the workflow suffix."""

    def test_mixed_gate_env_patches_only_workflow_suffix(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """Only the env-carrying workflow suffix entries patch; the pipeline prefix stays verbatim."""
        gate = FlowVerify(
            steps=[
                FlowVerifyStep(name="checks", run="make check", timeout="1h"),
                FlowVerifyStep(name="checks", run="make lint", timeout="1h"),
                FlowVerifyStep(name="checks", run="make verify", timeout="1h"),
                FlowVerifyStep(name="checks", command="claude", prompt="Review"),
            ],
            pipeline_step_count=1,
            workflow_stage_name="build",
        )
        stages, workflow, flow_path = _deliver(
            tmp_path,
            {"build": gate},
            "stages:\n"
            "  build:\n"
            "    gates:\n"
            "      - name: checks\n"
            "        script: make lint\n"
            "      - name: checks\n"
            "        script: make verify\n"
            "        env:\n"
            "          A: '1'\n"
            "      - name: checks\n"
            "        agent: claude\n"
            "        prompt: Review\n"
            "        env:\n"
            "          B: '2'\n",
        )

        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-fixture"}, clear=True):
            result = apply_gate_env_wrappers(stages, workflow, flow_path)

        rebuilt_gate = result[0].fields["verify"]
        rebuilt = rebuilt_gate.steps

        assert rebuilt[0] is gate.steps[0]
        assert rebuilt[1] is gate.steps[1]
        assert rebuilt[2].run == str(wrapper_base / "build+1+checks")
        assert rebuilt[3].command == str(wrapper_base / "build+2+checks")
        assert rebuilt[3].prompt == "Review"
        assert (rebuilt_gate.pipeline_step_count, rebuilt_gate.workflow_stage_name) == (1, "build")

        document = yaml.safe_load(flow_path.read_text())
        serialized = document["stages"][0]["verify"]

        assert serialized[0]["run"] == "make check"
        assert serialized[1]["run"] == "make lint"
        assert serialized[2]["run"] == str(wrapper_base / "build+1+checks")
        assert serialized[3]["command"] == str(wrapper_base / "build+2+checks")

        script_closure = (wrapper_base / "build+1+checks").read_text()

        assert "export A=1" in script_closure
        assert "make verify" in script_closure

        ai_closure = (wrapper_base / "build+2+checks").read_text()

        assert ai_closure == (
            '#!/bin/sh\nexport ANTHROPIC_API_KEY=sk-fixture\nexport B=2\nexec /home/goga/bin/claude-as-claude.sh "$@"\n'
        )
        assert ai_closure.index("export ANTHROPIC_API_KEY=") < ai_closure.index("export B=2")

        assert stat.S_IMODE((wrapper_base / "build+1+checks").stat().st_mode) == 0o700
        assert stat.S_IMODE((wrapper_base / "build+2+checks").stat().st_mode) == 0o700
        assert stat.S_IMODE(wrapper_base.stat().st_mode) == 0o700

    def test_gate_env_missing_target_fails_before_any_write(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """A claimed address with no compiled or serialized target aborts with no wrapper and no flow write."""
        workflow_text = (
            "stages:\n"
            "  build:\n"
            "    gates:\n"
            "      - name: wf1\n"
            "        script: make lint\n"
            "        env:\n"
            "          A: '1'\n"
            "      - name: wf2\n"
            "        script: make verify\n"
            "        env:\n"
            "          A: '1'\n"
        )
        workflow = parse_workflow(workflow_text)
        flow_path = tmp_path / "flow.yml"
        full = [
            FlowVerifyStep(name="base", run="make check", timeout="1h"),
            FlowVerifyStep(name="wf1", run="make lint", timeout="1h"),
            FlowVerifyStep(name="wf2", run="make verify", timeout="1h"),
        ]

        def _flow_text(steps: list[FlowVerifyStep]) -> str:
            stage = FlowStage(
                id="build",
                name="build",
                depends_on=None,
                fields={"verify": FlowVerify(steps=steps, pipeline_step_count=1, workflow_stage_name="build")},
            )

            return serialize_flow(FlowDocument(name="Deploy", description="d", stages=[stage]))

        # Model failure: the in-memory gate lacks the compiled address 2 the
        # second env-declaring workflow step plans.
        flow_path.write_text(_flow_text(full))
        before = flow_path.read_bytes()
        trimmed = FlowVerify(steps=full[:2], pipeline_step_count=1, workflow_stage_name="build")
        stages = [FlowStage(id="build", name="build", depends_on=None, fields={"verify": trimmed})]

        with pytest.raises(ValueError, match=r"stage build gate env addresses verify step 2"):
            apply_gate_env_wrappers(stages, workflow, flow_path)

        assert flow_path.read_bytes() == before
        assert not wrapper_base.exists()

        # Serialized failure: the compiled gate carries the address but the
        # flow-file holds fewer step entries.
        flow_path.write_text(_flow_text(full[:2]))
        before = flow_path.read_bytes()
        stages = [
            FlowStage(
                id="build",
                name="build",
                depends_on=None,
                fields={"verify": FlowVerify(steps=full, pipeline_step_count=1, workflow_stage_name="build")},
            )
        ]

        with pytest.raises(ValueError, match="fewer than 3 verify steps"):
            apply_gate_env_wrappers(stages, workflow, flow_path)

        assert flow_path.read_bytes() == before
        assert not wrapper_base.exists()

    def test_missing_action_cannot_claim_the_next_step(self, tmp_path: Path, wrapper_base: Path) -> None:
        """A damaged middle entry must stop preflight before any wrapper is written."""
        stages, workflow, flow_path, text = _compile(
            tmp_path,
            "stages:\n"
            "  build:\n"
            "    gates:\n"
            "      - {name: first, script: lint, env: {MODE: fast}}\n"
            "      - {name: middle, script: check, env: {MODE: strict}}\n"
            "      - {name: last, script: publish}\n",
        )
        damaged = text.replace("    run: check\n", "")
        assert damaged != text
        flow_path.write_text(damaged)

        with pytest.raises(ValueError, match="verify step 1 of stage 'build' carries no run/command field"):
            apply_gate_env_wrappers(stages, workflow, flow_path)

        assert flow_path.read_text() == damaged
        assert not wrapper_base.exists()

    def test_negative_prefix_fails_before_any_write(self, tmp_path: Path, wrapper_base: Path) -> None:
        """A negative pipeline prefix cannot address the verify list from the end."""
        gate = FlowVerify(
            steps=[FlowVerifyStep(name="checks", run="echo check", timeout="1h")],
            pipeline_step_count=-1,
            workflow_stage_name="build",
        )
        stages, workflow, flow_path = _deliver(
            tmp_path,
            {"build": gate},
            "stages:\n  build:\n    gates:\n      - {name: checks, script: echo check, env: {A: '1'}}\n",
        )
        before = flow_path.read_bytes()

        with pytest.raises(ValueError, match=r"stage build gate env has a negative pipeline step count"):
            apply_gate_env_wrappers(stages, workflow, flow_path)

        assert flow_path.read_bytes() == before
        assert not wrapper_base.exists()

    def test_pipeline_only_gate_no_env_claim_no_flow_touch(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """A pipeline-only gate borrows nothing — no claim, no flow read, no wrapper directory."""
        gate = FlowVerify(steps=[FlowVerifyStep(name="base", run="make check", timeout="1h")], pipeline_step_count=1)
        stages, workflow, flow_path = _deliver(
            tmp_path,
            {"build": gate},
            "stages:\n"
            "  other:\n"
            "    gates:\n"
            "      - name: wf\n"
            "        script: make verify\n"
            "        env:\n"
            "          A: '1'\n",
            write_flow=False,
        )

        result = apply_gate_env_wrappers(stages, workflow, flow_path)

        assert result is stages
        assert not flow_path.exists()
        assert not wrapper_base.exists()

    def test_pipeline_only_id_resembling_loop_copy_not_claimed(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """An id matching a gated stage's loop suffix stays unclaimed when its gate is pipeline-only."""
        build_gate = FlowVerify(
            steps=[FlowVerifyStep(name="wf", run="make verify", timeout="1h")],
            workflow_stage_name="build",
        )
        copy_gate = FlowVerify(
            steps=[FlowVerifyStep(name="base", run="make check", timeout="1h")],
            pipeline_step_count=1,
        )
        stages, workflow, flow_path = _deliver(
            tmp_path,
            {"build": build_gate, "build-2": copy_gate},
            "stages:\n"
            "  build:\n"
            "    gates:\n"
            "      - name: wf\n"
            "        script: make verify\n"
            "        env:\n"
            "          A: '1'\n",
        )

        result = apply_gate_env_wrappers(stages, workflow, flow_path)

        assert result[1] is stages[1]

        document = yaml.safe_load(flow_path.read_text())
        by_id = {stage["id"]: stage for stage in document["stages"]}

        assert by_id["build-2"]["verify"][0]["run"] == "make check"
        assert by_id["build"]["verify"][0]["run"] == str(wrapper_base / "build+0+wf")
        assert [path.name for path in sorted(wrapper_base.iterdir())] == ["build+0+wf"]

    def test_legacy_gate_without_matching_owner_leaves_flow_untouched(self, tmp_path: Path, wrapper_base: Path) -> None:
        """A nonnumeric suffix cannot claim another stage's workflow environment."""
        stages, workflow, flow_path = _deliver(
            tmp_path,
            {"build-extra": FlowVerify(steps=[FlowVerifyStep(name="check", run="pytest")])},
            "stages: {build: {gates: [{name: check, script: pytest, env: {MODE: strict}}]}}\n",
            write_flow=False,
        )

        assert apply_gate_env_wrappers(stages, workflow, flow_path) is stages
        assert not flow_path.exists()
        assert not wrapper_base.exists()

    def test_zero_prefix_keeps_legacy_selection_for_direct_callers(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """A boundary-free gate keeps the exact-id and loop-suffix claim resolution."""
        stages, workflow, flow_path = _deliver(
            tmp_path,
            {
                "build": FlowVerify(steps=[FlowVerifyStep(name="wf", run="make verify", timeout="1h")]),
                "build-2": FlowVerify(steps=[FlowVerifyStep(name="wf", run="make verify", timeout="1h")]),
            },
            "stages:\n"
            "  build:\n"
            "    gates:\n"
            "      - name: wf\n"
            "        script: make verify\n"
            "        env:\n"
            "          A: '1'\n",
        )

        result = apply_gate_env_wrappers(stages, workflow, flow_path)

        build_run = result[0].fields["verify"].steps[0].run
        copy_run = result[1].fields["verify"].steps[0].run

        assert build_run != copy_run
        assert Path(build_run).parent == wrapper_base
        assert Path(copy_run).parent == wrapper_base
        assert Path(build_run).exists()
        assert Path(copy_run).exists()

        for rebuilt_gate in (result[0].fields["verify"], result[1].fields["verify"]):
            assert (rebuilt_gate.pipeline_step_count, rebuilt_gate.workflow_stage_name) == (0, None)

        document = yaml.safe_load(flow_path.read_text())
        by_id = {stage["id"]: stage for stage in document["stages"]}

        assert by_id["build"]["verify"][0]["run"] == build_run
        assert by_id["build-2"]["verify"][0]["run"] == copy_run

    def test_rebuilt_gate_preserves_settings_and_boundary(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """The rebuilt gate keeps the settings lines and the source boundary byte-for-byte."""
        gate = FlowVerify(
            steps=[
                FlowVerifyStep(name="base", run="make check", timeout="1h"),
                FlowVerifyStep(name="wf", run="make verify", timeout="1h"),
            ],
            max_failures=3,
            review_patience=0,
            fresh_correction=False,
            pipeline_step_count=1,
            workflow_stage_name="build",
        )
        stages, workflow, flow_path = _deliver(
            tmp_path,
            {"build": gate},
            "gates: {max_iterations: 3, patience: 0, fresh_correction: false}\n"
            "stages:\n"
            "  build:\n"
            "    gates:\n"
            "      - name: wf\n"
            "        script: make verify\n"
            "        env:\n"
            "          A: '1'\n",
        )

        before_settings = _serialized_settings(flow_path.read_text())

        result = apply_gate_env_wrappers(stages, workflow, flow_path)

        rebuilt_gate = result[0].fields["verify"]

        assert (rebuilt_gate.max_failures, rebuilt_gate.review_patience, rebuilt_gate.fresh_correction) == (3, 0, False)
        assert rebuilt_gate.fresh_correction is False
        assert (rebuilt_gate.pipeline_step_count, rebuilt_gate.workflow_stage_name) == (1, "build")

        after_settings = _serialized_settings(flow_path.read_text())

        assert after_settings == before_settings
        assert [line.strip() for line in after_settings] == [
            "max_failures: 3",
            "review_patience: 0",
            "fresh_correction: false",
        ]

        assert rebuilt_gate.steps[0] is gate.steps[0]
        assert rebuilt_gate.steps[1].run == str(wrapper_base / "build+0+wf")
        assert (wrapper_base / "build+0+wf").exists()


class TestCompileDeliveryOwnership:
    """The compile-to-delivery chain — the recorded boundary drives claims through a REAL compile."""

    @pytest.mark.parametrize(
        ("stage_id", "gate_name"),
        [("検" * 32, "check"), ("build", "check" * 60)],
        ids=["non-ascii-stage-id", "long-gate-name"],
    )
    def test_long_wrapper_names_deliver_distinct_closures(
        self, tmp_path: Path, wrapper_base: Path, stage_id: str, gate_name: str
    ) -> None:
        stages, workflow, flow_path = _compile_pipeline(
            tmp_path,
            f"name: Deploy\ndescription: d\n---\n{stage_id}: {{title: Build}}\n",
            f"stages:\n  {stage_id}:\n    gates:\n"
            f"      - {{name: {gate_name}, script: echo first, env: {{FIXTURE: first}}}}\n"
            f"      - {{name: {gate_name}, script: echo second, env: {{FIXTURE: second}}}}\n",
        )

        result = apply_gate_env_wrappers(stages, workflow, flow_path)

        runs = [step.run for step in result[0].fields["verify"].steps]
        paths = [Path(run) for run in runs]
        assert len(set(paths)) == 2
        assert set(wrapper_base.iterdir()) == set(paths)
        assert paths[0].read_text() == "#!/bin/sh\nexport FIXTURE=first\necho first\n"
        assert paths[1].read_text() == "#!/bin/sh\nexport FIXTURE=second\necho second\n"
        serialized = yaml.safe_load(flow_path.read_text())["stages"][0]["verify"]
        assert [step["run"] for step in serialized] == runs

        repeat = apply_gate_env_wrappers(result, workflow, flow_path)
        assert [step.run for step in repeat[0].fields["verify"].steps] == runs

    def test_literal_quotes_in_stage_id_select_its_own_verify_block(self, tmp_path: Path, wrapper_base: Path) -> None:
        stages, workflow, flow_path = _compile_pipeline(
            tmp_path,
            "name: Deploy\ndescription: d\n---\n"
            "'on':\n"
            "  title: Baseline\n"
            "  gates:\n"
            "    - {name: baseline, script: echo baseline}\n"
            "\"'on'\": {title: Workflow}\n",
            "stages:\n"
            "  \"'on'\":\n"
            "    gates:\n"
            "      - {name: workflow, script: echo workflow, env: {FIXTURE: value}}\n",
        )

        baseline = yaml.safe_load(flow_path.read_text())["stages"][0]
        result = apply_gate_env_wrappers(stages, workflow, flow_path)

        assert result[0] is stages[0]
        wrapper = Path(result[1].fields["verify"].steps[0].run)
        assert wrapper.parent == wrapper_base
        assert wrapper.read_text() == "#!/bin/sh\nexport FIXTURE=value\necho workflow\n"
        by_id = {stage["id"]: stage for stage in yaml.safe_load(flow_path.read_text())["stages"]}
        assert by_id["on"] == baseline
        assert by_id["'on'"]["verify"][0]["run"] == str(wrapper)

    def test_wrapped_stage_id_does_not_capture_shorter_stage_patch(self, tmp_path: Path, wrapper_base: Path) -> None:
        """A longer ID sharing the shorter ID's serialized first line keeps its own checks."""
        short_id = "build " + "x" * 72
        long_id = short_id + " later"
        baseline = [
            {"name": "first", "script": "echo first"},
            {"name": "second", "script": "echo second"},
        ]
        pipeline = {
            long_id: {"title": "Long", "gates": baseline},
            short_id: {"title": "Short", "gates": baseline[:1]},
        }
        workflow = {
            "stages": {short_id: {"gates": [{"name": "workflow", "script": "echo workflow", "env": {"A": "1"}}]}},
        }
        stages, overlay, flow_path = _compile_pipeline(
            tmp_path,
            "name: Deploy\ndescription: d\n---\n" + yaml.safe_dump(pipeline, sort_keys=False),
            yaml.safe_dump(workflow),
        )
        original = flow_path.read_text()
        assert f"- id: {short_id}\n    later\n" in original

        result = apply_gate_env_wrappers(stages, overlay, flow_path)

        assert result[0] is stages[0]
        wrapper = Path(result[1].fields["verify"].steps[1].run)
        assert wrapper.parent == wrapper_base
        assert wrapper.read_text() == "#!/bin/sh\nexport A=1\necho workflow\n"
        assert flow_path.read_text() == original.replace("    run: echo workflow\n", f"    run: {wrapper}\n")

    def test_multiline_stage_id_selects_its_verify_block(self, tmp_path: Path, wrapper_base: Path) -> None:
        """A quoted ID with an embedded newline is matched in full."""
        stage_id = "build\nlater"
        pipeline = {stage_id: {"title": "Build", "gates": [{"name": "base", "script": "echo base"}]}}
        workflow = {
            "stages": {stage_id: {"gates": [{"name": "workflow", "script": "echo workflow", "env": {"A": "1"}}]}},
        }
        stages, overlay, flow_path = _compile_pipeline(
            tmp_path,
            "name: Deploy\ndescription: d\n---\n" + yaml.safe_dump(pipeline),
            yaml.safe_dump(workflow),
        )
        original = flow_path.read_text()

        result = apply_gate_env_wrappers(stages, overlay, flow_path)

        wrapper = Path(result[0].fields["verify"].steps[1].run)
        assert wrapper.parent == wrapper_base
        assert wrapper.read_text() == "#!/bin/sh\nexport A=1\necho workflow\n"
        assert flow_path.read_text() == original.replace("    run: echo workflow\n", f"    run: {wrapper}\n")

    @pytest.mark.parametrize("settings", [False, True], ids=["list", "container"])
    @pytest.mark.parametrize(
        "name", ["review\n- next line", "review" * 14 + " - next line"], ids=["multiline", "wrapped"]
    )
    def test_gate_name_continuation_preserves_the_workflow_run_patch(
        self, tmp_path: Path, wrapper_base: Path, settings: bool, name: str
    ) -> None:
        """Gate labels with blank or dash-prefixed continuations stay byte-identical."""
        workflow = {"stages": {"build": {"gates": [{"name": name, "script": "echo workflow", "env": {"A": "1"}}]}}}
        if settings:
            workflow["gates"] = {"max_iterations": 2}
        stages, overlay, flow_path = _compile_pipeline(tmp_path, _GATED_PIPELINE_TEXT, yaml.safe_dump(workflow))
        original = flow_path.read_text()

        result = apply_gate_env_wrappers(stages, overlay, flow_path)

        wrapper = Path(result[0].fields["verify"].steps[1].run)
        assert wrapper.parent == wrapper_base
        assert wrapper.read_text() == "#!/bin/sh\nexport A=1\necho workflow\n"
        assert flow_path.read_text() == original.replace("run: echo workflow\n", f"run: {wrapper}\n")

    def test_hyphenated_stage_and_gate_names_get_distinct_closures(self, tmp_path: Path, wrapper_base: Path) -> None:
        """Stage and step names with hyphens cannot cause closures to share a file."""
        stages, workflow, flow_path = _compile_pipeline(
            tmp_path,
            "name: Deploy\ndescription: d\n---\nbuild: {title: Build}\nbuild-0: {title: Rebuild}\n",
            "stages:\n"
            "  build:\n"
            "    gates:\n"
            "      - {name: 0-check, script: echo first, env: {FIXTURE: first}}\n"
            "  build-0:\n"
            "    gates:\n"
            "      - {name: check, script: echo second, env: {FIXTURE: second}}\n",
        )

        rebuilt = apply_gate_env_wrappers(stages, workflow, flow_path)

        paths = [Path(stage.fields["verify"].steps[0].run) for stage in rebuilt]
        assert set(wrapper_base.iterdir()) == set(paths)
        assert paths[0] != paths[1]
        assert paths[0].read_text() == "#!/bin/sh\nexport FIXTURE=first\necho first\n"
        assert paths[1].read_text() == "#!/bin/sh\nexport FIXTURE=second\necho second\n"
        by_id = {stage["id"]: stage for stage in yaml.safe_load(flow_path.read_text())["stages"]}
        assert by_id["build"]["verify"][0]["run"] == str(paths[0])
        assert by_id["build-0"]["verify"][0]["run"] == str(paths[1])

    def test_workflow_only_stage_resembling_loop_copy_keeps_own_check(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """A literal ``build-2`` stage claims nothing — its own workflow check stays verbatim."""
        stages, workflow, flow_path = _compile_pipeline(
            tmp_path,
            _LOOKALIKE_PIPELINE_TEXT,
            "stages:\n"
            "  build:\n"
            "    gates:\n"
            "      - name: lint\n"
            "        script: make lint\n"
            "        env:\n"
            "          FIXTURE: x\n"
            "  build-2:\n"
            "    gates:\n"
            "      - name: test\n"
            "        script: make test\n",
        )

        assert [stage.fields["verify"].workflow_stage_name for stage in stages] == ["build", "build-2"]
        assert [stage.fields["verify"].pipeline_step_count for stage in stages] == [0, 0]

        result = apply_gate_env_wrappers(stages, workflow, flow_path)

        assert result[0].fields["verify"].steps[0].run == str(wrapper_base / "build+0+lint")
        assert [path.name for path in sorted(wrapper_base.iterdir())] == ["build+0+lint"]
        assert result[1] is stages[1]

        document = yaml.safe_load(flow_path.read_text())
        by_id = {stage["id"]: stage for stage in document["stages"]}

        assert by_id["build-2"]["verify"][0]["run"] == "make test"
        assert by_id["build"]["verify"][0]["run"] == str(wrapper_base / "build+0+lint")

    def test_mixed_gate_lifecycle_patches_suffix_and_readdresses_on_second_pass(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """A real compile's mixed gate patches only its workflow suffix — twice, at the same address."""
        stages, workflow, flow_path = _compile_pipeline(
            tmp_path,
            _GATED_PIPELINE_TEXT,
            "gates: {max_iterations: 2}\n"
            "stages:\n"
            "  build:\n"
            "    gates:\n"
            "      - name: wf\n"
            "        script: make verify\n"
            "        env:\n"
            "          A: '1'\n",
        )

        gate = stages[0].fields["verify"]

        assert [(step.name, step.run) for step in gate.steps] == [("base", "make check"), ("wf", "make verify")]
        assert (gate.pipeline_step_count, gate.workflow_stage_name) == (1, "build")
        assert gate.max_failures == 2

        first = apply_gate_env_wrappers(stages, workflow, flow_path)
        rebuilt = first[0].fields["verify"]
        wrapper = str(wrapper_base / "build+0+wf")

        assert rebuilt.steps[0] is gate.steps[0]
        assert rebuilt.steps[1].run == wrapper
        assert (rebuilt.pipeline_step_count, rebuilt.workflow_stage_name) == (1, "build")
        assert rebuilt.max_failures == 2

        document = yaml.safe_load(flow_path.read_text())
        serialized = document["stages"][0]["verify"]

        assert serialized["steps"][0]["run"] == "make check"
        assert serialized["steps"][1]["run"] == wrapper

        wrapper_path = Path(wrapper)
        closure = wrapper_path.read_text()

        assert "export A=1" in closure
        assert "make verify" in closure

        wrapper_path.chmod(0o755)
        second = apply_gate_env_wrappers(first, workflow, flow_path)

        assert stat.S_IMODE(wrapper_path.stat().st_mode) == 0o700
        assert second[0].fields["verify"].steps[1].run == wrapper
        assert (second[0].fields["verify"].pipeline_step_count, second[0].fields["verify"].workflow_stage_name) == (
            1,
            "build",
        )

        document = yaml.safe_load(flow_path.read_text())
        serialized = document["stages"][0]["verify"]

        assert serialized["steps"][0]["run"] == "make check"
        assert serialized["steps"][1]["run"] == wrapper

    def test_loop_copies_deliver_a_wrapper_per_produced_id(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """Every loop copy of a gated stage claims through the same boundary and gets its own wrapper."""
        stages, workflow, flow_path = _compile_pipeline(
            tmp_path,
            _GATED_PIPELINE_TEXT,
            "stages:\n"
            "  build:\n"
            "    loop: 2\n"
            "    gates:\n"
            "      - name: wf\n"
            "        script: make verify\n"
            "        env:\n"
            "          A: '1'\n",
        )

        assert [stage.id for stage in stages] == ["build-1", "build-2"]

        for stage in stages:
            # Canonical assembly deep-copies the gate per produced id — every
            # copy carries the combined list and the same boundary.
            verify = stage.fields["verify"]

            assert [(step.name, step.run) for step in verify.steps] == [("base", "make check"), ("wf", "make verify")]
            assert (verify.pipeline_step_count, verify.workflow_stage_name) == (1, "build")

        result = apply_gate_env_wrappers(stages, workflow, flow_path)

        assert result[1].depends_on == ["build-1"]

        for stage, wrapper_name in zip(result, ["build-1+0+wf", "build-2+0+wf"], strict=True):
            rebuilt = stage.fields["verify"]

            assert rebuilt.steps[0].run == "make check"
            assert rebuilt.steps[1].run == str(wrapper_base / wrapper_name)
            assert (rebuilt.pipeline_step_count, rebuilt.workflow_stage_name) == (1, "build")

        assert [path.name for path in sorted(wrapper_base.iterdir())] == ["build-1+0+wf", "build-2+0+wf"]

        document = yaml.safe_load(flow_path.read_text())
        by_id = {stage["id"]: stage for stage in document["stages"]}

        assert by_id["build-1"]["verify"][0]["run"] == "make check"
        assert by_id["build-1"]["verify"][1]["run"] == str(wrapper_base / "build-1+0+wf")
        assert by_id["build-2"]["verify"][0]["run"] == "make check"
        assert by_id["build-2"]["verify"][1]["run"] == str(wrapper_base / "build-2+0+wf")
