from __future__ import annotations

import inspect
import os
import sys
from pathlib import Path
from unittest import mock
from unittest.mock import call

import pytest
from goga.config import PipelineConfig, ProjectConfig
from goga.config.hooks import AppliedAmendment, ConfigHooks, ConfigOverlay
from goga.docker import encode_extra_env, encode_home_profiles
from goga.pipeline import run_pipeline, write_afm_config
from goga.pipeline.compiler import (
    FlowDocument,
    FlowTeamMember,
    PipelineDocument,
    PipelineRoles,
    StructuralError,
)
from goga.pipeline.hooks import ToolContribution, WorkflowOverlay, merge_workflow_overlay
from goga.pipeline.workflow import (
    WorkflowAssistant,
    WorkflowDelegation,
    WorkflowDocument,
    WorkflowStage,
)

from tests.pipeline.conftest import (
    PROMPT_STEMS,
    fake_documents,
    patch_defaults,
    write_defaults,
    write_pipeline,
)

# goga.pipeline.run_pipeline is shadowed in the package __init__ by the
# run_pipeline function, so a string-based mock.patch path walking through it
# fails on Python 3.10. Resolve the real module via sys.modules and patch its
# run_flow / compile_flow attributes directly. Per [[feedback_mock_patch_module_shadowing]].
_run_pipeline_module = sys.modules["goga.pipeline.run_pipeline"]


class TestRunPipelineContract:
    def test_run_pipeline_importable_from_facade(self) -> None:
        """run_pipeline is importable from the goga.pipeline facade."""
        assert run_pipeline is not None

    def test_run_pipeline_signature_matches_contract(self) -> None:
        """run_pipeline exposes the full 10-parameter contract signature.

        ``(name, project_dir, user_dir, port, workflow, no_workflow, profile,
        skip, parallel, fail_on_error)`` — the workflow decision, the profile
        activation channel, the skip names, and the CLI fail-fast decision
        arrive as explicit parameters after ``port``.
        """
        signature = inspect.signature(run_pipeline)
        parameters = list(signature.parameters)

        assert parameters == [
            "name",
            "project_dir",
            "user_dir",
            "port",
            "workflow",
            "no_workflow",
            "profile",
            "skip",
            "parallel",
            "fail_on_error",
        ]
        assert signature.parameters["fail_on_error"].default is False

    def test_run_pipeline_returns_zero_on_success(self, tmp_path: Path, afm_dir: Path) -> None:
        """run_pipeline returns 0 on a successful compile + afm invocation."""
        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents()),
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0),
        ):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user_pipelines", 50321)

        assert exit_code == 0


