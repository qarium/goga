"""Logic tests of ``apply_stage_env_wrappers`` — the per-stage env delivery scenarios."""

from __future__ import annotations

import difflib
import stat
from pathlib import Path

import pytest
import yaml
from goga.pipeline import stage_env_wrappers
from goga.pipeline.compiler import FlowStage, compile_flow
from goga.pipeline.workflow import parse_workflow

# A STAGES pipeline-file with an env-declaring stage, a loop-expanded stage,
# and an env-free stage — the compile substrate of the delivery scenarios.
_PIPELINE_TEXT = """name: Deploy
description: d
---

build:
  title: Build

worker:
  title: Worker

test:
  title: Test
"""


@pytest.fixture
def wrapper_base(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Relocate the wrapper base into the tmp tree and return its path."""
    base = tmp_path / "goga-stage-env"
    monkeypatch.setattr(stage_env_wrappers, "_WRAPPER_BASE", base)

    return base


def _compile(
    tmp_path: Path,
    workflow_text: str,
    pipeline_text: str | None = None,
) -> tuple[list[FlowStage], object, Path, str]:
    """Compile the pipeline (optionally overridden) under ``workflow_text``; return stages, workflow, flow, text."""
    pipeline_path = tmp_path / "deploy.yml"
    pipeline_path.write_text(pipeline_text if pipeline_text is not None else _PIPELINE_TEXT)

    flow_path = tmp_path / "flow.yml"
    workflow = parse_workflow(workflow_text)
    _, doc = compile_flow(pipeline_path, flow_path, workflow=workflow)

    return doc.stages, workflow, flow_path, flow_path.read_text()


class TestPatchesOnlyCommandFields:
    """The targeted patch rewrites exactly the claimed stages' command fields."""

    def test_apply_stage_env_wrappers_patches_only_command_fields(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """A claimed stage's command is patched; unclaimed stages are the SAME objects; only that line differs."""
        stages, workflow, flow_path, original = _compile(
            tmp_path,
            'stages:\n  build:\n    agent: codex\n    env:\n      E: "1"\n',
        )

        result = stage_env_wrappers.apply_stage_env_wrappers(stages, workflow, "claude", flow_path)

        by_id = {stage.id: stage for stage in result}
        wrapper = by_id["build"].fields["command"]
        assert wrapper == str(wrapper_base / "build")

        assert by_id["build"] is not {stage.id: stage for stage in stages}["build"]
        assert by_id["test"] is {stage.id: stage for stage in stages}["test"]
        assert by_id["worker"] is {stage.id: stage for stage in stages}["worker"]

        patched = flow_path.read_text()
        diff = [
            line
            for line in difflib.unified_diff(original.splitlines(), patched.splitlines(), lineterm="", n=0)
            if line[:1] in ("+", "-") and line[:3] not in ("+++", "---")
        ]

        assert diff == [
            "-  command: /home/goga/bin/codex-as-claude.sh",
            f"+  command: {wrapper}",
        ]

        assert (wrapper_base / "build").read_text() == (
            '#!/bin/sh\nexport E=1\nexec /home/goga/bin/codex-as-claude.sh "$@"\n'
        )


class TestEnvFreeRunIsByteIdentical:
    """An env-free run touches no file and returns the input list."""

    def test_apply_stage_env_wrappers_env_free_run_is_byte_identical(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """No claims → the input list identity, byte-identical file, no wrapper directory."""
        stages, workflow, flow_path, original = _compile(
            tmp_path,
            "stages:\n  build:\n    agent: codex\n",
        )

        stat_before = flow_path.stat()
        result = stage_env_wrappers.apply_stage_env_wrappers(stages, workflow, "claude", flow_path)

        assert result is stages
        assert flow_path.read_text() == original
        assert flow_path.stat().st_mtime_ns == stat_before.st_mtime_ns
        assert not wrapper_base.exists()

    def test_apply_stage_env_wrappers_none_workflow_returns_input_unchanged(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """A ``None`` workflow wraps nothing — the input list returns verbatim."""
        stages, _workflow, flow_path, original = _compile(tmp_path, "stages:\n  build:\n    agent: codex\n")

        result = stage_env_wrappers.apply_stage_env_wrappers(stages, None, "claude", flow_path)

        assert result is stages
        assert flow_path.read_text() == original
        assert not wrapper_base.exists()


class TestLoopCopiesEachGetWrapper:
    """Loop-expanded copies of an env-declaring stage each receive their own wrapper."""

    def test_apply_stage_env_wrappers_loop_copies_each_get_wrapper(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """``loop: 3`` claims worker-1..worker-3 — three wrappers, three patched commands."""
        stages, workflow, flow_path, _original = _compile(
            tmp_path,
            'stages:\n  worker:\n    loop: 3\n    env:\n      N: "9"\n',
        )

        result = stage_env_wrappers.apply_stage_env_wrappers(stages, workflow, "claude", flow_path)

        by_id = {stage.id: stage for stage in result}
        copies = [by_id[f"worker-{index}"] for index in (1, 2, 3)]
        commands = [copy.fields["command"] for copy in copies]

        assert len(set(commands)) == 3

        for command in commands:
            wrapper = Path(command)
            assert wrapper.read_text() == ('#!/bin/sh\nexport N=9\nexec /home/goga/bin/claude-as-claude.sh "$@"\n')

        patched_lines = flow_path.read_text().splitlines()

        for copy in copies:
            assert f"  command: {copy.fields['command']}" in patched_lines

        assert by_id["build"] is {stage.id: stage for stage in stages}["build"]


class TestUnsafeAndQuotedStageIds:
    """Unsafe and serializer-quoted stage ids claim, wrap, and patch correctly."""

    def test_apply_stage_env_wrappers_unsafe_and_quoted_stage_ids(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """A stage id that is not a safe file name wraps under the sanitized
        plus digest name; ids the serializer had to quote ("01", "true")
        still find their flow-file block through the YAML-scalar header match."""
        pipeline_path = tmp_path / "deploy.yml"
        pipeline_path.write_text(
            """name: Deploy
description: d
---

"01":
  title: First

my stage:
  title: Has Space

"true":
  title: Boolish
""",
        )
        flow_path = tmp_path / "flow.yml"
        workflow_text = (
            'stages:\n  "01":\n    env:\n      E: "1"\n'
            '  my stage:\n    env:\n      F: "2"\n'
            '  "true":\n    env:\n      G: "3"\n'
        )
        workflow = parse_workflow(workflow_text)
        from goga.pipeline.compiler import compile_flow

        _, doc = compile_flow(pipeline_path, flow_path, workflow=workflow)

        result = stage_env_wrappers.apply_stage_env_wrappers(doc.stages, workflow, "claude", flow_path)

        by_id = {stage.id: stage for stage in result}
        assert by_id["01"].fields["command"] == str(wrapper_base / "01")
        assert by_id["my stage"].fields["command"].startswith(str(wrapper_base / "my_stage-"))
        assert by_id["true"].fields["command"] == str(wrapper_base / "true")

        # Each patched command line lands inside its OWN stage block.
        patched_lines = flow_path.read_text().splitlines()
        header_of = {"01": "- id: '01'", "my stage": "- id: my stage", "true": "- id: 'true'"}

        for stage_id, header in header_of.items():
            header_index = patched_lines.index(header)
            command_index = patched_lines.index(f"  command: {by_id[stage_id].fields['command']}")
            assert header_index < command_index
            # The next header (or EOF) ends this block — no cross-block leak.
            following = [line for line in patched_lines[command_index + 1 :] if line.startswith("- id: ")]
            assert not following or command_index < patched_lines.index(following[0])

        assert (wrapper_base / "01").read_text().startswith("#!/bin/sh\nexport E=1\n")

    def test_select_claims_exact_id_beats_suffix_expansion(self) -> None:
        """A workflow declaring env on both the loop source ``worker`` and the
        literal ``worker-1``: the exact id claims worker-1 (its own values);
        only the unclaimed loop copies inherit the loop env."""
        workflow = parse_workflow(
            'stages:\n  worker:\n    loop: 3\n    env:\n      N: "loop"\n  worker-1:\n    env:\n      N: "exact"\n',
        )
        stages = [
            FlowStage(id=f"worker-{index}", name=f"worker-{index}", depends_on=None, fields={}) for index in (1, 2, 3)
        ]

        claims = stage_env_wrappers._select_claims(stages, workflow)

        assert claims["worker-1"] == ("worker-1", workflow.stages["worker-1"])
        assert claims["worker-2"] == ("worker", workflow.stages["worker"])
        assert claims["worker-3"] == ("worker", workflow.stages["worker"])


class TestIllegalEnvKeyRejected:
    """An env key that is not a legal variable name is a strict pre-run error."""

    def test_apply_stage_env_wrappers_rejects_illegal_env_key_writing_nothing(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """A key with shell metacharacters never reaches a generated export
        line — one strict error naming the stage and the key, no wrapper file
        written, the flow-file untouched."""
        stages, workflow, flow_path, original = _compile(
            tmp_path,
            'stages:\n  build:\n    agent: codex\n    env:\n      "BAD; KEY": "1"\n',
        )

        with pytest.raises(ValueError, match="invalid environment variable name in the build stage env") as excinfo:
            stage_env_wrappers.apply_stage_env_wrappers(stages, workflow, "claude", flow_path)

        assert "BAD; KEY" in str(excinfo.value)
        assert not wrapper_base.exists()
        assert flow_path.read_text() == original


class TestCommandInsertionAnchors:
    """The absent-command insertion picks the canonical anchor position."""

    def test_patch_stage_command_inserts_before_depends_on_tail(self) -> None:
        """A block whose only post-command field is ``depends_on`` anchors the
        insertion there (``depends_on`` serializes last)."""
        text = "stages:\n- id: lone\n  depends_on: [build]\n"

        patched = stage_env_wrappers._patch_stage_command(text, "lone", "/wrappers/lone")

        assert patched == "stages:\n- id: lone\n  command: /wrappers/lone\n  depends_on: [build]\n"

    def test_patch_stage_command_inserts_at_block_end_without_anchor(self) -> None:
        """A block with neither a canonical anchor nor ``depends_on`` takes the
        insertion at its end."""
        text = "stages:\n- id: lone\n"

        patched = stage_env_wrappers._patch_stage_command(text, "lone", "/wrappers/lone")

        assert patched == "stages:\n- id: lone\n  command: /wrappers/lone\n"

    def test_patch_stage_command_survives_blank_lines_inside_scalars(self) -> None:
        """Blank lines the serializer emits INSIDE multi-line scalars (paragraph
        breaks) do not end the block scan — the insertion lands before the
        anchor that follows the scalar, never inside the scalar text."""
        text = yaml.dump(
            {"stages": [{"id": "lone", "note": "line1\n\nline2", "depends_on": []}]},
            sort_keys=False,
        )

        patched = stage_env_wrappers._patch_stage_command(text, "lone", "/wrappers/lone")
        reparsed = yaml.safe_load(patched)

        assert reparsed["stages"][0]["command"] == "/wrappers/lone"
        assert reparsed["stages"][0]["note"] == "line1\n\nline2"
        assert reparsed["stages"][0]["depends_on"] == []


class TestStrictErrorWithoutAnyAgent:
    """No stage agent and no global agent fails strictly before launch."""

    def test_apply_stage_env_wrappers_strict_error_without_any_agent(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """The strict error names the stage; no wrapper is written; the flow-file is untouched."""
        stages, workflow, flow_path, original = _compile(
            tmp_path,
            'stages:\n  build:\n    env:\n      E: "1"\n',
        )

        with pytest.raises(ValueError, match="build"):
            stage_env_wrappers.apply_stage_env_wrappers(stages, workflow, None, flow_path)

        assert not wrapper_base.exists()
        assert flow_path.read_text() == original


class TestAllDotStageIds:
    """An all-dot stage id never resolves to the wrapper base directory itself."""

    def test_apply_stage_env_wrappers_all_dot_stage_id_routes_through_sanitization(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """The ids "." and ".." fullmatch the safe-name charset but ARE the
        directory aliases — they route through the sanitize branch like any
        other unsafe id, so the closure lands in a regular digested file
        instead of an IsADirectoryError on the base directory."""
        workflow = parse_workflow('stages:\n  ".":\n    env:\n      E: "1"\n')
        stages = [FlowStage(id=".", name=".", depends_on=None, fields={})]
        flow_path = tmp_path / "flow.yml"
        flow_path.write_text('stages:\n- id: "."\n')

        result = stage_env_wrappers.apply_stage_env_wrappers(stages, workflow, "claude", flow_path)

        by_id = {stage.id: stage for stage in result}
        command = Path(by_id["."].fields["command"])
        assert str(command).startswith(str(wrapper_base / ".-"))
        assert command.is_file()

        patched_stage = yaml.safe_load(flow_path.read_text())["stages"][0]
        assert patched_stage["command"] == str(command)


class TestOwnerOnlyPermissions:
    """The exported env layer stays owner-only from the first byte."""

    def test_apply_stage_env_wrappers_creates_owner_only_closures(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """The wrapper base and every generated closure carry mode 0o700 — a
        regression to a plain write (or a widened pre-existing base) would
        leave the per-stage env values world-readable under /tmp."""
        stages, workflow, flow_path, _original = _compile(
            tmp_path,
            'stages:\n  build:\n    agent: codex\n    env:\n      E: "1"\n',
        )

        stage_env_wrappers.apply_stage_env_wrappers(stages, workflow, "claude", flow_path)

        assert stat.S_IMODE(wrapper_base.stat().st_mode) == 0o700
        assert stat.S_IMODE((wrapper_base / "build").stat().st_mode) == 0o700


class TestStageMissingFromFlowFile:
    """A claimed stage id with no serialized block is the invariant breach."""

    def test_apply_stage_env_wrappers_strict_error_when_stage_missing_from_flow_file(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """The stage list and the serialized flow-file disagree — one strict
        error naming the stage, never a silent skip or a mis-anchored patch
        that would launch the stage without its env wrapper."""
        workflow = parse_workflow('stages:\n  build:\n    agent: codex\n    env:\n      E: "1"\n')
        stages = [FlowStage(id="build", name="build", depends_on=None, fields={})]
        flow_path = tmp_path / "flow.yml"
        flow_path.write_text("stages:\n- id: other\n")

        with pytest.raises(ValueError, match="missing from the flow-file") as excinfo:
            stage_env_wrappers.apply_stage_env_wrappers(stages, workflow, "claude", flow_path)

        assert "'build'" in str(excinfo.value)


class TestExtendAgentTier:
    """The exec target resolves the extend-entry agent — the compiler's precedence."""

    def test_apply_stage_env_wrappers_extend_agent_is_the_exec_target(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """An extend-seeded stage (agent in the extend entry, env in the stages
        block) execs the extend agent — the same agent the compiler composed
        into the pre-patch command, never the global agent."""
        workflow_text = (
            "extend:\n  deploy:\n    after:\n      - build\n    agent: codex\n"
            'stages:\n  deploy:\n    env:\n      E: "1"\n'
        )
        stages, workflow, flow_path, _ = _compile(tmp_path, workflow_text)

        result = stage_env_wrappers.apply_stage_env_wrappers(stages, workflow, "claude", flow_path)

        by_id = {stage.id: stage for stage in result}
        expected = '#!/bin/sh\nexport E=1\nexec /home/goga/bin/codex-as-claude.sh "$@"\n'
        assert by_id["deploy"].fields["command"] == str(wrapper_base / "deploy")
        assert (wrapper_base / "deploy").read_text() == expected

    def test_apply_stage_env_wrappers_stages_agent_beats_extend_agent(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """An explicit stages-block agent wins over the extend-entry agent —
        the per-field overlay precedence the compiler applies."""
        workflow_text = (
            "extend:\n  deploy:\n    after:\n      - build\n    agent: codex\n"
            'stages:\n  deploy:\n    agent: gemini\n    env:\n      E: "1"\n'
        )
        stages, workflow, flow_path, _ = _compile(tmp_path, workflow_text)

        stage_env_wrappers.apply_stage_env_wrappers(stages, workflow, "claude", flow_path)

        expected = '#!/bin/sh\nexport E=1\nexec /home/goga/bin/gemini-as-claude.sh "$@"\n'
        assert (wrapper_base / "deploy").read_text() == expected

    def test_apply_stage_env_wrappers_loop_copies_inherit_extend_agent(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """Loop-expanded copies of an extend-seeded stage (loop and agent in
        the extend entry, env in the stages block) each exec the extend agent
        — the agent their compiled commands carried before the patch."""
        workflow_text = (
            "extend:\n  scan:\n    after:\n      - build\n    agent: codex\n    loop: 2\n"
            'stages:\n  scan:\n    env:\n      N: "1"\n'
        )
        stages, workflow, flow_path, _ = _compile(tmp_path, workflow_text)

        result = stage_env_wrappers.apply_stage_env_wrappers(stages, workflow, "claude", flow_path)

        by_id = {stage.id: stage for stage in result}
        expected = '#!/bin/sh\nexport N=1\nexec /home/goga/bin/codex-as-claude.sh "$@"\n'

        for index in (1, 2):
            wrapper = wrapper_base / f"scan-{index}"
            assert by_id[f"scan-{index}"].fields["command"] == str(wrapper)
            assert wrapper.read_text() == expected


class TestInsertsCommandWhenAbsent:
    """A claimed stage without a command line gains one at the canonical position."""

    def test_apply_stage_env_wrappers_inserts_command_when_absent(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """Env without a stage agent + ``global_agent`` inserts before the first canonical key after command."""
        stages, workflow, flow_path, original = _compile(
            tmp_path,
            'stages:\n  build:\n    env:\n      E: "1"\n',
        )

        result = stage_env_wrappers.apply_stage_env_wrappers(stages, workflow, "claude", flow_path)

        by_id = {stage.id: stage for stage in result}
        wrapper = str(wrapper_base / "build")

        assert by_id["build"].fields["command"] == wrapper

        original_lines = original.splitlines()
        patched_lines = flow_path.read_text().splitlines()
        inserted = [line for line in patched_lines if line not in original_lines]

        assert inserted == [f"  command: {wrapper}"]
        assert patched_lines.index(f"  command: {wrapper}") < patched_lines.index("  agents: [auto]")

        assert (wrapper_base / "build").read_text() == (
            '#!/bin/sh\nexport E=1\nexec /home/goga/bin/claude-as-claude.sh "$@"\n'
        )


class TestAssistantsInteraction:
    """The command patch and the stage ``assistants:`` entries of a compiled flow."""

    def test_apply_stage_env_wrappers_inserts_command_before_assistants(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """A stage carrying both env and attachments inserts ``command`` before ``assistants``.

        The canonical anchor order slots ``assistants`` last, so the inserted
        ``command`` line lands before the entries — and the assistant entry
        mappings stay byte-identical.
        """
        stages, workflow, flow_path, original = _compile(
            tmp_path,
            "assistants:\n"
            "  reviewer:\n"
            "    prompt: Review.\n"
            "stages:\n"
            "  build:\n"
            "    env:\n"
            '      E: "1"\n'
            "    assistants:\n"
            "      reviewer:\n"
            "        when: checkpoints\n",
        )

        result = stage_env_wrappers.apply_stage_env_wrappers(stages, workflow, "claude", flow_path)

        by_id = {stage.id: stage for stage in result}
        wrapper = str(wrapper_base / "build")

        assert by_id["build"].fields["command"] == wrapper

        patched_lines = flow_path.read_text().splitlines()

        assert patched_lines.index(f"  command: {wrapper}") < patched_lines.index("  assistants:")
        # The attachment entries are untouched — the patch added exactly one line.
        assert len(patched_lines) == len(original.splitlines()) + 1
        assert "  - profile: goga-reviewer" in patched_lines
        assert "    instruction: Review." in patched_lines

    def test_apply_stage_env_wrappers_team_member_named_like_stage(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """An assistant named exactly like an env-claiming stage never captures the patch.

        The serialized ``team:`` list precedes ``stages:`` and its member
        headers (``- id: NAME`` at column 0) are shaped exactly like stage
        headers — the stage-block search must stay bounded to the stages
        section so the command lands in the STAGE block and the team member
        stays untouched.
        """
        stages, workflow, flow_path, _original = _compile(
            tmp_path,
            'assistants:\n  build:\n    prompt: I am a helper.\nstages:\n  build:\n    env:\n      E: "1"\n',
        )

        result = stage_env_wrappers.apply_stage_env_wrappers(stages, workflow, "claude", flow_path)

        by_id = {stage.id: stage for stage in result}
        wrapper = str(wrapper_base / "build")

        assert by_id["build"].fields["command"] == wrapper

        loaded = yaml.safe_load(flow_path.read_text())
        team_member = loaded["team"][0]
        stage = next(entry for entry in loaded["stages"] if entry["id"] == "build")

        assert "command" not in team_member
        assert team_member["instruction"] == "I am a helper."
        assert stage["command"] == wrapper


class TestPreCompletionInteraction:
    """The command patch and the stage ``pre_completion:`` budget of a compiled flow."""

    def test_apply_stage_env_wrappers_inserts_command_before_pre_completion(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """A stage carrying both env and a gate assistant inserts ``command`` before ``pre_completion``.

        The canonical anchor order slots ``pre_completion`` between ``memory_use``
        and ``assistants``, so the inserted ``command`` line lands before the
        emitted budget — and the budget block and the attachment entries stay
        byte-identical.
        """
        stages, workflow, flow_path, original = _compile(
            tmp_path,
            "assistants:\n"
            "  reviewer:\n"
            "    prompt: Review.\n"
            "stages:\n"
            "  build:\n"
            "    env:\n"
            '      E: "1"\n'
            "    assistants:\n"
            "      reviewer:\n"
            "        gate: true\n"
            "        when: finish\n",
        )

        result = stage_env_wrappers.apply_stage_env_wrappers(stages, workflow, "claude", flow_path)

        by_id = {stage.id: stage for stage in result}
        wrapper = str(wrapper_base / "build")

        assert by_id["build"].fields["command"] == wrapper

        patched_lines = flow_path.read_text().splitlines()

        assert patched_lines.index(f"  command: {wrapper}") < patched_lines.index("  pre_completion:")
        assert patched_lines.index("  pre_completion:") < patched_lines.index("  assistants:")
        # The budget block and the attachment entries are untouched — the patch added exactly one line.
        assert len(patched_lines) == len(original.splitlines()) + 1
        assert "    max_failures: 10" in patched_lines
        assert "  - profile: goga-reviewer" in patched_lines


class TestGatesInteraction:
    """The command patch and the stage ``verify:`` gate of a compiled flow."""

    def test_apply_stage_env_wrappers_inserts_command_before_verify(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """A stage carrying both env and check steps inserts ``command`` before ``verify``.

        The canonical anchor order slots ``verify`` after ``assistants``, so
        the inserted ``command`` line lands before the emitted gate — the
        patched stage keeps the canonical key order and the verify block
        stays byte-identical.
        """
        stages, workflow, flow_path, original = _compile(
            tmp_path,
            'stages:\n  build:\n    env:\n      E: "1"\n    gates:\n      - name: tests\n        script: pytest -q\n',
        )

        result = stage_env_wrappers.apply_stage_env_wrappers(stages, workflow, "claude", flow_path)

        by_id = {stage.id: stage for stage in result}
        wrapper = str(wrapper_base / "build")

        assert by_id["build"].fields["command"] == wrapper

        patched_lines = flow_path.read_text().splitlines()

        assert patched_lines.index(f"  command: {wrapper}") < patched_lines.index("  verify:")
        # The gate is untouched — the patch added exactly one line.
        assert len(patched_lines) == len(original.splitlines()) + 1
        assert "  - name: tests" in patched_lines
        assert "    run: pytest -q" in patched_lines
        assert "    timeout: 1h" in patched_lines

        loaded = yaml.safe_load(flow_path.read_text())
        stage = next(entry for entry in loaded["stages"] if entry["id"] == "build")

        assert stage["command"] == wrapper
        assert stage["verify"] == [{"name": "tests", "run": "pytest -q", "timeout": "1h"}]

    def test_apply_stage_env_wrappers_loop_copies_env_and_gates(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """Loop-expanded copies of an env+gates stage each patch before their own gate.

        Every copy carries the same ``verify`` block; each inserted
        ``command`` lands inside its OWN stage block, before that block's
        gate, and the re-parsed flow stays valid YAML.
        """
        stages, workflow, flow_path, _original = _compile(
            tmp_path,
            "stages:\n"
            "  worker:\n"
            "    loop: 2\n"
            "    env:\n"
            '      N: "9"\n'
            "    gates:\n"
            "      - name: check\n"
            "        script: echo ok\n",
        )

        result = stage_env_wrappers.apply_stage_env_wrappers(stages, workflow, "claude", flow_path)

        by_id = {stage.id: stage for stage in result}
        loaded = yaml.safe_load(flow_path.read_text())

        for index in (1, 2):
            copy_id = f"worker-{index}"
            wrapper = str(wrapper_base / copy_id)

            assert by_id[copy_id].fields["command"] == wrapper

            stage = next(entry for entry in loaded["stages"] if entry["id"] == copy_id)
            keys = list(stage)

            assert stage["command"] == wrapper
            assert stage["verify"] == [{"name": "check", "run": "echo ok", "timeout": "1h"}]
            assert keys.index("command") < keys.index("verify")
            # The first copy carries no depends_on; the second depends on the first.
            assert stage.get("depends_on") == (None if index == 1 else ["worker-1"])


class TestScriptStageDelivery:
    """The env delivery of a claimed script stage — the payload closure form."""

    def test_env_on_script_stage_patches_script_field(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """A claimed script stage's script is patched; no command is inserted; the closure carries the payload."""
        stages, workflow, flow_path, _original = _compile(
            tmp_path,
            'stages:\n  build:\n    env:\n      E: "1"\n',
            "name: Deploy\ndescription: d\n---\n\n"
            "build:\n  title: Build\n  script: |\n    echo building\n    echo done\n",
        )

        result = stage_env_wrappers.apply_stage_env_wrappers(stages, workflow, "claude", flow_path)

        by_id = {stage.id: stage for stage in result}
        wrapper = str(wrapper_base / "build")

        assert by_id["build"] is not {stage.id: stage for stage in stages}["build"]
        assert by_id["build"].fields["script"] == wrapper
        assert "command" not in by_id["build"].fields

        patched = flow_path.read_text()

        assert f"  script: {wrapper}\n" in patched
        assert "command:" not in patched

        loaded = yaml.safe_load(patched)
        stage = next(entry for entry in loaded["stages"] if entry["id"] == "build")

        assert stage["script"] == wrapper
        assert list(stage) == ["id", "name", "script"]

        assert (wrapper_base / "build").read_text() == "#!/bin/sh\nexport E=1\necho building\necho done\n"

    def test_script_stage_needs_no_agent(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """A claimed script stage wraps without any agent — ``global_agent=None`` raises nothing."""
        stages, workflow, flow_path, _original = _compile(
            tmp_path,
            'stages:\n  build:\n    env:\n      E: "1"\n',
            "name: Deploy\ndescription: d\n---\n\nbuild:\n  title: Build\n  script: echo ok\n",
        )

        result = stage_env_wrappers.apply_stage_env_wrappers(stages, workflow, None, flow_path)

        by_id = {stage.id: stage for stage in result}

        assert by_id["build"].fields["script"] == str(wrapper_base / "build")
        assert (wrapper_base / "build").read_text() == "#!/bin/sh\nexport E=1\necho ok\n"

    def test_script_closure_executes_env_and_payload(self, tmp_path: Path, wrapper_base: Path) -> None:
        """The generated closure exports the env and runs the authored payload — the delivery is real."""
        import subprocess

        _stages, workflow, flow_path, _original = _compile(
            tmp_path,
            "stages:\n  build:\n    env:\n      GREETING: hello env\n",
            "name: Deploy\ndescription: d\n---\n\n"
            'build:\n  title: Build\n  script: |\n    echo "$GREETING from $PWD-marker"\n    exit 0\n',
        )

        stage_env_wrappers.apply_stage_env_wrappers(_stages, workflow, None, flow_path)

        completed = subprocess.run(
            [str(wrapper_base / "build")],
            capture_output=True,
            text=True,
            check=False,
            env={"PATH": "/usr/bin:/bin"},
        )

        assert completed.returncode == 0
        assert "hello env from" in completed.stdout
        assert "marker" in completed.stdout

    def test_multiline_script_consumed_whole_and_following_fields_intact(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """The block-literal value is replaced whole; every other byte stays identical."""
        stages, workflow, flow_path, original = _compile(
            tmp_path,
            'stages:\n  build:\n    env:\n      E: "1"\n',
            "name: Deploy\ndescription: d\n---\n\n"
            "build:\n  title: Build\n"
            "  script: |\n    echo one\n\n    echo two\n"
            "  timeout: 5m\n"
            "review:\n  title: Review\n  depends_on: [build]\n",
        )

        stage_env_wrappers.apply_stage_env_wrappers(stages, workflow, "claude", flow_path)

        wrapper = str(wrapper_base / "build")
        expected = original.replace(
            "  script: |\n    echo one\n\n    echo two\n",
            f"  script: {wrapper}\n",
        )

        assert flow_path.read_text() == expected

        loaded = yaml.safe_load(flow_path.read_text())
        stage = next(entry for entry in loaded["stages"] if entry["id"] == "build")

        assert stage["script"] == wrapper
        assert stage["script_timeout"] == "5m"

        review = next(entry for entry in loaded["stages"] if entry["id"] == "review")

        assert review["depends_on"] == ["build"]

    def test_loop_expanded_script_copies_each_get_wrapper(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """Loop-expanded copies of an env-declaring script stage each receive their own payload wrapper."""
        stages, workflow, flow_path, _original = _compile(
            tmp_path,
            'stages:\n  worker:\n    loop: 2\n    env:\n      N: "9"\n',
            "name: Deploy\ndescription: d\n---\n\nworker:\n  title: Worker\n  script: echo run $N\n",
        )

        result = stage_env_wrappers.apply_stage_env_wrappers(stages, workflow, "claude", flow_path)

        by_id = {stage.id: stage for stage in result}
        loaded = yaml.safe_load(flow_path.read_text())

        for index in (1, 2):
            copy_id = f"worker-{index}"
            wrapper = str(wrapper_base / copy_id)

            assert by_id[copy_id].fields["script"] == wrapper

            stage = next(entry for entry in loaded["stages"] if entry["id"] == copy_id)

            assert stage["script"] == wrapper
            assert "command" not in stage
            assert (wrapper_base / copy_id).read_text() == "#!/bin/sh\nexport N=9\necho run $N\n"

    def test_mixed_script_and_agent_claims_each_patch_their_own_field(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """A script claim patches script; an agent claim of the same flow patches command."""
        stages, workflow, flow_path, _original = _compile(
            tmp_path,
            'stages:\n  build:\n    env:\n      E: "1"\n  review:\n    agent: codex\n    env:\n      R: "2"\n',
            "name: Deploy\ndescription: d\n---\n\n"
            "build:\n  title: Build\n  script: echo ok\n"
            "review:\n  title: Review\n",
        )

        result = stage_env_wrappers.apply_stage_env_wrappers(stages, workflow, "claude", flow_path)

        by_id = {stage.id: stage for stage in result}

        assert by_id["build"].fields["script"] == str(wrapper_base / "build")
        assert "command" not in by_id["build"].fields
        assert by_id["review"].fields["command"] == str(wrapper_base / "review")

        assert (wrapper_base / "build").read_text() == "#!/bin/sh\nexport E=1\necho ok\n"
        assert (wrapper_base / "review").read_text() == (
            '#!/bin/sh\nexport R=2\nexec /home/goga/bin/codex-as-claude.sh "$@"\n'
        )

    def test_illegal_env_key_on_script_stage_rejected_before_any_write(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """An illegal env key of a script stage is a strict pre-run error — no wrapper, no rewrite."""
        stages, workflow, flow_path, original = _compile(
            tmp_path,
            "stages:\n  build:\n    env:\n      BAD-KEY: v\n",
            "name: Deploy\ndescription: d\n---\n\nbuild:\n  title: Build\n  script: echo ok\n",
        )

        with pytest.raises(ValueError, match="BAD-KEY"):
            stage_env_wrappers.apply_stage_env_wrappers(stages, workflow, "claude", flow_path)

        assert flow_path.read_text() == original
        assert not wrapper_base.exists()

    def test_script_before_and_after_of_a_script_stage_stay_untouched(
        self,
        tmp_path: Path,
        wrapper_base: Path,
    ) -> None:
        """The exact ``  script:`` prefix never captures ``script_before``/``script_after``."""
        stages, workflow, flow_path, original = _compile(
            tmp_path,
            'stages:\n  build:\n    env:\n      E: "1"\n',
            "name: Deploy\ndescription: d\n---\n\n"
            "build:\n"
            "  title: Build\n"
            "  before_script: echo prep\n"
            "  script: echo run\n"
            "  after_script: echo teardown\n",
        )

        stage_env_wrappers.apply_stage_env_wrappers(stages, workflow, "claude", flow_path)

        wrapper = str(wrapper_base / "build")
        expected = original.replace("  script: echo run\n", f"  script: {wrapper}\n")

        assert flow_path.read_text() == expected

        assert (wrapper_base / "build").read_text() == "#!/bin/sh\nexport E=1\necho run\n"
