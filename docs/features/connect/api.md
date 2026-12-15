# Connect — API

The facade of the domain package **`goga.connect`** — the installation of goga skills and commands into AI agents.

The signatures below are the CODEMANIFEST contract of the cell.

```python
connect(agents: list[str] | None = None, force_overwrite: bool = False, skills: list[Path] | None = None) -> int
install_pipelines(pipelines_dir: Path, force_overwrite: bool = False) -> int
resync_registered_agents(goga_home: Path) -> int
```

- `connect` — the full connection run for the named agents: install the goga skill bundle centrally into `~/.goga/skills/`, symlink it into each agent's skills directory, auto-discover the installed `goga_tool_*` packages and surface their skills and pipelines, and record the agents in `~/.goga/connect.yml`. `force_overwrite` replaces existing tool and custom skills that goga does not own. `agents` omitted or empty — re-apply the connection to every agent recorded in `~/.goga/connect.yml`, each with its own recorded `force_overwrite` (a passed `True` overrides all of them for the run). `skills` — custom-skill source directories: each `SKILL.md` subdirectory is installed centrally as `goga-<dirname>`; a non-empty list replaces the recorded `skill_sources` wholesale, omitting it leaves the list untouched. Returns the exit code.
- `install_pipelines` — copy a source directory's flat `*.yml` pipeline-files into `~/.goga/pipelines/` namespaced as `<tool>:<name>.yml` (a residual conflict on the destination is resolved with the `force_overwrite` semantics).
- `resync_registered_agents` — re-run the connection for every agent recorded in the home `connect.yml` — the re-sync invoked by `goga install`, `goga uninstall`, and `goga upgrade` after they change the installed package set. Custom skills recorded in `skill_sources` are reinstalled as part of each re-synced agent's central install.

## Example

```python
from goga.connect import connect

exit_code = connect(agents=["claude", "opencode"], force_overwrite=False)

# Re-apply the recorded connection to every registered agent
exit_code = connect()

# Register custom-skill sources (replace semantics) and connect
from pathlib import Path

exit_code = connect(agents=["claude"], skills=[Path.home() / "my-skills"])
```