class TestRunPipelineLogic:
    def test_run_pipeline_passes_compiled_flow_path_and_port_to_run_flow(self, tmp_path: Path, afm_dir: Path) -> None:
        """run_flow receives the compiled flow.yml path (not the DSL path) and the port."""
        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents()),
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0) as mock_run_flow,
        ):
            run_pipeline("deploy", project_dir, tmp_path / "user_pipelines", 50321)

        mock_run_flow.assert_called_once_with(
            afm_dir / "flow.yml", 50321, max_parallel=None, exit_on_fail=False, env={}
        )

    def test_run_pipeline_resolves_user_source_when_only_in_user_dir(
        self, tmp_path: Path, afm_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A pipeline only in user_dir still compiles + runs against its source path."""
        project_dir = tmp_path / "pipelines"
        project_dir.mkdir()
        user_dir = tmp_path / "user_pipelines"
        write_pipeline(user_dir)
        # resolve_project_name derives the in-container project name from git — pin
        # it to a known value so the exact compile_flow call assertion is deterministic.
        monkeypatch.setattr(_run_pipeline_module, "resolve_project_name", lambda: "widget")

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents()) as mock_compile,
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0) as mock_run_flow,
        ):
            exit_code = run_pipeline("deploy", project_dir, user_dir, 50321)

        assert exit_code == 0
        # compile_flow receives the user-dir pipeline path (resolved), the flow
        # path, the resolved workflow (None — no workflow env, no basename
        # file at <cwd>/.goga/workflows/deploy.yml), the in-container
        # project root as root_dir (resolved from Path.cwd()), the resolved
        # project_name (OUTPUT-only context derived from git at step 7), and
        # the effective global agent (None — the autouse minimal config
        # carries no agent and no workflow resolved).
        mock_compile.assert_called_once_with(
            (user_dir / "deploy.yml").resolve(),
            afm_dir / "flow.yml",
            workflow=None,
            root_dir=str(Path.cwd().resolve()),
            project_name="widget",
            global_agent=None,
        )
        mock_run_flow.assert_called_once_with(
            afm_dir / "flow.yml", 50321, max_parallel=None, exit_on_fail=False, env={}
        )

    def test_run_pipeline_returns_nonzero_when_name_not_found(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A missing pipeline name returns nonzero without invoking compile_flow or run_flow."""
        project_dir = tmp_path / "pipelines"
        user_dir = tmp_path / "user_pipelines"

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow") as mock_compile,
            mock.patch.object(_run_pipeline_module, "run_flow") as mock_run_flow,
        ):
            exit_code = run_pipeline("nonexistent", project_dir, user_dir, 50321)

        assert exit_code != 0
        mock_compile.assert_not_called()
        mock_run_flow.assert_not_called()
        captured = capsys.readouterr()
        assert "missing" in captured.err

    def test_run_pipeline_rejects_yml_suffixed_name(self, tmp_path: Path, afm_dir: Path) -> None:
        """A name carrying the '.yml' suffix never matches (entry names are extension-less)."""
        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow") as mock_compile,
            mock.patch.object(_run_pipeline_module, "run_flow") as mock_run_flow,
        ):
            exit_code = run_pipeline("deploy.yml", project_dir, tmp_path / "user_pipelines", 50321)

        assert exit_code != 0
        mock_compile.assert_not_called()
        mock_run_flow.assert_not_called()

    def test_run_pipeline_propagates_run_flow_exit_code(self, tmp_path: Path, afm_dir: Path) -> None:
        """run_pipeline propagates run_flow's exit code unchanged."""
        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents()),
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=7),
        ):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user_pipelines", 50321)

        assert exit_code == 7

    def test_run_pipeline_propagates_missing_binary_exit_code(self, tmp_path: Path, afm_dir: Path) -> None:
        """run_pipeline propagates run_flow's 127 (missing afm binary) exit code."""
        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents()),
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=127),
        ):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user_pipelines", 50321)

        assert exit_code == 127

    def test_run_pipeline_forwards_distinct_port_values(self, tmp_path: Path, afm_dir: Path) -> None:
        """The port integer is forwarded verbatim to run_flow — single source of truth."""
        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents()),
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0) as mock_run_flow,
        ):
            run_pipeline("deploy", project_dir, tmp_path / "user_pipelines", 8080)

        assert mock_run_flow.call_args == call(
            afm_dir / "flow.yml", 8080, max_parallel=None, exit_on_fail=False, env={}
        )

    def test_run_pipeline_threads_parallel_to_run_flow(self, tmp_path: Path, afm_dir: Path) -> None:
        """parallel=4 reaches run_flow as max_parallel=4 (host -p/--parallel → afm --max-parallel)."""
        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents()),
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0) as mock_run_flow,
        ):
            run_pipeline("deploy", project_dir, tmp_path / "user_pipelines", 50321, parallel=4)

        # max_parallel=4 threads straight through to run_flow — afm then receives
        # ``--max-parallel 4``. ``parallel`` is compilation-orthogonal, so
        # compile_flow is unaffected (the mock still returns the canned docs).
        mock_run_flow.assert_called_once_with(afm_dir / "flow.yml", 50321, max_parallel=4, exit_on_fail=False, env={})

    def test_run_pipeline_parallel_none_default(self, tmp_path: Path, afm_dir: Path) -> None:
        """Omitting parallel threads max_parallel=None to run_flow (flag omitted downstream)."""
        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents()),
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0) as mock_run_flow,
        ):
            run_pipeline("deploy", project_dir, tmp_path / "user_pipelines", 50321)

        # None reaches run_flow verbatim ⇒ run_flow omits --max-parallel (backward compat).
        mock_run_flow.assert_called_once_with(
            afm_dir / "flow.yml", 50321, max_parallel=None, exit_on_fail=False, env={}
        )

    def test_run_pipeline_threads_fail_on_error_to_run_flow(self, tmp_path: Path, afm_dir: Path) -> None:
        """fail_on_error=True reaches run_flow as exit_on_fail=True (click --fail-on-error → afm --exit-on-fail)."""
        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents()),
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0) as mock_run_flow,
        ):
            run_pipeline("deploy", project_dir, tmp_path / "user_pipelines", 50321, fail_on_error=True)

        # exit_on_fail=True threads straight through to run_flow — afm then receives
        # ``--exit-on-fail``. The decision is compilation-orthogonal, so
        # compile_flow is unaffected (the mock still returns the canned docs).
        mock_run_flow.assert_called_once_with(afm_dir / "flow.yml", 50321, max_parallel=None, exit_on_fail=True, env={})

    def test_run_pipeline_fail_on_error_false_default(self, tmp_path: Path, afm_dir: Path) -> None:
        """Omitting fail_on_error threads exit_on_fail=False to run_flow (flag omitted downstream)."""
        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents()),
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0) as mock_run_flow,
        ):
            run_pipeline("deploy", project_dir, tmp_path / "user_pipelines", 50321)

        # False reaches run_flow verbatim ⇒ run_flow omits --exit-on-fail (backward compat).
        assert mock_run_flow.call_args.kwargs["exit_on_fail"] is False

    def test_run_pipeline_afm_dir_not_set_raises_runtime_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Missing AFM_DIR raises RuntimeError before compile_flow or run_flow run."""
        monkeypatch.delenv("AFM_DIR", raising=False)
        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow") as mock_compile,
            mock.patch.object(_run_pipeline_module, "run_flow") as mock_run_flow,
            pytest.raises(RuntimeError, match="AFM_DIR not set"),
        ):
            run_pipeline("deploy", project_dir, tmp_path / "user_pipelines", 50321)

        mock_compile.assert_not_called()
        mock_run_flow.assert_not_called()

    def test_run_pipeline_propagates_structural_error_from_compile_flow(self, tmp_path: Path, afm_dir: Path) -> None:
        """A structural DSL error from compile_flow propagates unchanged; run_flow is not called."""
        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(
                _run_pipeline_module,
                "compile_flow",
                side_effect=StructuralError("unsupported body format"),
            ),
            mock.patch.object(_run_pipeline_module, "run_flow") as mock_run_flow,
            pytest.raises(StructuralError, match="unsupported body format"),
        ):
            run_pipeline("deploy", project_dir, tmp_path / "user_pipelines", 50321)

        mock_run_flow.assert_not_called()

    def test_run_pipeline_calls_compile_then_run_flow_in_order(self, tmp_path: Path, afm_dir: Path) -> None:
        """compile_flow runs before run_flow."""
        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)
        order: list[str] = []

        def _compile(*args: object, **kwargs: object) -> tuple[PipelineDocument, FlowDocument]:
            order.append("compile")
            return fake_documents()

        def _run(*args: object, **kwargs: object) -> int:
            order.append("run")
            return 0

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", side_effect=_compile),
            mock.patch.object(_run_pipeline_module, "run_flow", side_effect=_run),
        ):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user_pipelines", 50321)

        assert exit_code == 0
        assert order == ["compile", "run"]

    def test_run_pipeline_resolves_relative_afm_dir_to_absolute(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A relative AFM_DIR is resolved to an absolute flow_path before reaching compile_flow."""
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("AFM_DIR", ".afm")
        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)
        captured: dict[str, Path] = {}

        def _capture(pipeline_path: Path, flow_path: Path, **kwargs: object) -> tuple[PipelineDocument, FlowDocument]:
            captured["flow_path"] = flow_path
            return fake_documents()

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", side_effect=_capture),
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0),
        ):
            run_pipeline("deploy", project_dir, tmp_path / "user_pipelines", 50321)

        assert captured["flow_path"].is_absolute()
        assert captured["flow_path"] == (tmp_path / ".afm").resolve() / "flow.yml"

    def test_run_pipeline_forwards_cwd_as_root_dir(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """The ``run_pipeline`` routine forwards the in-container project root (``Path.cwd()``) as ``root_dir``.

        The host-side launcher sets ``workdir=/workspace`` and bind-mounts the
        project there, so ``Path.cwd()`` inside the container is the single
        source of truth for the afm ``root_dir`` directive. Mirrors the mount
        decision rather than re-declaring the literal.
        """
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("AFM_DIR", str(tmp_path / ".afm"))
        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)
        captured: dict[str, object] = {}

        def _capture(pipeline_path: Path, flow_path: Path, **kwargs: object) -> tuple[PipelineDocument, FlowDocument]:
            captured["root_dir"] = kwargs.get("root_dir")
            return fake_documents()

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", side_effect=_capture),
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0),
        ):
            run_pipeline("deploy", project_dir, tmp_path / "user_pipelines", 50321)

        # root_dir is the resolved in-container CWD — single source of truth,
        # not a re-declared literal.
        assert captured["root_dir"] == str(tmp_path.resolve())

    def test_run_pipeline_empty_afm_dir_raises_runtime_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An empty-string AFM_DIR is treated as unset and raises RuntimeError.

        A bare ``is None`` check would let ``""`` through, ``Path("").resolve()`` to
        the cwd, and silently write ``flow.yml`` there — this guards that misconfiguration.
        """
        monkeypatch.setenv("AFM_DIR", "")
        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow") as mock_compile,
            mock.patch.object(_run_pipeline_module, "run_flow") as mock_run_flow,
            pytest.raises(RuntimeError, match="AFM_DIR not set"),
        ):
            run_pipeline("deploy", project_dir, tmp_path / "user_pipelines", 50321)

        mock_compile.assert_not_called()
        mock_run_flow.assert_not_called()

    def test_run_pipeline_writes_compiled_flow_file_for_real_compile(self, tmp_path: Path, afm_dir: Path) -> None:
        """A real (un-mocked) compile step writes a valid flow-file at AFM_DIR/flow.yml.

        Unlike the wiring tests, ``compile_flow`` is NOT mocked — this drives the real
        DSL → flow-file write through ``run_pipeline`` and confirms ``run_flow`` receives
        the compiled path. Locks in the end-to-end compile → run contract that the
        mocked tests cannot verify.
        """
        import yaml

        # compile_flow requires flow_path.parent to already exist.
        afm_dir.mkdir(parents=True)
        project_dir = tmp_path / "pipelines"
        project_dir.mkdir()
        (project_dir / "deploy.yml").write_text(
            "name: Deploy\n"
            "description: Deploy pipeline\n"
            "---\n"
            "\n"
            "- name: build\n"
            "  title: Build\n"
            "  prompt: Build it\n"
            "- name: ship\n"
            "  title: Ship\n"
            "  prompt: Ship it\n",
        )

        with mock.patch.object(_run_pipeline_module, "run_flow", return_value=0) as mock_run_flow:
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user_pipelines", 50321)

        assert exit_code == 0

        # The compiled flow-file exists at AFM_DIR/flow.yml and parses as valid YAML.
        flow_path = afm_dir / "flow.yml"
        assert flow_path.is_file()
        loaded = yaml.safe_load(flow_path.read_text())
        assert loaded["name"] == "Deploy"
        assert [stage["id"] for stage in loaded["stages"]] == ["build", "ship"]
        # Position-derived depends_on: first stage none, second depends on its predecessor.
        assert "depends_on" not in loaded["stages"][0]
        assert loaded["stages"][1]["depends_on"] == ["build"]

        # run_flow received the compiled flow path (not the DSL path) and the port.
        mock_run_flow.assert_called_once_with(flow_path, 50321, max_parallel=None, exit_on_fail=False, env={})

    def test_run_pipeline_threads_real_role_override_through_full_chain(self, tmp_path: Path, afm_dir: Path) -> None:
        """A real ``roles`` header block threads verbatim through the whole chain.

        Unlike the materialization tests below (which mock ``compile_flow``), this
        drives the real parse_dsl → compile_flow → run_pipeline path with a real
        pipeline-file carrying an inline ``roles.planner`` override. The override
        must land byte-for-byte at ``<AFM_DIR>/prompts/planning.md`` (the planner
        role's afm stem via ``translate_role``), and the non-overridden roles plus
        summary must fall back to the REAL package defaults (the resolver is NOT
        patched). This is the headline feature's truest path — a regression that
        normalized or trimmed the override text (e.g. an added ``.strip()``, or a
        block-scalar/normalization mismatch between parse and write) would break
        it.
        """
        afm_dir.mkdir(parents=True)
        project_dir = tmp_path / "pipelines"
        project_dir.mkdir()
        override = "Custom planning prompt.\nLine two.\n"
        (project_dir / "deploy.yml").write_text(
            "name: Deploy\n"
            "description: Deploy pipeline\n"
            "roles:\n"
            "  planner: |\n"
            "    Custom planning prompt.\n"
            "    Line two.\n"
            "---\n"
            "\n"
            "- name: build\n"
            "  title: Build\n"
            "  prompt: Build it\n",
        )

        with mock.patch.object(_run_pipeline_module, "run_flow", return_value=0):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user", 50321)

        assert exit_code == 0
        prompts_dir = afm_dir / "prompts"
        # The planner override lands at planning.md verbatim — no normalization.
        assert (prompts_dir / "planning.md").read_text() == override
        # Non-overridden roles + summary fall back to the real package defaults.
        for stem in ("implementation", "review", "summary"):
            assert (prompts_dir / f"{stem}.md").read_text() != ""


class TestRunPipelineGateEnvDelivery:
    """Step 15 (gate half) — the per-step gate env wrappers apply as a post-compile verify-step patch."""

    def test_run_pipeline_delivers_gate_step_env_through_wrappers(
        self,
        tmp_path: Path,
        isolated_cwd: Path,
        afm_dir: Path,
    ) -> None:
        """A workflow gate step carrying env compiles, then its verify run/command lines point at wrappers.

        The real (un-mocked) compile chain runs through ``run_pipeline``; the
        gate env delivery then rewrites the claimed steps' lines in the
        written flow-file and generates the closures under the (autouse
        redirected) container-local base.
        """
        import yaml

        afm_dir.mkdir(parents=True)
        workflows_dir = tmp_path / ".goga" / "workflows"
        workflows_dir.mkdir(parents=True)
        (workflows_dir / "deploy.yml").write_text(
            "stages:\n"
            "  build:\n"
            "    gates:\n"
            "      - name: tests\n"
            "        script: pytest -q\n"
            "        env:\n"
            "          FOO: bar\n"
            "      - name: review\n"
            "        agent: codex\n"
            "        prompt: Review.\n"
            "        env:\n"
            "          MODEL: gpt\n"
        )

        project_dir = tmp_path / "pipelines"
        project_dir.mkdir()
        (project_dir / "deploy.yml").write_text(
            "name: Deploy\ndescription: Deploy pipeline\n---\n\n- name: build\n  title: Build\n  prompt: Build it\n",
        )

        with mock.patch.object(_run_pipeline_module, "run_flow", return_value=0):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user_pipelines", 50321)

        assert exit_code == 0

        loaded = yaml.safe_load((afm_dir / "flow.yml").read_text())
        steps = loaded["stages"][0]["verify"]

        script_wrapper = Path(steps[0]["run"])
        agent_wrapper = Path(steps[1]["command"])

        assert script_wrapper.parent == tmp_path / "goga-gate-env"
        assert script_wrapper.name == "build+0+tests"
        assert agent_wrapper.name == "build+1+review"
        assert script_wrapper.read_text() == "#!/bin/sh\nexport FOO=bar\npytest -q\n"
        assert agent_wrapper.read_text() == (
            '#!/bin/sh\nexport MODEL=gpt\nexec /home/goga/bin/codex-as-claude.sh "$@"\n'
        )

    @pytest.mark.parametrize("configured_credentials", [False, True], ids=["ambient", "launch-layer"])
    def test_run_pipeline_delivers_claude_gate_step_env_with_credentials(
        self,
        tmp_path: Path,
        isolated_cwd: Path,
        afm_dir: Path,
        monkeypatch: pytest.MonkeyPatch,
        configured_credentials: bool,
    ) -> None:
        """A claude gate step keeps its env delivery and authenticates — the two-step shape.

        The no-env claude step compiles to the bare alias ``command: claude``
        (the engine's verifier credential exception — the delivery touches
        nothing); the env-carrying claude step gets its closure with the
        captured ``ANTHROPIC_API_KEY``/``ANTHROPIC_BASE_URL`` re-injected
        beneath the authored env, so the wrapper-path verifier that the
        engine strips the pair from authenticates anyway.
        """
        import yaml

        afm_dir.mkdir(parents=True)
        workflows_dir = tmp_path / ".goga" / "workflows"
        workflows_dir.mkdir(parents=True)
        workflow_env = ""
        if configured_credentials:
            (tmp_path / ".goga" / "config.yml").write_text(
                "language: python\npipeline:\n  env:\n"
                "    ANTHROPIC_API_KEY: fixture-config\n"
                "    ANTHROPIC_BASE_URL: https://config.example\n",
            )
            workflow_env = "env:\n  ANTHROPIC_BASE_URL: https://proxy.example\n"
            monkeypatch.setenv("GOGA_EXTRA_ENV", encode_extra_env(["ANTHROPIC_API_KEY=sk-test"]))
            monkeypatch.setenv("ANTHROPIC_API_KEY", "fixture-ambient")
            monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://ambient.example")
        else:
            monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
            monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://proxy.example")
        (workflows_dir / "deploy.yml").write_text(
            workflow_env + "stages:\n"
            "  build:\n"
            "    gates:\n"
            "      - name: review\n"
            "        agent: claude\n"
            "        prompt: Review.\n"
            "      - name: strict-review\n"
            "        agent: claude\n"
            "        prompt: Review strictly.\n"
            "        env:\n"
            "          REVIEW_STRICTNESS: strict\n",
        )

        project_dir = tmp_path / "pipelines"
        project_dir.mkdir()
        (project_dir / "deploy.yml").write_text(
            "name: Deploy\ndescription: Deploy pipeline\n---\n\n- name: build\n  title: Build\n  prompt: Build it\n",
        )

        with mock.patch.object(_run_pipeline_module, "run_flow", return_value=0) as mock_run_flow:
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user_pipelines", 50321)

        assert exit_code == 0
        if configured_credentials:
            assert mock_run_flow.call_args.kwargs["env"] == {
                "ANTHROPIC_API_KEY": "sk-test",
                "ANTHROPIC_BASE_URL": "https://proxy.example",
            }

        loaded = yaml.safe_load((afm_dir / "flow.yml").read_text())
        steps = loaded["stages"][0]["verify"]

        assert steps[0]["command"] == "claude"
        review_wrapper = Path(steps[1]["command"])
        assert review_wrapper.parent == tmp_path / "goga-gate-env"
        assert review_wrapper.name == "build+1+strict-review"
        assert review_wrapper.read_text() == (
            "#!/bin/sh\n"
            "export ANTHROPIC_API_KEY=sk-test\n"
            "export ANTHROPIC_BASE_URL=https://proxy.example\n"
            "export REVIEW_STRICTNESS=strict\n"
            'exec /home/goga/bin/claude-as-claude.sh "$@"\n'
        )

    def test_run_pipeline_without_gate_env_keeps_flow_byte_identical(
        self,
        tmp_path: Path,
        isolated_cwd: Path,
        afm_dir: Path,
    ) -> None:
        """A workflow whose gates carry no env maps is neither read nor rewritten by the delivery."""
        afm_dir.mkdir(parents=True)
        workflows_dir = tmp_path / ".goga" / "workflows"
        workflows_dir.mkdir(parents=True)
        (workflows_dir / "deploy.yml").write_text(
            "stages:\n  build:\n    gates:\n      - name: tests\n        script: pytest -q\n",
        )

        project_dir = tmp_path / "pipelines"
        project_dir.mkdir()
        (project_dir / "deploy.yml").write_text(
            "name: Deploy\ndescription: Deploy pipeline\n---\n\n- name: build\n  title: Build\n  prompt: Build it\n",
        )

        with (
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0),
        ):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user_pipelines", 50321)

        assert exit_code == 0
        assert "run: pytest -q" in (afm_dir / "flow.yml").read_text()
        assert not (tmp_path / "goga-gate-env").exists()


class TestRunPipelineStageEnvDelivery:
    """Step 15 — the per-stage env delivery through the full run chain.

    The stage-env forms the run coordination patches after the real compile:
    the payload-closure form of a script stage and the combined delivery of
    stage env with gate-step env on one stage (the two sequential patches of
    steps 14/14b over the same written flow-file).
    """

    @pytest.fixture
    def stage_wrapper_base(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        """Relocate the stage wrapper base into the tmp tree and return its path."""
        from goga.pipeline import stage_env_wrappers

        base = tmp_path / "goga-stage-env"
        monkeypatch.setattr(stage_env_wrappers, "_WRAPPER_BASE", base)

        return base

    def test_run_pipeline_delivers_script_stage_env_through_payload_closure(
        self,
        tmp_path: Path,
        isolated_cwd: Path,
        afm_dir: Path,
        stage_wrapper_base: Path,
    ) -> None:
        """A script stage with a stage env gets the payload closure — its script field points at the wrapper.

        The real (un-mocked) compile chain runs through ``run_pipeline``; the
        stage env delivery then patches the claimed stage's ``script:`` line in
        the written flow-file and generates the closure under the redirected
        container-local base. No agent resolves on this path — the config's
        ``pipeline`` section carries no agent. The workflow also declares a
        global ``env`` key: it reaches the stage ambiently through the afm
        launch layer, never through the stage closure — the closure exports
        only the stage's own values.
        """
        import yaml

        afm_dir.mkdir(parents=True)
        workflows_dir = tmp_path / ".goga" / "workflows"
        workflows_dir.mkdir(parents=True)
        (workflows_dir / "deploy.yml").write_text(
            "env:\n  GLOBAL_KEY: gv\nstages:\n  build:\n    env:\n      FOO: bar\n"
        )

        project_dir = tmp_path / "pipelines"
        project_dir.mkdir()
        (project_dir / "deploy.yml").write_text(
            "name: Deploy\ndescription: Deploy pipeline\n---\n\n- name: build\n  title: Build\n  script: pytest -q\n",
        )

        with mock.patch.object(_run_pipeline_module, "run_flow", return_value=0):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user_pipelines", 50321)

        assert exit_code == 0

        wrapper = str(stage_wrapper_base / "build")

        loaded = yaml.safe_load((afm_dir / "flow.yml").read_text())
        stage = next(entry for entry in loaded["stages"] if entry["id"] == "build")

        assert stage["script"] == wrapper
        assert "command" not in stage
        closure = (stage_wrapper_base / "build").read_text()
        assert closure == "#!/bin/sh\nexport FOO=bar\npytest -q\n"
        # The workflow's global env key stays out of the per-stage closure —
        # it rides the afm launch layer, not the wrapper.
        assert "GLOBAL_KEY" not in closure

    def test_run_pipeline_delivers_stage_and_gate_env_on_one_stage(
        self,
        tmp_path: Path,
        isolated_cwd: Path,
        afm_dir: Path,
        stage_wrapper_base: Path,
    ) -> None:
        """Stage env and gate-step env on one stage compose — both patches land in one written flow-file.

        Step 15 patches the stage's ``command:`` line to the exec closure
        (the workflow stage declares its own agent); the gate half then patches the
        gate step's ``run:`` line to its gate closure over the same file —
        neither delivery disturbs the other.
        """
        import yaml

        afm_dir.mkdir(parents=True)
        workflows_dir = tmp_path / ".goga" / "workflows"
        workflows_dir.mkdir(parents=True)
        (workflows_dir / "deploy.yml").write_text(
            "stages:\n"
            "  build:\n"
            "    agent: codex\n"
            "    env:\n"
            "      FOO: bar\n"
            "    gates:\n"
            "      - name: tests\n"
            "        script: pytest -q\n"
            "        env:\n"
            "          GATE_KEY: gv\n"
        )

        project_dir = tmp_path / "pipelines"
        project_dir.mkdir()
        (project_dir / "deploy.yml").write_text(
            "name: Deploy\ndescription: Deploy pipeline\n---\n\n- name: build\n  title: Build\n  prompt: Build it\n",
        )

        with mock.patch.object(_run_pipeline_module, "run_flow", return_value=0):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user_pipelines", 50321)

        assert exit_code == 0

        loaded = yaml.safe_load((afm_dir / "flow.yml").read_text())
        stage = next(entry for entry in loaded["stages"] if entry["id"] == "build")

        assert stage["command"] == str(stage_wrapper_base / "build")
        assert stage["verify"][0]["run"] == str(tmp_path / "goga-gate-env" / "build+0+tests")

        assert (stage_wrapper_base / "build").read_text() == (
            '#!/bin/sh\nexport FOO=bar\nexec /home/goga/bin/codex-as-claude.sh "$@"\n'
        )
        assert (tmp_path / "goga-gate-env" / "build+0+tests").read_text() == (
            "#!/bin/sh\nexport GATE_KEY=gv\npytest -q\n"
        )


class TestRunPipelineSkipStages:
    """Step 7 — merge the ``skip`` parameter names onto the resolved workflow
    via :func:`apply_skip_stages`, then forward the merged document to
    ``compile_flow``.

    Each test mocks ``compile_flow``/``run_flow`` (the real ``compile_flow``
    end-to-end scenarios live in the integration tests) and isolates CWD so the
    workflow-resolution path (``<cwd>/.goga/workflows/<name>.yml``) is hermetic.
    Materialization falls back to the REAL package defaults (the resolver is NOT
    patched here), so ``compile_flow`` returning ``roles=None`` is sufficient.
    """

    def test_run_pipeline_skip_names_forwarded(
        self, tmp_path: Path, afm_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """skip=["build", "test"] → a merged skip-doc is forwarded to compile_flow.

        With no workflow-file at ``<cwd>/.goga/workflows/deploy.yml``, step 6
        resolves ``workflow=None``; step 7 then merges the skip names into a
        fresh document whose ``build``/``test`` stages carry ``skip=True``.
        """
        monkeypatch.chdir(tmp_path)
        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents()) as mock_compile,
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0),
        ):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user", 50321, skip=["build", "test"])

        assert exit_code == 0
        wf = mock_compile.call_args.kwargs["workflow"]
        assert wf is not None
        assert set(wf.stages.keys()) == {"build", "test"}
        assert all(wf.stages[name].skip is True for name in wf.stages)

    def test_run_pipeline_skip_none_is_noop(
        self, tmp_path: Path, afm_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An omitted ``skip`` leaves the resolved workflow unchanged (None)."""
        monkeypatch.chdir(tmp_path)
        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents()) as mock_compile,
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0),
        ):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user", 50321)

        assert exit_code == 0
        # Regression-safe: behaves exactly as before the skip channel existed.
        assert mock_compile.call_args.kwargs["workflow"] is None

    def test_run_pipeline_skip_merges_onto_resolved_workflow(
        self, tmp_path: Path, afm_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Skip directives merge ONTO a basename-resolved workflow (AC4).

        The workflow-file ``<cwd>/.goga/workflows/deploy.yml`` carries a ``build``
        override (``agent: codex``); ``skip=["review"]`` merges a skip entry on
        top. The merged doc preserves the resolved ``build.agent`` and carries a
        fresh ``review`` skip stage (skip wins only for skipped names).
        """
        monkeypatch.chdir(tmp_path)

        workflows_dir = tmp_path / ".goga" / "workflows"
        workflows_dir.mkdir(parents=True)
        (workflows_dir / "deploy.yml").write_text("stages:\n  build:\n    agent: codex\n")

        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents()) as mock_compile,
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0),
        ):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user", 50321, skip=["review"])

        assert exit_code == 0
        wf = mock_compile.call_args.kwargs["workflow"]
        assert wf is not None
        # Resolved override preserved (the skip did not touch "build").
        assert wf.stages["build"].agent == "codex"
        assert wf.stages["build"].skip is False
        # Merged skip directive applied only to "review".
        assert wf.stages["review"].skip is True

    def test_run_pipeline_skip_list_forwarded_verbatim(
        self, tmp_path: Path, afm_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The skip list travels verbatim — no dedup, no filtering (edge).

        Host-side performs no skip-name validation or dedup anywhere; the
        merged document carries exactly the requested names (a repeated name
        collapses onto one map key — dict semantics, not launcher logic).
        """
        monkeypatch.chdir(tmp_path)
        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents()) as mock_compile,
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0),
        ):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user", 50321, skip=["build", "build"])

        assert exit_code == 0
        wf = mock_compile.call_args.kwargs["workflow"]
        assert set(wf.stages.keys()) == {"build"}
        assert wf.stages["build"].skip is True

    def test_run_pipeline_skip_composes_under_no_workflow(
        self, tmp_path: Path, afm_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Skip names still merge under a disabled decision — the merged doc, not the raw resolution.

        ``no_workflow=True`` nulls the decision and resolves no workflow
        (step 6 returns ``None``), but step 7 still synthesizes the skip-only
        document and forwards it to ``compile_flow`` — the run composes the
        same stages a card with the same flags composes. The existing
        auto-match workflow proves the negative: its directive must not leak
        into the merged document.
        """
        monkeypatch.chdir(tmp_path)

        workflows_dir = tmp_path / ".goga" / "workflows"
        workflows_dir.mkdir(parents=True)
        (workflows_dir / "deploy.yml").write_text("stages:\n  build:\n    agent: codex\n")

        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents()) as mock_compile,
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0),
        ):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user", 50321, no_workflow=True, skip=["review"])

        assert exit_code == 0
        wf = mock_compile.call_args.kwargs["workflow"]
        # Not the raw None resolution — the merged skip-only document.
        assert wf is not None
        # The auto-match workflow's directive must not leak (decision disabled).
        assert "build" not in wf.stages
        # The synthesis carries exactly the requested skip name.
        assert set(wf.stages.keys()) == {"review"}
        assert wf.stages["review"].skip is True


class TestRunPipelineSkipStagesIntegration:
    """Step 7 end-to-end through the REAL ``compile_flow``.

    Unlike :class:`TestRunPipelineSkipStages`, ``compile_flow`` is NOT mocked
    here — the :func:`apply_skip_stages`-synthesized document is consumed by the
    real 4pre (strict name validation) + 4skip (remove + reconnect
    ``depends_on``) + empty-body guard machinery, and the compiled
    ``<AFM_DIR>/flow.yml`` is read back. Only ``run_flow`` is patched (→ 0) so
    afm never runs. CWD is isolated so the basename workflow-resolution path
    (``<cwd>/.goga/workflows/<name>.yml``) is hermetic: no workflow-file means
    step 6 resolves ``workflow=None``, and step 7 merges the skip names onto a
    fresh document.
    """

    def _write_stages_pipeline(self, directory: Path, body: str, name: str = "deploy") -> None:
        """Write a STAGES-format pipeline file (header + mapping body).

        Pattern mirrors ``tests/pipeline/compiler/fixtures/compile_flow/stages.yml``.
        The inline body is test content, not a contract.
        """
        directory.mkdir(parents=True, exist_ok=True)
        (directory / f"{name}.yml").write_text(f"name: Deploy\ndescription: Deploy pipeline\n---\n\n{body}")

    def test_run_pipeline_skip_removes_stage_from_compiled_flow(
        self, tmp_path: Path, afm_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A skip name drops the named stage and reconnects dependents end-to-end.

        A STAGES deploy.yml (``build`` → ``test`` → ``review``) with
        ``skip=["build"]`` compiles through the real ``compile_flow``:
        ``build`` is removed, ``test`` reconnected to nothing, ``review`` still
        depends on ``test``. Proves Data Flow Scenario 2 (workflow-less skip)
        end-to-end.
        """
        import yaml

        monkeypatch.chdir(tmp_path)
        afm_dir.mkdir(parents=True)
        project_dir = tmp_path / "pipelines"
        self._write_stages_pipeline(
            project_dir,
            "build:\n"
            "  title: Build\n"
            "\n"
            "test:\n"
            "  title: Test\n"
            "  depends_on:\n"
            "    - build\n"
            "\n"
            "review:\n"
            "  title: Review\n"
            "  depends_on:\n"
            "    - test\n",
        )

        with mock.patch.object(_run_pipeline_module, "run_flow", return_value=0):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user", 50321, skip=["build"])

        assert exit_code == 0

        compiled = yaml.safe_load((afm_dir / "flow.yml").read_text())
        stage_ids = [stage["id"] for stage in compiled["stages"]]
        assert "build" not in stage_ids
        assert set(stage_ids) == {"test", "review"}
        # workflow-less skip → workflow.prompt is None → prompt omitted from flow.
        assert compiled.get("prompt") is None
        # 4skip rewiring: ``test``'s reference to the removed ``build`` collapses
        # to nothing (explicit empty list), while ``review`` still depends on
        # ``test`` unchanged.
        by_id = {stage["id"]: stage for stage in compiled["stages"]}
        assert by_id["test"].get("depends_on") == []
        assert by_id["review"].get("depends_on") == ["test"]

    def test_run_pipeline_unknown_skip_raises_structural_error(
        self, tmp_path: Path, afm_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An unknown --skip name surfaces as a compile_flow StructuralError (AC3).

        :func:`apply_skip_stages` performs no name validation (deferred to
        ``compile_flow`` 4pre); ``skip=["ghost"]`` therefore merges a ``ghost``
        skip entry whose name matches no pipeline stage, and the real
        ``compile_flow`` 4pre strict validation raises before ``run_flow`` runs.
        """
        monkeypatch.chdir(tmp_path)
        afm_dir.mkdir(parents=True)
        project_dir = tmp_path / "pipelines"
        self._write_stages_pipeline(
            project_dir,
            "build:\n  title: Build\n\ntest:\n  title: Test\n  depends_on:\n    - build\n",
        )

        with (
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0) as mock_run_flow,
            pytest.raises(StructuralError, match=r"unknown stage name in workflow\.stages: ghost"),
        ):
            run_pipeline("deploy", project_dir, tmp_path / "user", 50321, skip=["ghost"])

        mock_run_flow.assert_not_called()

    def test_run_pipeline_all_stages_skipped_empty_body(
        self, tmp_path: Path, afm_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Skipping the only stage trips the compile_flow empty-body guard (edge).

        A single-stage pipeline (``build``) with ``skip=["build"]`` removes
        every step; the real ``compile_flow`` post-4skip empty-body guard raises
        ``StructuralError("empty body")``.
        """
        monkeypatch.chdir(tmp_path)
        afm_dir.mkdir(parents=True)
        project_dir = tmp_path / "pipelines"
        self._write_stages_pipeline(
            project_dir,
            "build:\n  title: Build\n",
        )

        with (
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0),
            pytest.raises(StructuralError, match="empty body"),
        ):
            run_pipeline("deploy", project_dir, tmp_path / "user", 50321, skip=["build"])


class TestRunPipelineMaterialization:
    """Step 6.5 — materialize the four agent prompt files into <AFM_DIR>/prompts/.

    Each test mocks ``compile_flow`` to return a documents tuple (per the
    unpack contract) and patches ``_resolve_defaults_dir`` at a tmp directory so
    the default-prompt source is deterministic. ``_isolate_home`` (autouse) is
    left intact per the plan's debugging notes.
    """

    def test_run_pipeline_materializes_four_default_prompts_without_agents(
        self, tmp_path: Path, afm_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """No ``agents`` block → all four files copied from package defaults."""
        defaults_dir = tmp_path / "defaults"
        write_defaults(defaults_dir)
        patch_defaults(monkeypatch, defaults_dir)

        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents()),
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0),
        ):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user", 50321)

        assert exit_code == 0
        prompts_dir = afm_dir / "prompts"
        assert prompts_dir.exists()
        files = sorted(p.name for p in prompts_dir.iterdir())
        assert files == ["implementation.md", "planning.md", "review.md", "summary.md"]
        for stem in PROMPT_STEMS:
            assert (prompts_dir / f"{stem}.md").read_text() == f"default {stem}\n"

    def test_run_pipeline_applies_partial_override(
        self, tmp_path: Path, afm_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An inline override on one role replaces only its file; others use defaults."""
        defaults_dir = tmp_path / "defaults"
        write_defaults(defaults_dir)
        patch_defaults(monkeypatch, defaults_dir)

        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)
        roles = PipelineRoles(planner="OVERRIDE\n")

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents(roles)),
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0),
        ):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user", 50321)

        assert exit_code == 0
        prompts_dir = afm_dir / "prompts"
        assert (prompts_dir / "planning.md").read_text() == "OVERRIDE\n"
        for stem in ("implementation", "review", "summary"):
            assert (prompts_dir / f"{stem}.md").read_text() == f"default {stem}\n"

    def test_run_pipeline_writes_prompts_idempotently_on_repeat(
        self, tmp_path: Path, afm_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Wipe+rmtree before write guarantees idempotency regardless of prior state."""
        defaults_dir = tmp_path / "defaults"
        write_defaults(defaults_dir)
        patch_defaults(monkeypatch, defaults_dir)

        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)
        prompts_dir = afm_dir / "prompts"

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents()),
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0),
        ):
            run_pipeline("deploy", project_dir, tmp_path / "user", 50321)
            # Inject a leftover file from a hypothetical prior state.
            (prompts_dir / "leftover.md").write_text("leftover\n")
            run_pipeline("deploy", project_dir, tmp_path / "user", 50321)

        files = sorted(p.name for p in prompts_dir.iterdir())
        assert files == ["implementation.md", "planning.md", "review.md", "summary.md"]
        assert not (prompts_dir / "leftover.md").exists()

    def test_run_pipeline_raises_when_default_missing_and_no_override(
        self, tmp_path: Path, afm_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Missing default + no override raises before wipe (validate-first atomicity)."""
        defaults_dir = tmp_path / "defaults"
        write_defaults(defaults_dir, stems=("planning", "review", "summary"))  # no implementation
        patch_defaults(monkeypatch, defaults_dir)

        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        # Atomicity sentinel: pre-existing prompts dir from a past run. The
        # validate-first algorithm must leave it untouched when it raises.
        prompts_dir = afm_dir / "prompts"
        prompts_dir.mkdir(parents=True, exist_ok=True)
        (prompts_dir / "sentinel.md").write_text("PRE-EXISTING\n")
        (prompts_dir / "planning.md").write_text("STALE\n")

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents()),
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0) as mock_run_flow,
            pytest.raises(RuntimeError, match="implementation: default prompt missing"),
        ):
            run_pipeline("deploy", project_dir, tmp_path / "user", 50321)

        mock_run_flow.assert_not_called()
        # Wipe never ran: sentinel and stale file survive.
        assert (prompts_dir / "sentinel.md").read_text() == "PRE-EXISTING\n"
        assert (prompts_dir / "planning.md").read_text() == "STALE\n"
        # No fresh default file was written before the raise.
        assert not (prompts_dir / "implementation.md").exists()
        assert not (prompts_dir / "review.md").exists()
        assert not (prompts_dir / "summary.md").exists()

    def test_run_pipeline_succeeds_when_default_missing_but_override_supplied(
        self, tmp_path: Path, afm_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A missing default is fine when an inline override supplies that role."""
        defaults_dir = tmp_path / "defaults"
        write_defaults(defaults_dir, stems=("planning", "review", "summary"))  # no implementation
        patch_defaults(monkeypatch, defaults_dir)

        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)
        roles = PipelineRoles(executor="OVERRIDE\n")

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents(roles)),
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0),
        ):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user", 50321)

        assert exit_code == 0
        prompts_dir = afm_dir / "prompts"
        assert (prompts_dir / "implementation.md").read_text() == "OVERRIDE\n"
        for stem in ("planning", "review", "summary"):
            assert (prompts_dir / f"{stem}.md").read_text() == f"default {stem}\n"

    def test_run_pipeline_full_role_override_plus_summary_default(
        self, tmp_path: Path, afm_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """All three role overrides → their stems carry overrides; summary is always default.

        The three overridable roles (planner/executor/reviewer) each supply an
        override, so their stems (planning/implementation/review) carry the
        override text. ``summary`` has NO override channel — it always comes from
        the package default, even when every role is overridden. The defaults dir
        must still hold ``summary.md`` (the always-default channel); the role
        defaults are unused.
        """
        defaults_dir = tmp_path / "defaults"
        write_defaults(defaults_dir, stems=("summary",))  # only the always-default channel
        patch_defaults(monkeypatch, defaults_dir)

        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)
        roles = PipelineRoles(planner="P\n", executor="I\n", reviewer="R\n")

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents(roles)),
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0),
        ):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user", 50321)

        assert exit_code == 0
        prompts_dir = afm_dir / "prompts"
        assert (prompts_dir / "planning.md").read_text() == "P\n"
        assert (prompts_dir / "implementation.md").read_text() == "I\n"
        assert (prompts_dir / "review.md").read_text() == "R\n"
        # summary is always-default — never overridden, copied from the package default.
        assert (prompts_dir / "summary.md").read_text() == "default summary\n"

    def test_run_pipeline_materializes_overrides_and_summary_default(
        self, tmp_path: Path, afm_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A role override materializes at its stem; summary is always the package default.

        Header ``roles.executor`` carries an inline override, which lands at
        ``implementation.md`` (the executor role's afm stem via ``translate_role``).
        The two unspecified roles fall back to their package defaults, and
        ``summary`` is always-default — never overridden — so it carries the
        package default text byte-for-byte. Exactly four prompt files materialize.
        """
        defaults_dir = tmp_path / "defaults"
        write_defaults(defaults_dir)
        patch_defaults(monkeypatch, defaults_dir)

        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)
        roles = PipelineRoles(executor="exec override")

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents(roles)),
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0),
        ):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user", 50321)

        assert exit_code == 0
        prompts_dir = afm_dir / "prompts"
        # executor override → implementation.md (its translate_role stem).
        assert (prompts_dir / "implementation.md").read_text() == "exec override"
        # Unspecified roles fall back to their package defaults.
        assert (prompts_dir / "planning.md").read_text() == "default planning\n"
        assert (prompts_dir / "review.md").read_text() == "default review\n"
        # summary is always-default — never overridden.
        assert (prompts_dir / "summary.md").read_text() == "default summary\n"
        assert sorted(p.name for p in prompts_dir.iterdir()) == [
            "implementation.md",
            "planning.md",
            "review.md",
            "summary.md",
        ]

    def test_run_pipeline_raises_when_role_default_missing_without_override(
        self, tmp_path: Path, afm_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A missing role default with no override raises before the prompts dir exists.

        The patched defaults dir lacks ``planning.md`` (the planner role's stem).
        With ``roles=None`` there is no override, so step 8b must raise
        ``RuntimeError("planning: default prompt missing ...")`` during
        validate-before-wipe — BEFORE the prompts directory is created (atomicity:
        no partial state on disk when the run aborts).
        """
        defaults_dir = tmp_path / "defaults"
        # planning.md absent — the planner role's default is missing.
        write_defaults(defaults_dir, stems=("implementation", "review", "summary"))
        patch_defaults(monkeypatch, defaults_dir)

        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents()),
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0) as mock_run_flow,
            pytest.raises(RuntimeError, match="planning: default prompt missing"),
        ):
            run_pipeline("deploy", project_dir, tmp_path / "user", 50321)

        mock_run_flow.assert_not_called()
        # Validate-before-wipe: the prompts dir was never created.
        assert not (afm_dir / "prompts").exists()

    def test_run_pipeline_raises_when_summary_default_missing(
        self, tmp_path: Path, afm_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A missing summary default raises before the prompts dir exists.

        ``summary`` has no override channel — it is always materialized from the
        package default. Step 8b checks the summary default explicitly (after the
        role loop) and raises ``RuntimeError("summary: default prompt missing
        from package")`` BEFORE the prompts directory is created (atomicity: no
        partial state on disk when the run aborts). Without this check a missing
        ``summary.md`` would instead surface as a ``FileNotFoundError`` at the
        post-wipe ``shutil.copy``, leaving a half-populated prompts dir behind.
        """
        defaults_dir = tmp_path / "defaults"
        # All three role defaults present; only summary.md (always-default channel) absent.
        write_defaults(defaults_dir, stems=("planning", "implementation", "review"))
        patch_defaults(monkeypatch, defaults_dir)

        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents()),
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0) as mock_run_flow,
            pytest.raises(RuntimeError, match="summary: default prompt missing from package"),
        ):
            run_pipeline("deploy", project_dir, tmp_path / "user", 50321)

        mock_run_flow.assert_not_called()
        # Validate-before-wipe: the prompts dir was never created.
        assert not (afm_dir / "prompts").exists()

    def test_run_pipeline_writes_prompts_before_run_flow(
        self, tmp_path: Path, afm_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """All four prompt files exist BEFORE run_flow is invoked.

        afm needs the prompt files present at startup, so materialization
        (step 6.5) must complete before run_flow (step 7). ``run_flow`` is given a
        ``side_effect`` that inspects the prompts dir at the moment afm would be
        starting — if materialization were reordered to after ``run_flow``, the
        assertions inside the side_effect would fail. The mocked ``compile_flow``
        carries a partial override so both write paths (override + default copy)
        are exercised on the in-order check.
        """
        defaults_dir = tmp_path / "defaults"
        write_defaults(defaults_dir)
        patch_defaults(monkeypatch, defaults_dir)

        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)
        roles = PipelineRoles(planner="OVERRIDE\n")

        prompts_seen: dict[str, object] = {}

        def _run_flow_expects_prompts(_flow_path: object, _port: object, **_kwargs: object) -> int:
            prompts_dir = afm_dir / "prompts"
            prompts_seen["files"] = sorted(p.name for p in prompts_dir.iterdir())
            prompts_seen["planning"] = (prompts_dir / "planning.md").read_text()
            return 0

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents(roles)),
            mock.patch.object(_run_pipeline_module, "run_flow", side_effect=_run_flow_expects_prompts),
        ):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user", 50321)

        assert exit_code == 0
        # Captured from inside run_flow — proves the four files predate it.
        assert prompts_seen["files"] == [
            "implementation.md",
            "planning.md",
            "review.md",
            "summary.md",
        ]
        assert prompts_seen["planning"] == "OVERRIDE\n"

    def test_resolve_defaults_dir_points_at_real_package_prompts(self) -> None:
        """The real ``_resolve_defaults_dir()`` resolves to a dir holding the four shipped prompts.

        Every other materialization test monkeypatches the resolver to a tmp dir,
        so a packaging regression (assets moved, renamed, or excluded from the
        wheel) would leave the suite green while production hits
        ``RuntimeError("... default prompt missing ...")`` at first run. This pins
        the real resolver against the four shipped ``goga/assets/afm/prompts``
        files so a packaging drift is caught here, not in production.
        """
        defaults_dir = _run_pipeline_module._resolve_defaults_dir()

        assert defaults_dir.is_dir()
        for stem in PROMPT_STEMS:
            assert (defaults_dir / f"{stem}.md").is_file()
            assert (defaults_dir / f"{stem}.md").read_text() != ""


class _RecordingPipelineHooks:
    """Recording stand-in for the pipeline hooks zone of the run scenarios.

    ``amend_workflow`` returns the passthrough overlay of the authored
    workflow (the no-tool-packages shape — the same result the real zone
    produces over an empty registry); the two emissions record their kwargs
    and an event order so scenarios assert counts and ordering without the
    platform machinery.
    """

    def __init__(self, order: list[str] | None = None) -> None:
        self.order: list[str] = [] if order is None else order
        self.created: list[dict[str, object]] = []
        self.completed: list[dict[str, object]] = []

    def amend_workflow(self, **kwargs: object) -> WorkflowOverlay:
        self.order.append("amend_workflow")
        return WorkflowOverlay(workflow=kwargs["workflow"], provenance=[])

    def emit_run_created(self, **kwargs: object) -> None:
        self.order.append("emit_run_created")
        self.created.append(dict(kwargs))

    def emit_run_completed(self, **kwargs: object) -> None:
        self.order.append("emit_run_completed")
        self.completed.append(dict(kwargs))


class _MergingPipelineHooks(_RecordingPipelineHooks):
    """Amendment stand-in returning a MERGED overlay — the tool-contribution shape.

    The base recording stand-in returns the passthrough of the authored
    workflow (the no-tool-packages shape); this variant returns a distinct
    merged document, so a threading assertion can prove the step-17 config
    write receives the OVERLAY's workflow — never the pre-merge resolution.
    """

    def __init__(self, merged: WorkflowDocument, order: list[str] | None = None) -> None:
        super().__init__(order)
        self.merged = merged

    def amend_workflow(self, **kwargs: object) -> WorkflowOverlay:
        self.order.append("amend_workflow")
        return WorkflowOverlay(workflow=self.merged, provenance=[])


class _OverlayingPipelineHooks(_RecordingPipelineHooks):
    """Amendment stand-in running the REAL overlay merge — the tool shape.

    The merge folds one committed contribution (carrying CLASHING globals and
    a fresh stage) onto the received base with :func:`merge_workflow_overlay`,
    so a composed scenario proves the authored globals survive the real
    overlay merge while a tool-supplied global never reaches the effective
    workflow. The skip-rebuilt base is recorded for the pre-merge assertions.
    """

    def __init__(self, order: list[str] | None = None) -> None:
        super().__init__(order)
        self.received: WorkflowDocument | None = None

    def amend_workflow(self, **kwargs: object) -> WorkflowOverlay:
        self.order.append("amend_workflow")
        self.received = kwargs["workflow"]
        contribution = ToolContribution(
            tool="t1",
            document=WorkflowDocument(
                agent="tool-agent",
                env={"B": "tool"},
                stages={"smoke": WorkflowStage(prompt="Smoke-check the release.")},
            ),
        )

        return merge_workflow_overlay(self.received, [contribution])


class _WriteAfmConfigSpy:
    """Recording stand-in for the step-17 afm configuration write seam.

    Wrapped into the module seam's ``MagicMock`` so the clean-error scenarios
    keep their mock assertions (``call_count``, ``assert_not_called``, a
    replaced ``side_effect``); records the threaded
    ``(agent, flow, workflow, pipeline)`` quadruplet of every call for the
    threading assertions.
    """

    def __init__(self, order: list[str]) -> None:
        self.order = order
        self.calls: list[tuple[str | None, object, object, object]] = []

    def __call__(
        self, agent: str | None, flow: object = None, workflow: object = None, pipeline: object = None
    ) -> Path:
        self.order.append("write_afm_config")
        self.calls.append((agent, flow, workflow, pipeline))
        return Path("/home/goga/.afm/config.yaml")


class TestRunPipelineConfigAndLaunchLayer:
    """Steps 1-2, 14/17/20 — the load-and-amend opening, the effective global
    agent resolution, the afm configuration write, the launch layer
    composition, and their clean-error boundaries.

    Every scenario patches the four seams the design names —
    ``load_project_config``, ``ConfigHooks.amend_config``, ``write_afm_config``,
    and ``run_flow`` on the run module — plus a recording pipeline hooks zone;
    ``compile_flow`` is mocked to the canned documents tuple and ``GOGA_EXTRA_ENV``
    is driven only through ``monkeypatch.setenv``/``delenv``.
    """

    def _patch_seams(
        self,
        monkeypatch: pytest.MonkeyPatch,
        order: list[str],
        effective: ProjectConfig,
        overlay: ConfigOverlay | None = None,
    ) -> _RecordingPipelineHooks:
        """Patch the run seams over one effective configuration.

        ``load_project_config`` records and returns the effective
        configuration as the authored one; ``amend_config`` records and
        returns the given overlay (the passthrough of its input when
        omitted); ``write_afm_config`` (the recording spy, wrapped in the
        module seam's mock) and the pipeline hooks zone record into the
        shared ``order`` list.
        """

        def _load() -> ProjectConfig:
            order.append("load")
            return effective

        def _amend(self: ConfigHooks, config: ProjectConfig) -> ConfigOverlay:
            order.append("amend")
            return overlay if overlay is not None else ConfigOverlay(config=config, applied=[])

        write_spy = _WriteAfmConfigSpy(order)
        monkeypatch.setattr(_run_pipeline_module, "load_project_config", _load)
        monkeypatch.setattr(ConfigHooks, "amend_config", _amend)
        monkeypatch.setattr(_run_pipeline_module, "write_afm_config", mock.MagicMock(side_effect=write_spy))

        hooks = _RecordingPipelineHooks(order)
        monkeypatch.setattr(_run_pipeline_module, "PipelineHooks", lambda: hooks)
        return hooks

    @staticmethod
    def _config(pipeline: PipelineConfig) -> ProjectConfig:
        """Build a minimal project configuration around one pipeline section."""
        return ProjectConfig(language="python", image=None, dockerfile=None, build=None, pipeline=pipeline)

    def test_run_pipeline_loads_and_amends_before_any_work(
        self, tmp_path: Path, afm_dir: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Load → amend → write_afm_config → emit_run_created → run_flow, on the EFFECTIVE config.

        The amendment sets ``pipeline.agent`` from "codex" to "opencode"; the
        afm configuration write must receive "opencode" (the effective agent,
        never the authored one), the summary lines print to stderr, and the
        launch layer is the effective task env alone (no CLI payload).
        """
        order: list[str] = []
        authored = self._config(PipelineConfig(agent="codex", env={"T": "1"}))
        effective = self._config(PipelineConfig(agent="opencode", env={"T": "1"}))
        overlay = ConfigOverlay(
            config=effective,
            applied=[AppliedAmendment(tool="tool", path="pipeline.agent", intent="set")],
        )
        self._patch_seams(monkeypatch, order, authored, overlay)

        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)
        documents = fake_documents()

        def _run_flow(*args: object, **kwargs: object) -> int:
            order.append("run_flow")
            return 0

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=documents),
            mock.patch.object(_run_pipeline_module, "run_flow", side_effect=_run_flow) as mock_run_flow,
        ):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user", 9000)

        assert exit_code == 0
        # The relative order of the five contract-named calls (the workflow
        # amendment delivery and the completion emission sit between them).
        tracked_names = ("load", "amend", "write_afm_config", "emit_run_created", "run_flow")
        tracked = [name for name in order if name in tracked_names]
        assert tracked == ["load", "amend", "write_afm_config", "emit_run_created", "run_flow"]

        # The afm configuration write receives the EFFECTIVE agent — the
        # amendment's "opencode", never the authored "codex" — with the
        # compiled flow document and the overlay workflow threaded after it
        # (no workflow resolved here, so the overlay workflow is None).
        mock_write_afm = _run_pipeline_module.write_afm_config
        assert mock_write_afm.call_count == 1
        assert mock_write_afm.call_args == call("opencode", documents[1], None, documents[0])

        captured = capsys.readouterr()
        assert "config amendments: 1 applied" in captured.err
        assert "- tool set pipeline.agent" in captured.err

        assert mock_run_flow.call_args.kwargs["env"] == {"T": "1"}
        assert mock_run_flow.call_args.kwargs["max_parallel"] is None

    def test_run_pipeline_threads_flow_and_workflow_to_config_write(
        self, tmp_path: Path, afm_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Step 16 threads the compiled flow document and the overlay workflow.

        The config write receives the very object ``compile_flow`` returned
        (the document the flow-file was serialized from) and the very
        document of the overlay (the MERGED workflow when a tool contributed
        — never the pre-merge resolution), so the generated collaboration
        profiles can never diverge from the compiled flow-file.
        """
        order: list[str] = []
        self._patch_seams(monkeypatch, order, self._config(PipelineConfig(agent="codex")))

        merged = WorkflowDocument(
            assistants={"reviewer": WorkflowAssistant(name="reviewer", prompt="Review.")},
            delegation=WorkflowDelegation(depth=2),
        )
        monkeypatch.setattr(_run_pipeline_module, "PipelineHooks", lambda: _MergingPipelineHooks(merged, order))

        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)
        documents = fake_documents()

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=documents),
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0) as mock_run_flow,
        ):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user", 50321)

        assert exit_code == 0
        write_spy = _run_pipeline_module.write_afm_config.side_effect
        assert isinstance(write_spy, _WriteAfmConfigSpy)

        # The threaded objects are the compile output and the overlay
        # workflow themselves — the same instances, no copies — with the
        # parsed pipeline document (the other compile return) threaded last.
        assert write_spy.calls == [("codex", documents[1], merged, documents[0])]
        assert write_spy.calls[0][1] is documents[1]
        assert write_spy.calls[0][2] is merged
        assert write_spy.calls[0][3] is documents[0]
        mock_run_flow.assert_called_once()

    def test_run_pipeline_collaboration_error_fires_no_events(
        self, tmp_path: Path, afm_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A collaboration ValueError from the config write propagates — no events, no launch.

        The workflow's assistant resolves no agent (no own agent, no global
        agent) and the compiled flow references it, so the REAL config write
        raises its pre-run error before any file is written — step 17
        precedes the run-creation facts, so no events fire and afm never
        launches.
        """
        order: list[str] = []
        self._patch_seams(monkeypatch, order, self._config(PipelineConfig()))
        monkeypatch.setattr(_run_pipeline_module, "write_afm_config", write_afm_config)

        merged = WorkflowDocument(assistants={"reviewer": WorkflowAssistant(name="reviewer", prompt="Review.")})
        merging_hooks = _MergingPipelineHooks(merged, order)
        monkeypatch.setattr(_run_pipeline_module, "PipelineHooks", lambda: merging_hooks)

        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)
        pipeline_doc, _ = fake_documents()
        flow_doc = FlowDocument(
            name="deploy",
            description="d",
            team=[FlowTeamMember(id="reviewer", title="reviewer", profile="goga-reviewer", instruction="", skills=[])],
            stages=[],
        )

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=(pipeline_doc, flow_doc)),
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0) as mock_run_flow,
            pytest.raises(ValueError, match=r"assistant reviewer at workflow\.assistants resolved no agent"),
        ):
            run_pipeline("deploy", project_dir, tmp_path / "user", 50321)

        # The pre-run error precedes the run-creation facts and the launch —
        # the declared error semantics of step 17.
        assert "emit_run_created" not in order
        assert "run_flow" not in order
        assert merging_hooks.created == []
        assert merging_hooks.completed == []
        mock_run_flow.assert_not_called()

    def test_run_pipeline_launch_layer_cli_entries_above_task_env_engine_keys_dropped(
        self, tmp_path: Path, afm_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The CLI payload wins over the task env; engine keys never enter the layer."""
        order: list[str] = []
        effective = self._config(PipelineConfig(env={"T": "cfg", "HTTP_PROXY": "cfg-proxy"}))
        self._patch_seams(monkeypatch, order, effective)
        monkeypatch.setenv("GOGA_EXTRA_ENV", encode_extra_env(["T=cli", "AFM_DIR=x"]))

        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents()),
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0) as mock_run_flow,
        ):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user", 50321)

        assert exit_code == 0
        # CLI "T=cli" wins over the config's "T=cfg"; HTTP_PROXY (engine key
        # from the task env) and AFM_DIR (engine key from the payload) are
        # both absent — launch mechanics are never overridden.
        assert mock_run_flow.call_args.kwargs["env"] == {"T": "cli"}
        # The composition never mutates the process environment.
        assert os.environ["AFM_DIR"] == str(afm_dir)

    def _write_global_workflow(self, tmp_path: Path, text: str) -> None:
        """Write the basename-auto-match workflow file under the isolated CWD."""
        workflows_dir = tmp_path / ".goga" / "workflows"
        workflows_dir.mkdir(parents=True, exist_ok=True)
        (workflows_dir / "deploy.yml").write_text(text)

    def test_run_pipeline_without_pipeline_section_runs_on_workflow_globals(
        self, tmp_path: Path, afm_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A configuration without a pipeline section runs on the workflow globals.

        The pipeline section is optional — the workflow-global agent/env are
        the global run settings: the absent section resolves to the empty
        default (never an AttributeError), the afm configuration write
        receives the workflow agent, and the launch layer is the workflow
        global env alone (the empty configuration base contributes nothing).
        """
        order: list[str] = []
        self._patch_seams(
            monkeypatch,
            order,
            ProjectConfig(language="python", image=None, dockerfile=None, build=None, pipeline=None),
        )
        monkeypatch.delenv("GOGA_EXTRA_ENV", raising=False)
        monkeypatch.chdir(tmp_path)
        self._write_global_workflow(tmp_path, "prompt: hi\nagent: claude\nenv:\n  B: '2'\n")

        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents()),
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0) as mock_run_flow,
        ):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user", 50321)

        assert exit_code == 0
        write_spy = _run_pipeline_module.write_afm_config.side_effect
        assert isinstance(write_spy, _WriteAfmConfigSpy)
        assert [recorded_agent for recorded_agent, _, _, _ in write_spy.calls] == ["claude"]
        assert mock_run_flow.call_args.kwargs["env"] == {"B": "2"}

    def test_run_pipeline_workflow_global_agent_feeds_all_three_consumers(
        self, tmp_path: Path, afm_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A workflow-global agent overrides pipeline.agent at every consumer seam.

        The workflow file carries ``agent: claude`` while the effective
        configuration's ``pipeline.agent`` is "codex": the afm configuration
        write receives "claude" (the client command and the assistant
        fallback source) and the per-stage wrapper generation receives the
        same value as its global fallback tier — "codex" reaches neither
        seam. The resolution happens once, at step 14, from the OVERLAY
        workflow (the very document threaded to the config write).
        """
        order: list[str] = []
        self._patch_seams(monkeypatch, order, self._config(PipelineConfig(agent="codex", env={})))
        monkeypatch.chdir(tmp_path)
        self._write_global_workflow(tmp_path, "prompt: hi\nagent: claude\nstages:\n  build:\n    skip: true\n")

        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)
        documents = fake_documents()

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=documents),
            mock.patch.object(_run_pipeline_module, "apply_stage_env_wrappers") as mock_wrappers,
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0),
        ):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user", 50321)

        assert exit_code == 0
        write_spy = _run_pipeline_module.write_afm_config.side_effect
        assert isinstance(write_spy, _WriteAfmConfigSpy)

        # The config write receives the WORKFLOW global agent, never the
        # configuration's "codex", with the same overlay workflow object.
        assert [recorded_agent for recorded_agent, _, _, _ in write_spy.calls] == ["claude"]

        workflow_doc = write_spy.calls[0][2]
        assert workflow_doc.agent == "claude"

        # The wrapper generation receives the same effective value as its
        # global fallback tier, with the same compiled stages and workflow.
        mock_wrappers.assert_called_once()
        assert mock_wrappers.call_args.args[0] is documents[1].stages
        assert mock_wrappers.call_args.args[1] is workflow_doc
        assert mock_wrappers.call_args.args[2] == "claude"

    def test_run_pipeline_launch_env_base_merges_workflow_env_keywise(
        self, tmp_path: Path, afm_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The launch env base composes pipeline.env with the workflow global env.

        ``pipeline.env`` carries A=1, B=1; the workflow global env carries
        B=2, C=3; no CLI payload rides above. The ``run_flow`` layer is the
        key-wise merge: the workflow value wins per key (B=2), untouched
        configuration keys survive (A=1), workflow-only keys join (C=3).
        """
        order: list[str] = []
        self._patch_seams(monkeypatch, order, self._config(PipelineConfig(env={"A": "1", "B": "1"})))
        monkeypatch.delenv("GOGA_EXTRA_ENV", raising=False)
        monkeypatch.chdir(tmp_path)
        self._write_global_workflow(tmp_path, "prompt: hi\nenv:\n  B: '2'\n  C: '3'\n")

        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents()),
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0) as mock_run_flow,
        ):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user", 50321)

        assert exit_code == 0
        assert mock_run_flow.call_args.kwargs["env"] == {"A": "1", "B": "2", "C": "3"}

    def test_run_pipeline_cli_entries_stay_above_and_engine_keys_drop(
        self, tmp_path: Path, afm_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """CLI entries stay above the workflow global env; engine keys drop silently.

        The workflow global env carries B=w and GOGA_WORKFLOW=evil; the CLI
        payload carries B=cli. The launch layer keeps B=cli (the CLI entry
        beats both global layers on key conflict) and carries no
        GOGA_WORKFLOW at all — a workflow cannot escalate into the engine
        carriage variables; the inherited launch value stands.
        """
        order: list[str] = []
        self._patch_seams(monkeypatch, order, self._config(PipelineConfig(env={})))
        monkeypatch.setenv("GOGA_EXTRA_ENV", encode_extra_env(["B=cli"]))
        monkeypatch.chdir(tmp_path)
        self._write_global_workflow(tmp_path, "prompt: hi\nenv:\n  B: w\n  GOGA_WORKFLOW: evil\n")

        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents()),
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0) as mock_run_flow,
        ):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user", 50321)

        assert exit_code == 0
        assert mock_run_flow.call_args.kwargs["env"] == {"B": "cli"}

    def test_run_pipeline_without_workflow_global_falls_back_to_pipeline_agent(
        self, tmp_path: Path, afm_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A workflow without ``agent:`` leaves the effective pipeline.agent feeding the seams.

        The workflow resolves (prompt-only) but carries no global agent, so
        the step-14 resolution falls back to the effective ``pipeline.agent``
        — "codex" reaches both consumer seams, behavior identical to the
        pre-workflow-global law.
        """
        order: list[str] = []
        self._patch_seams(monkeypatch, order, self._config(PipelineConfig(agent="codex")))
        monkeypatch.chdir(tmp_path)
        self._write_global_workflow(tmp_path, "prompt: hi\n")

        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents()),
            mock.patch.object(_run_pipeline_module, "apply_stage_env_wrappers") as mock_wrappers,
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0),
        ):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user", 50321)

        assert exit_code == 0
        write_spy = _run_pipeline_module.write_afm_config.side_effect
        assert isinstance(write_spy, _WriteAfmConfigSpy)

        assert [recorded_agent for recorded_agent, _, _, _ in write_spy.calls] == ["codex"]
        mock_wrappers.assert_called_once()
        assert mock_wrappers.call_args.args[2] == "codex"

    def test_run_pipeline_composed_run_globals_survive_skip_and_overlay(
        self, tmp_path: Path, afm_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """One composed run — the globals survive skip AND the overlay, then resolve.

        The workflow file carries BOTH globals (``agent: claude``,
        ``env: {B: "2"}``) and one stage the run skips; the amendment folds a
        contribution whose own globals CLASH. The skip rebuild and the real
        overlay merge both preserve the authored globals verbatim (the
        contribution's globals never arrive, its stage does), the compiled
        workflow carries them, both consumer seams receive the workflow agent
        "claude" — never the configuration's "codex" nor the tool's
        "tool-agent" — and the launch env base merges the workflow env
        key-wise over the pipeline env (the full parse → skip → overlay →
        resolve chain).
        """
        order: list[str] = []
        self._patch_seams(monkeypatch, order, self._config(PipelineConfig(agent="codex", env={"A": "1", "B": "1"})))
        overlaying_hooks = _OverlayingPipelineHooks(order)
        monkeypatch.setattr(_run_pipeline_module, "PipelineHooks", lambda: overlaying_hooks)
        monkeypatch.delenv("GOGA_EXTRA_ENV", raising=False)
        monkeypatch.chdir(tmp_path)
        self._write_global_workflow(
            tmp_path, "prompt: hi\nagent: claude\nenv:\n  B: '2'\nstages:\n  build:\n    agent: codex\n"
        )

        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)
        documents = fake_documents()

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=documents) as mock_compile,
            mock.patch.object(_run_pipeline_module, "apply_stage_env_wrappers") as mock_wrappers,
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0) as mock_run_flow,
        ):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user", 50321, skip=["build"])

        assert exit_code == 0

        # The skip rebuild preserved the globals verbatim and applied the
        # skip directive (the base the amendment received).
        assert overlaying_hooks.received is not None
        assert overlaying_hooks.received.agent == "claude"
        assert overlaying_hooks.received.env == {"B": "2"}
        assert overlaying_hooks.received.stages["build"].skip is True

        # The overlay merged the clashing contribution: the compiled workflow
        # (the post-merge document) still carries the authored globals, the
        # contribution's globals never arrived, and its stage DID merge.
        compiled = mock_compile.call_args.kwargs["workflow"]
        assert compiled is not overlaying_hooks.received
        assert compiled.agent == "claude"
        assert compiled.env == {"B": "2"}
        assert compiled.stages["build"].skip is True
        assert compiled.stages["smoke"].prompt == "Smoke-check the release."

        # Both consumer seams receive the workflow global agent — never the
        # configuration's "codex" nor the tool's "tool-agent".
        write_spy = _run_pipeline_module.write_afm_config.side_effect
        assert isinstance(write_spy, _WriteAfmConfigSpy)
        assert [recorded_agent for recorded_agent, _, _, _ in write_spy.calls] == ["claude"]
        assert write_spy.calls[0][2] is compiled
        mock_wrappers.assert_called_once()
        assert mock_wrappers.call_args.args[2] == "claude"

        # The launch env base merges the workflow global env key-wise over
        # the pipeline env: the workflow value wins per key, the untouched
        # configuration key survives.
        assert mock_run_flow.call_args.kwargs["env"] == {"A": "1", "B": "2"}

    def test_run_pipeline_afm_config_write_oserror_propagates_before_events(
        self, tmp_path: Path, afm_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An OSError from write_afm_config propagates unchanged — no events have
        fired, afm never launches (step 17 precedes the run-creation facts)."""
        order: list[str] = []
        self._patch_seams(monkeypatch, order, self._config(PipelineConfig()))
        _run_pipeline_module.write_afm_config.side_effect = PermissionError("home is unwritable")

        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents()),
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0) as mock_run_flow,
            pytest.raises(OSError, match="home is unwritable"),
        ):
            run_pipeline("deploy", project_dir, tmp_path / "user", 50321)

        # The write failure precedes the run-creation facts and the launch —
        # the declared error semantics of step 17.
        assert "emit_run_created" not in order
        assert "emit_run_completed" not in order
        mock_run_flow.assert_not_called()

    def test_run_pipeline_config_load_failure_clean_error_no_events(
        self, tmp_path: Path, afm_dir: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A failed authored load returns 1 before any work — no events, no writes, no launch."""
        order: list[str] = []
        hooks = self._patch_seams(monkeypatch, order, self._config(PipelineConfig()))
        monkeypatch.setattr(
            _run_pipeline_module,
            "load_project_config",
            mock.MagicMock(side_effect=FileNotFoundError(".goga/config.yml not found in project root")),
        )

        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow") as mock_compile,
            mock.patch.object(_run_pipeline_module, "run_flow") as mock_run_flow,
        ):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user", 50321)

        assert exit_code == 1
        captured = capsys.readouterr()
        assert ".goga/config.yml not found" in captured.err
        assert "Traceback" not in captured.err + captured.out
        assert hooks.created == []
        assert hooks.completed == []
        mock_run_flow.assert_not_called()
        mock_compile.assert_not_called()
        _run_pipeline_module.write_afm_config.assert_not_called()

    def test_run_pipeline_config_delivery_failure_clean_error_no_events(
        self, tmp_path: Path, afm_dir: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A hard config-amendment failure returns 1 naming the tool and the action."""
        order: list[str] = []
        hooks = self._patch_seams(monkeypatch, order, self._config(PipelineConfig()))
        monkeypatch.setattr(
            ConfigHooks,
            "amend_config",
            mock.MagicMock(side_effect=ValueError("toolA/hookX: amend_config failed")),
        )

        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow") as mock_compile,
            mock.patch.object(_run_pipeline_module, "run_flow") as mock_run_flow,
        ):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user", 50321)

        assert exit_code == 1
        captured = capsys.readouterr()
        assert "toolA" in captured.err
        assert "amend_config" in captured.err
        assert "Traceback" not in captured.err + captured.out
        assert hooks.created == []
        assert hooks.completed == []
        mock_run_flow.assert_not_called()
        mock_compile.assert_not_called()
        _run_pipeline_module.write_afm_config.assert_not_called()

    def test_run_pipeline_damaged_payload_clean_error_before_run_created(
        self, tmp_path: Path, afm_dir: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A damaged GOGA_EXTRA_ENV returns 1 after the prompts, before run_created."""
        order: list[str] = []
        hooks = self._patch_seams(monkeypatch, order, self._config(PipelineConfig()))
        monkeypatch.setenv("GOGA_EXTRA_ENV", "###garbage###")

        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents()),
            mock.patch.object(_run_pipeline_module, "run_flow") as mock_run_flow,
        ):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user", 50321)

        assert exit_code == 1
        captured = capsys.readouterr()
        assert "GOGA_EXTRA_ENV" in captured.err
        assert "Traceback" not in captured.err + captured.out
        # Steps 3-16 ran: the four prompts are materialized and the afm
        # configuration was written (step 17) — but the return precedes the
        # run-creation facts (step 21), so no events fire and afm never launches.
        assert (afm_dir / "prompts" / "planning.md").is_file()
        assert _run_pipeline_module.write_afm_config.call_count == 1
        assert hooks.created == []
        assert hooks.completed == []
        mock_run_flow.assert_not_called()

    def test_run_pipeline_empty_payload_layer_is_effect_task_env_alone(
        self, tmp_path: Path, afm_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """No payload → the layer is exactly the effective task env."""
        order: list[str] = []
        effective = self._config(PipelineConfig(env={"T": "1"}))
        self._patch_seams(monkeypatch, order, effective)
        monkeypatch.delenv("GOGA_EXTRA_ENV", raising=False)

        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents()),
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0) as mock_run_flow,
        ):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user", 50321)

        assert exit_code == 0
        assert mock_run_flow.call_args.kwargs["env"] == {"T": "1"}

    def test_run_pipeline_empty_composed_layer_pure_inheritance(
        self, tmp_path: Path, afm_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Empty task env and no payload → the empty layer passes as-is; afm still launches."""
        order: list[str] = []
        effective = self._config(PipelineConfig())
        self._patch_seams(monkeypatch, order, effective)
        monkeypatch.delenv("GOGA_EXTRA_ENV", raising=False)

        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents()),
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0) as mock_run_flow,
        ):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user", 50321)

        assert exit_code == 0
        # The empty layer travels as data — run_flow treats it as pure inheritance.
        assert mock_run_flow.call_args.kwargs["env"] == {}
        assert mock_run_flow.call_count == 1

    def test_run_pipeline_docker_level_fields_unconsumed_silently(
        self, tmp_path: Path, afm_dir: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """image/proxy/hosts of the effective config are applied-but-unconsumed, silently."""
        order: list[str] = []
        effective = ProjectConfig(
            language="python",
            image="img",
            dockerfile=None,
            build=None,
            pipeline=PipelineConfig(agent="codex", proxy="http://x", hosts={"h": "1"}),
        )
        self._patch_seams(monkeypatch, order, effective)
        monkeypatch.delenv("GOGA_EXTRA_ENV", raising=False)

        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents()),
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0),
        ):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user", 50321)

        assert exit_code == 0
        # No warning beyond the (empty) summary lines — docker-level fields
        # stay silent.
        captured = capsys.readouterr()
        assert captured.err.strip() == ""
        # The docker surface of the run coordination is the decoder alone —
        # no docker runner or encoder symbol ever joins the module.
        assert hasattr(_run_pipeline_module, "decode_extra_env")
        assert not hasattr(_run_pipeline_module, "encode_extra_env")
        assert not hasattr(_run_pipeline_module, "DockerRunner")


