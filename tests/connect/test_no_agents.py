"""Logic tests for the no-agents re-apply mode of ``connect``."""

from __future__ import annotations

import importlib
from pathlib import Path
from unittest import mock

import pytest
import yaml

_connect_mod = importlib.import_module("goga.connect.connect")


def _read_registry(home: Path) -> dict:
    """Load ``<home>/.goga/connect.yml`` for assertions."""
    return yaml.safe_load((home / ".goga" / "connect.yml").read_text())


class TestNoAgentsReapply:
    def test_no_agents_reapplies_each_registered_agent_with_own_force(
        self, tmp_path: Path, agent_resources: Path, connect_ctx, connect_yml, capsys: pytest.CaptureFixture[str]
    ) -> None:
        home = tmp_path / "home"
        connect_yml(
            home,
            agents={"claude": {"force_overwrite": False}, "codex": {"force_overwrite": True}},
        )

        result = connect_ctx(agent_resources, home, [])

        assert result == 0
        captured = capsys.readouterr()
        assert "Re-syncing 2 registered agent(s): claude, codex" in captured.err
        assert (home / ".claude" / "skills" / "goga-cell" / "SKILL.md").is_file()
        assert (home / ".codex" / "skills" / "goga-cell" / "SKILL.md").is_file()
        registry = _read_registry(home)
        assert registry["agents"]["claude"]["force_overwrite"] is False
        assert registry["agents"]["codex"]["force_overwrite"] is True

    def test_no_agents_force_overwrite_overrides_recorded_values(
        self, tmp_path: Path, agent_resources: Path, connect_ctx, connect_yml
    ) -> None:
        home = tmp_path / "home"
        connect_yml(home, agents={"claude": {"force_overwrite": False}})

        result = connect_ctx(agent_resources, home, [], force_overwrite=True)

        assert result == 0
        assert _read_registry(home)["agents"]["claude"]["force_overwrite"] is True

    def test_no_agents_with_skills_prerecords_source_list(
        self, tmp_path: Path, agent_resources: Path, connect_ctx, connect_yml
    ) -> None:
        home = tmp_path / "home"
        connect_yml(home, agents={"claude": {"force_overwrite": False}})
        src2 = tmp_path / "src2"
        (src2 / "fresh").mkdir(parents=True)
        (src2 / "fresh" / "SKILL.md").write_text("# fresh")

        result = connect_ctx(agent_resources, home, [], skills=[src2])

        assert result == 0
        assert _read_registry(home)["skill_sources"] == [str(src2.resolve())]
        assert (home / ".goga" / "skills" / "goga-fresh" / "SKILL.md").is_file()

    def test_no_agents_continues_after_agent_failure_and_returns_nonzero(
        self, tmp_path: Path, agent_resources: Path, connect_ctx, connect_yml, capsys: pytest.CaptureFixture[str]
    ) -> None:
        home = tmp_path / "home"
        connect_yml(home, agents={"claude": {"force_overwrite": False}, "codex": {"force_overwrite": False}})
        real_symlinks = _connect_mod._create_agent_symlinks

        def failing_symlinks(agent: str, target: Path, goga_home: Path):
            if agent == "claude":
                raise OSError("simulated activation failure")
            return real_symlinks(agent, target, goga_home)

        with mock.patch.object(_connect_mod, "_create_agent_symlinks", failing_symlinks):
            result = connect_ctx(agent_resources, home, [])

        assert result == 1
        captured = capsys.readouterr()
        assert "Connecting agent: claude" in captured.err
        assert "Connecting agent: codex" in captured.err
        assert (home / ".codex" / "skills" / "goga-cell" / "SKILL.md").is_file()
        registry = _read_registry(home)
        assert registry["agents"]["claude"] == {"force_overwrite": False}
        assert registry["agents"]["codex"] == {"force_overwrite": False}


