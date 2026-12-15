"""Integration tests for commands-split: CLI wrappers delegate to business logic cells."""

from __future__ import annotations

import importlib
from pathlib import Path
from unittest import mock

from click.testing import CliRunner
from goga.cli import app
from goga.commands.build import build as build_cli
from goga.commands.connect import connect as connect_cli
from goga.commands.schema import schema as schema_cli
from goga.commands.usages import usages as usages_cli
from goga.schema.hooks import SchemaNode

from tests.conftest import cwd as _cwd

# Mock-patching targets the implementation sub-modules where *_logic imports live,
# not the package __init__.py which only re-exports the click command.
_usages_mod = importlib.import_module("goga.commands.usages.usages")
_schema_mod = importlib.import_module("goga.commands.schema.schema")
_build_mod = importlib.import_module("goga.commands.build.build")
_connect_mod = importlib.import_module("goga.commands.connect.connect")
_connect_impl = importlib.import_module("goga.connect.connect")

# --- usages sync delegation ---


class TestUsagesSyncDelegation:
    def test_usages_sync_delegates_to_sync_logic(self) -> None:
        with mock.patch.object(_usages_mod, "sync_logic", return_value=0) as mock_logic:
            runner = CliRunner()
            result = runner.invoke(usages_cli, ["sync"])

        mock_logic.assert_called_once_with(False, None, None)
        assert result.exit_code == 0

    def test_usages_sync_delegates_exit_code_1(self) -> None:
        with mock.patch.object(_usages_mod, "sync_logic", return_value=1):
            runner = CliRunner()
            result = runner.invoke(usages_cli, ["sync"])

        assert result.exit_code == 1

    def test_usages_cli_registered_in_app(self) -> None:
        runner = CliRunner()
        result = runner.invoke(app, ["usages", "--help"])
        assert result.exit_code == 0
        assert "sync" in result.output.lower()


# --- schema delegation ---


class TestSchemaDelegation:
    def test_schema_delegates_to_schema_logic(self, tmp_path: Path) -> None:
        (tmp_path / "CODEMANIFEST").write_text(
            'Usages: {}\n\nAnnotations: ""\n\n---\n\n---\nAuthor: T\nCreatedAt: 01/01/01\nDescription: D\n',
            encoding="utf-8",
        )

        with (
            mock.patch.object(
                _schema_mod,
                "schema_logic",
                return_value=[SchemaNode(path=".", description="", types=[], usages=[], dependencies=[], children=[])],
            ) as mock_logic,
            _cwd(tmp_path),
        ):
            runner = CliRunner()
            result = runner.invoke(schema_cli, [])

        mock_logic.assert_called_once_with([], None, [], ignore=None)
        assert result.exit_code == 0
        assert '"cell": "."' in result.output

    def test_schema_delegates_with_cells_and_options(self, tmp_path: Path) -> None:
        with (
            mock.patch.object(
                _schema_mod,
                "schema_logic",
                return_value=[
                    SchemaNode(path="pkg_a", description="", types=[], usages=[], dependencies=[], children=[])
                ],
            ) as mock_logic,
            _cwd(tmp_path),
        ):
            runner = CliRunner()
            result = runner.invoke(schema_cli, ["pkg_a", "--max-depth", "2", "--depends-on", "lib"])

        mock_logic.assert_called_once_with(["pkg_a"], 2, ["lib"], ignore=None)
        assert result.exit_code == 0

    def test_schema_handles_value_error_from_logic(self, tmp_path: Path) -> None:
        with (
            mock.patch.object(_schema_mod, "schema_logic", side_effect=ValueError("2 error(s) found")),
            _cwd(tmp_path),
        ):
            runner = CliRunner()
            result = runner.invoke(schema_cli, [])

        assert result.exit_code == 1
        assert "error" in result.output.lower()

    def test_schema_cli_registered_in_app(self) -> None:
        runner = CliRunner()
        result = runner.invoke(app, ["schema", "--help"])
        assert result.exit_code == 0
        assert "cells" in result.output.lower()


# --- build delegation ---


class TestBuildDelegation:
    def test_build_dry_run_delegates_to_docker_runner(self, tmp_path: Path, write_goga_config) -> None:
        write_goga_config()

        with (
            mock.patch.object(_build_mod, "_check_docker", return_value=True),
            mock.patch.object(_build_mod, "_write_env_file", return_value=tmp_path / "env"),
            mock.patch.object(_build_mod, "DockerRunner") as mock_runner,
            _cwd(tmp_path),
        ):
            mock_runner.return_value.run.return_value = 0
            runner = CliRunner()
            result = runner.invoke(
                build_cli,
                ["--skip-manifest-check", "--dry-run", "plan.md"],
            )

        assert result.exit_code == 0

    def test_build_runner_exit_code_propagates_to_cli(self, tmp_path: Path, write_goga_config) -> None:
        write_goga_config()

        with (
            mock.patch.object(_build_mod, "_check_docker", return_value=True),
            mock.patch.object(_build_mod, "_write_env_file", return_value=tmp_path / "env"),
            mock.patch.object(_build_mod, "DockerRunner") as mock_runner,
            _cwd(tmp_path),
        ):
            mock_runner.return_value.run.return_value = 42
            runner = CliRunner()
            result = runner.invoke(build_cli, ["--skip-manifest-check", "plan.md"])

        assert result.exit_code == 42

    def test_build_config_error_raises_click_exception(self, tmp_path: Path) -> None:
        with (
            mock.patch.object(_build_mod, "_check_docker", return_value=True),
            _cwd(tmp_path),
        ):
            runner = CliRunner()
            result = runner.invoke(build_cli, ["--skip-manifest-check", "plan.md"])

        assert result.exit_code != 0
        assert "config" in result.output.lower()

    def test_build_cli_registered_in_app(self) -> None:
        runner = CliRunner()
        result = runner.invoke(app, ["build", "--help"])
        assert result.exit_code == 0
        assert "plan" in result.output.lower()

    def test_build_passes_all_cli_options(self, tmp_path: Path, write_goga_config) -> None:
        write_goga_config()

        with (
            mock.patch.object(_build_mod, "_check_docker", return_value=True),
            mock.patch.object(_build_mod, "_write_env_file", return_value=tmp_path / "env"),
            mock.patch.object(_build_mod, "DockerRunner") as mock_runner,
            _cwd(tmp_path),
        ):
            mock_runner.return_value.run.return_value = 0
            runner = CliRunner()
            result = runner.invoke(
                build_cli,
                [
                    "--skip-manifest-check",
                    "--session-timeout",
                    "30m",
                    "--idle-timeout",
                    "5m",
                    "--wait",
                    "10s",
                    "--max-iterations",
                    "5",
                    "--review-patience",
                    "3",
                    "my-plan.md",
                ],
            )

        assert result.exit_code == 0
        args = mock_runner.return_value.run.call_args.args[0]
        assert "--session-timeout" in args
        assert "30m" in args
        assert "--idle-timeout" in args
        assert "5m" in args
        assert "--wait" in args
        assert "10s" in args
        assert "--max-iterations" in args
        assert "5" in args
        assert "--review-patience" in args
        assert "3" in args