class TestRunPipelineProfileActivation:
    """Steps 8/9/19 — the activation context, the feedback line, and the layer export.

    The run coordination decodes the ``GOGA_HOME_PROFILES`` bundle and reads
    ``GOGA_PROFILE`` once (step 8), prints the launch feedback line when a
    workflow resolved (step 9), and composes the launch layer over the widened
    engine drop set with the effective profile exported explicitly (step 20).
    Every scenario drives the real resolution and the real config load (the
    conftest-authored ``.goga/config.yml``), with only ``compile_flow`` /
    ``run_flow`` and the hooks zone mocked at the module boundaries.
    """

    @staticmethod
    def _write_env_config(cwd: Path, env: dict[str, str]) -> None:
        """Overwrite the authored configuration with one pipeline.env layer."""
        lines = ["language: python", "pipeline:", "  env:"]
        # Values are double-quoted so YAML keeps them strings — an unquoted
        # ``OTHER: 1`` parses as int and trips the string-values validation.
        lines += [f'    {key}: "{value}"' for key, value in env.items()]
        (cwd / ".goga" / "config.yml").write_text("\n".join(lines) + "\n")

    def test_run_pipeline_launch_layer_exports_effective_profile(
        self,
        tmp_path: Path,
        isolated_cwd: Path,
        afm_dir: Path,
        capsys: pytest.CaptureFixture[str],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Design scenario: the effective profile exports above the dropped engine spoofs.

        The bundle carries ``mixa``; the workflow ``hard`` declares the
        literal default ``profile: mixa``; ``pipeline.env`` spoofs
        ``GOGA_PROFILE``/``GOGA_WORKFLOW`` and carries one plain entry; the
        CLI payload adds one entry. The captured layer keeps the two plain
        entries and exports exactly the EFFECTIVE profile — the spoofed
        values never enter, and stdout carries the full feedback line.
        """
        workflows_dir = isolated_cwd / ".goga" / "workflows"
        workflows_dir.mkdir(parents=True)
        (workflows_dir / "hard.yml").write_text("profile: mixa\nprompt: hard prompt\n")

        monkeypatch.setenv("GOGA_HOME_PROFILES", encode_home_profiles({"mixa": {"worker": {"agent": "codex"}}}))
        monkeypatch.delenv("GOGA_PROFILE", raising=False)
        monkeypatch.setenv("GOGA_EXTRA_ENV", encode_extra_env(["K=v"]))
        self._write_env_config(isolated_cwd, {"GOGA_PROFILE": "evil", "GOGA_WORKFLOW": "spoof", "OTHER": "1"})

        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents()),
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0) as mock_run_flow,
        ):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user", 50321, workflow="hard")

        assert exit_code == 0
        assert mock_run_flow.call_args.kwargs["env"] == {"OTHER": "1", "K": "v", "GOGA_PROFILE": "mixa"}

        captured = capsys.readouterr()
        assert 'Pipeline running with workflow "hard" and profile "mixa"' in captured.out

    def test_run_pipeline_damaged_bundle_no_events_no_launch(
        self,
        tmp_path: Path,
        isolated_cwd: Path,
        afm_dir: Path,
        capsys: pytest.CaptureFixture[str],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Design scenario: a damaged bundle is one clean error before the delivery.

        ``GOGA_HOME_PROFILES="###"`` decodes to nothing: the run returns 1
        with a clean stderr line naming the variable, no run event fires
        (neither creation nor completion), and afm never launches — the
        return precedes the amendment delivery and every downstream step.
        """
        monkeypatch.setenv("GOGA_HOME_PROFILES", "###")
        monkeypatch.delenv("GOGA_PROFILE", raising=False)

        hooks = _RecordingPipelineHooks()
        monkeypatch.setattr(_run_pipeline_module, "PipelineHooks", lambda: hooks)

        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow") as mock_compile,
            mock.patch.object(_run_pipeline_module, "run_flow") as mock_run_flow,
        ):
            exit_code = run_pipeline("deploy", project_dir, tmp_path / "user", 50321)

        assert exit_code == 1
        captured = capsys.readouterr()
        assert "GOGA_HOME_PROFILES" in captured.err
        assert "Traceback" not in captured.err + captured.out
        assert hooks.created == []
        assert hooks.completed == []
        assert hooks.order == []
        mock_run_flow.assert_not_called()
        mock_compile.assert_not_called()

    def test_run_pipeline_feedback_line_variants(
        self,
        tmp_path: Path,
        isolated_cwd: Path,
        afm_dir: Path,
        capsys: pytest.CaptureFixture[str],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The feedback line prints per the workflow resolution — never otherwise.

        Without a resolved workflow no line prints (activation ignored
        entirely); a profile-free workflow prints the short form naming the
        resolved file stem.
        """
        workflows_dir = isolated_cwd / ".goga" / "workflows"
        workflows_dir.mkdir(parents=True)
        (workflows_dir / "plain.yml").write_text("prompt: plain prompt\n")
        monkeypatch.delenv("GOGA_PROFILE", raising=False)
        monkeypatch.delenv("GOGA_HOME_PROFILES", raising=False)
        monkeypatch.delenv("GOGA_EXTRA_ENV", raising=False)

        project_dir = tmp_path / "pipelines"
        write_pipeline(project_dir)

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents()),
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0),
        ):
            run_pipeline("deploy", project_dir, tmp_path / "user", 50321)

        assert capsys.readouterr().out == ""

        with (
            mock.patch.object(_run_pipeline_module, "compile_flow", return_value=fake_documents()),
            mock.patch.object(_run_pipeline_module, "run_flow", return_value=0),
        ):
            run_pipeline("deploy", project_dir, tmp_path / "user", 50321, workflow="plain")

        assert capsys.readouterr().out == 'Pipeline running with workflow "plain"\n'
