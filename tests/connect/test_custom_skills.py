"""Logic tests for custom-skill installation through ``connect`` (explicit-agents path)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml


def _add_skill(source: Path, name: str, content: str = "# skill") -> None:
    """Create ``<source>/<name>/SKILL.md`` with the given content."""
    (source / name).mkdir(parents=True, exist_ok=True)
    (source / name / "SKILL.md").write_text(content)


def _read_registry(home: Path) -> dict:
    """Load ``<home>/.goga/connect.yml`` for assertions."""
    return yaml.safe_load((home / ".goga" / "connect.yml").read_text())


class TestCustomSkillsInstall:
    def test_custom_skills_installs_each_valid_subdir(self, tmp_path: Path, agent_resources: Path, connect_ctx) -> None:
        home = tmp_path / "home"
        home.mkdir()
        source = tmp_path / "src"
        _add_skill(source, "my-skill", "# mine")
        _add_skill(source, "other", "# other")

        result = connect_ctx(agent_resources, home, ["claude"], skills=[source])

        assert result == 0
        assert (home / ".goga" / "skills" / "goga-my-skill" / "SKILL.md").read_text() == "# mine"
        assert (home / ".goga" / "skills" / "goga-other" / "SKILL.md").is_file()
        assert (home / ".claude" / "skills" / "goga-my-skill").is_symlink()
        assert _read_registry(home)["skill_sources"] == [str(source.resolve())]

    def test_custom_skills_no_double_prefix_for_goga_named_dir(
        self, tmp_path: Path, agent_resources: Path, connect_ctx
    ) -> None:
        home = tmp_path / "home"
        home.mkdir()
        source = tmp_path / "src"
        _add_skill(source, "goga-extra", "# extra")

        result = connect_ctx(agent_resources, home, ["claude"], skills=[source])

        assert result == 0
        assert (home / ".goga" / "skills" / "goga-extra" / "SKILL.md").is_file()
        assert not (home / ".goga" / "skills" / "goga-goga-extra").exists()

    def test_custom_skills_reinstalled_from_recorded_sources_on_later_connect(
        self, tmp_path: Path, agent_resources: Path, connect_ctx
    ) -> None:
        home = tmp_path / "home"
        home.mkdir()
        source = tmp_path / "src"
        _add_skill(source, "my-skill", "# mine")

        assert connect_ctx(agent_resources, home, ["claude"], skills=[source]) == 0
        result = connect_ctx(agent_resources, home, ["claude"])

        assert result == 0
        assert (home / ".goga" / "skills" / "goga-my-skill" / "SKILL.md").read_text() == "# mine"
        assert _read_registry(home)["skill_sources"] == [str(source.resolve())]

    def test_registry_skill_sources_replaced_wholesale_and_untouched(
        self, tmp_path: Path, agent_resources: Path, connect_ctx
    ) -> None:
        home = tmp_path / "home"
        home.mkdir()
        src_a, src_b, src_c = (tmp_path / name for name in ("src_a", "src_b", "src_c"))
        for source in (src_a, src_b, src_c):
            _add_skill(source, "s", f"# {source.name}")

        connect_ctx(agent_resources, home, ["claude"], skills=[src_a])

        assert connect_ctx(agent_resources, home, ["claude"], skills=[src_b, src_c]) == 0
        assert _read_registry(home)["skill_sources"] == [str(src_b), str(src_c)]

        assert connect_ctx(agent_resources, home, ["claude"]) == 0
        assert _read_registry(home)["skill_sources"] == [str(src_b), str(src_c)]

        assert connect_ctx(agent_resources, home, ["claude"], skills=[]) == 0
        assert _read_registry(home)["skill_sources"] == [str(src_b), str(src_c)]

    def test_relative_skills_path_resolved_against_cwd(
        self, tmp_path: Path, agent_resources: Path, connect_ctx, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        home = tmp_path / "home"
        home.mkdir()
        source = tmp_path / "rel-src"
        _add_skill(source, "s")

        monkeypatch.chdir(tmp_path)
        result = connect_ctx(agent_resources, home, ["claude"], skills=[Path("rel-src")])

        assert result == 0
        assert _read_registry(home)["skill_sources"] == [str(tmp_path / "rel-src")]

    def test_custom_skill_named_tool_prefix_lands_in_tool_namespace(
        self, tmp_path: Path, agent_resources: Path, connect_ctx
    ) -> None:
        home = tmp_path / "home"
        home.mkdir()
        source = tmp_path / "src"
        _add_skill(source, "tool-demo")

        result = connect_ctx(agent_resources, home, ["claude"], skills=[source])

        assert result == 0
        assert (home / ".goga" / "skills" / "goga-tool-demo" / "SKILL.md").is_file()


class TestCustomSkillsValidation:
    def test_skills_missing_path_exits_before_any_install(
        self, tmp_path: Path, agent_resources: Path, connect_ctx, capsys: pytest.CaptureFixture[str]
    ) -> None:
        home = tmp_path / "home"
        home.mkdir()

        result = connect_ctx(agent_resources, home, ["claude"], skills=[tmp_path / "nope"])

        assert result == 1
        captured = capsys.readouterr()
        assert "nope" in captured.err
        assert "not a directory" in captured.err
        assert not (home / ".goga").exists()

    def test_skills_file_path_is_rejected(
        self, tmp_path: Path, agent_resources: Path, connect_ctx, capsys: pytest.CaptureFixture[str]
    ) -> None:
        home = tmp_path / "home"
        home.mkdir()
        afile = tmp_path / "afile.md"
        afile.write_text("regular file")

        result = connect_ctx(agent_resources, home, ["claude"], skills=[afile])

        assert result == 1
        captured = capsys.readouterr()
        assert "afile.md" in captured.err
        assert "not a directory" in captured.err
        assert not (home / ".goga").exists()


class TestCustomSkillsWarnings:
    def test_custom_skill_subdir_without_skill_md_skipped_with_warning(
        self, tmp_path: Path, agent_resources: Path, connect_ctx, capsys: pytest.CaptureFixture[str]
    ) -> None:
        home = tmp_path / "home"
        home.mkdir()
        source = tmp_path / "src"
        _add_skill(source, "good")
        (source / "bad").mkdir()
        (source / "bad" / "notes.txt").write_text("not a skill")

        result = connect_ctx(agent_resources, home, ["claude"], skills=[source])

        assert result == 0
        captured = capsys.readouterr()
        assert "SKILL.md" in captured.err
        assert (home / ".goga" / "skills" / "goga-good" / "SKILL.md").is_file()
        assert not (home / ".goga" / "skills" / "goga-bad").exists()

    def test_custom_skill_source_with_no_valid_skills_is_warning_only(
        self, tmp_path: Path, agent_resources: Path, connect_ctx, capsys: pytest.CaptureFixture[str]
    ) -> None:
        home = tmp_path / "home"
        home.mkdir()
        source = tmp_path / "src"
        (source / "notaskill").mkdir(parents=True)
        (source / "notaskill" / "README.md").write_text("no SKILL.md here")

        result = connect_ctx(agent_resources, home, ["claude"], skills=[source])

        assert result == 0
        captured = capsys.readouterr()
        assert "SKILL.md" in captured.err
        assert not (home / ".goga" / "skills" / "goga-notaskill").exists()
        assert _read_registry(home)["skill_sources"] == [str(source.resolve())]

    def test_disappeared_recorded_source_warns_and_stays_recorded(
        self, tmp_path: Path, agent_resources: Path, connect_ctx, capsys: pytest.CaptureFixture[str]
    ) -> None:
        home = tmp_path / "home"
        home.mkdir()
        source = tmp_path / "src"
        _add_skill(source, "my-skill")

        assert connect_ctx(agent_resources, home, ["claude"], skills=[source]) == 0
        shutil.rmtree(source)

        result = connect_ctx(agent_resources, home, ["claude"])

        assert result == 0
        captured = capsys.readouterr()
        assert "no longer exists" in captured.err
        assert _read_registry(home)["skill_sources"] == [str(source.resolve())]


class TestCustomSkillsCollisions:
    def test_custom_skill_collision_with_internal_skill(
        self, tmp_path: Path, agent_resources: Path, connect_ctx, capsys: pytest.CaptureFixture[str]
    ) -> None:
        home = tmp_path / "home"
        home.mkdir()
        source = tmp_path / "src"
        _add_skill(source, "cell", "hijack")
        central_cell = home / ".goga" / "skills" / "goga-cell" / "SKILL.md"

        assert connect_ctx(agent_resources, home, ["claude"], skills=[source]) == 0
        assert "already exists" in capsys.readouterr().err
        assert central_cell.read_text() == "# cell skill"

        assert connect_ctx(agent_resources, home, ["claude"], skills=[source], force_overwrite=True) == 0
        assert central_cell.read_text() == "hijack"

    def test_custom_skill_collision_between_two_sources(
        self, tmp_path: Path, agent_resources: Path, connect_ctx, capsys: pytest.CaptureFixture[str]
    ) -> None:
        home = tmp_path / "home"
        home.mkdir()
        src_a, src_b = tmp_path / "src_a", tmp_path / "src_b"
        _add_skill(src_a, "dup", "A")
        _add_skill(src_b, "dup", "B")
        central_dup = home / ".goga" / "skills" / "goga-dup" / "SKILL.md"

        assert connect_ctx(agent_resources, home, ["claude"], skills=[src_a, src_b]) == 0
        assert "already exists" in capsys.readouterr().err
        assert central_dup.read_text() == "A"

        assert connect_ctx(agent_resources, home, ["claude"], skills=[src_a, src_b], force_overwrite=True) == 0
        assert central_dup.read_text() == "B"