# --- install delegation ---


def _mock_requests_response(content: bytes = b"dsl content") -> mock.MagicMock:
    mock_response = mock.MagicMock()
    mock_response.content = content
    mock_response.status_code = 200
    mock_response.raise_for_status = mock.MagicMock()
    return mock_response


class TestInstallDelegation:
    def test_install_delegates_to_connect_logic(self, tmp_path: Path) -> None:
        with (
            mock.patch.object(_connect_mod, "connect_logic", return_value=0) as mock_logic,
            mock.patch("pathlib.Path.home", return_value=tmp_path),
            mock.patch.object(_connect_impl.requests, "get", return_value=_mock_requests_response()),
        ):
            runner = CliRunner()
            result = runner.invoke(connect_cli, ["claude"])

        assert result.exit_code == 0
        call_args = mock_logic.call_args
        assert call_args.kwargs["agents"] == ["claude"]

    def test_install_delegates_with_multiple_agents(self, tmp_path: Path) -> None:
        with (
            mock.patch.object(_connect_mod, "connect_logic", return_value=0) as mock_logic,
            mock.patch("pathlib.Path.home", return_value=tmp_path),
        ):
            runner = CliRunner()
            result = runner.invoke(connect_cli, ["claude", "codex"])

        assert result.exit_code == 0
        call_args = mock_logic.call_args
        assert call_args.kwargs["agents"] == ["claude", "codex"]

    def test_install_delegates_exit_code_1(self, tmp_path: Path) -> None:
        with (
            mock.patch.object(_connect_mod, "connect_logic", return_value=1),
            mock.patch("pathlib.Path.home", return_value=tmp_path),
        ):
            runner = CliRunner()
            result = runner.invoke(connect_cli, ["unknown"])

        assert result.exit_code == 1

    def test_install_no_agents_fails(self, tmp_path: Path) -> None:
        with mock.patch("pathlib.Path.home", return_value=tmp_path):
            runner = CliRunner()
            result = runner.invoke(connect_cli, [])

        assert result.exit_code != 0

    def test_connect_cli_registered_in_app(self) -> None:
        runner = CliRunner()
        result = runner.invoke(app, ["connect", "--help"])
        assert result.exit_code == 0
        assert "agent" in result.output.lower()


# --- cross-cutting: all commands delegate through app ---


class TestAllCommandsDelegationViaApp:
    def test_usages_sync_via_app_delegates(self, tmp_path: Path) -> None:
        with mock.patch.object(_usages_mod, "sync_logic", return_value=0) as mock_logic:
            runner = CliRunner()
            result = runner.invoke(app, ["usages", "sync"])

        mock_logic.assert_called_once_with(False, None, None)
        assert result.exit_code == 0

    def test_schema_via_app_delegates(self, tmp_path: Path) -> None:
        with (
            mock.patch.object(_schema_mod, "schema_logic", return_value=[]) as mock_logic,
            _cwd(tmp_path),
        ):
            runner = CliRunner()
            result = runner.invoke(app, ["schema"])

        mock_logic.assert_called_once_with([], None, [], ignore=None)
        assert result.exit_code == 0
        assert "[]" in result.output

    def test_build_via_app_delegates(self, tmp_path: Path, write_goga_config) -> None:
        write_goga_config()

        with (
            mock.patch.object(_build_mod, "_check_docker", return_value=True),
            mock.patch.object(_build_mod, "_write_env_file", return_value=tmp_path / "env"),
            mock.patch.object(_build_mod, "DockerRunner") as mock_runner,
            _cwd(tmp_path),
        ):
            mock_runner.return_value.run.return_value = 0
            runner = CliRunner()
            result = runner.invoke(app, ["build", "--skip-manifest-check", "plan.md"])

        assert result.exit_code == 0

    def test_install_via_app_delegates(self, tmp_path: Path) -> None:
        with (
            mock.patch.object(_connect_mod, "connect_logic", return_value=0) as mock_logic,
            mock.patch("pathlib.Path.home", return_value=tmp_path),
        ):
            runner = CliRunner()
            result = runner.invoke(app, ["connect", "claude"])

        assert result.exit_code == 0
        assert mock_logic.call_args.kwargs["agents"] == ["claude"]