class TestNoAgentsNegative:
    def test_no_agents_missing_registry_hints_and_exits_clean(
        self, tmp_path: Path, agent_resources: Path, connect_ctx, capsys: pytest.CaptureFixture[str]
    ) -> None:
        home = tmp_path / "home"
        home.mkdir()

        result = connect_ctx(agent_resources, home, [])

        assert result == 1
        assert "pass an agent explicitly" in capsys.readouterr().err
        assert not (home / ".goga").exists()
        assert not (home / ".claude").exists()

    def test_no_agents_empty_agents_map_hints_and_exits(
        self, tmp_path: Path, agent_resources: Path, connect_ctx, connect_yml, capsys: pytest.CaptureFixture[str]
    ) -> None:
        home = tmp_path / "home"
        connect_yml(home, skill_sources=[Path("/x")])

        result = connect_ctx(agent_resources, home, [])

        assert result == 1
        assert "pass an agent explicitly" in capsys.readouterr().err
        assert not (home / ".goga" / "skills").exists()

    def test_no_agents_malformed_registry_hints_and_exits(
        self, tmp_path: Path, agent_resources: Path, connect_ctx, capsys: pytest.CaptureFixture[str]
    ) -> None:
        home = tmp_path / "home"
        (home / ".goga").mkdir(parents=True)
        (home / ".goga" / "connect.yml").write_text("agents: [unclosed")

        result = connect_ctx(agent_resources, home, [])

        assert result == 1
        assert "pass an agent explicitly" in capsys.readouterr().err
        assert not (home / ".goga" / "skills").exists()

    def test_no_agents_non_mapping_registry_hints_and_exits(
        self, tmp_path: Path, agent_resources: Path, connect_ctx, capsys: pytest.CaptureFixture[str]
    ) -> None:
        home = tmp_path / "home"
        (home / ".goga").mkdir(parents=True)
        (home / ".goga" / "connect.yml").write_text("- claude\n- codex\n")

        result = connect_ctx(agent_resources, home, [])

        assert result == 1
        assert "pass an agent explicitly" in capsys.readouterr().err
        assert not (home / ".goga" / "skills").exists()

    def test_no_agents_with_invalid_skills_and_missing_registry_emits_agent_hint(
        self, tmp_path: Path, agent_resources: Path, connect_ctx, capsys: pytest.CaptureFixture[str]
    ) -> None:
        home = tmp_path / "home"
        home.mkdir()

        result = connect_ctx(agent_resources, home, [], skills=[tmp_path / "nope"])

        assert result == 1
        captured = capsys.readouterr()
        assert "pass an agent explicitly" in captured.err
        assert "not a directory" not in captured.err

    def test_no_agents_unsupported_recorded_agent_exits_before_mutation(
        self, tmp_path: Path, agent_resources: Path, connect_ctx, connect_yml, capsys: pytest.CaptureFixture[str]
    ) -> None:
        home = tmp_path / "home"
        connect_yml(home, agents={"claude": {"force_overwrite": False}, "unknown": {"force_overwrite": False}})

        result = connect_ctx(agent_resources, home, [])

        assert result == 1
        assert "unsupported agent" in capsys.readouterr().err
        assert not (home / ".claude").exists()


class TestNoAgentsEdge:
    def test_no_agents_non_dict_entry_defaults_force_false(
        self, tmp_path: Path, agent_resources: Path, connect_ctx, connect_yml
    ) -> None:
        home = tmp_path / "home"
        connect_yml(home, agents={"claude": True, "codex": {}})

        result = connect_ctx(agent_resources, home, [])

        assert result == 0
        assert (home / ".claude" / "skills" / "goga-cell" / "SKILL.md").is_file()
        assert (home / ".codex" / "skills" / "goga-cell" / "SKILL.md").is_file()
        registry = _read_registry(home)
        assert registry["agents"]["claude"]["force_overwrite"] is False
        assert registry["agents"]["codex"]["force_overwrite"] is False
