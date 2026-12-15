# Connect API — goga/connect

## Overview

The `goga.connect` module installs goga skills, commands, and pipelines centrally
into `~/.goga/`, then creates symlinks from each connected agent's directory into
`~/.goga/`. Custom skills — user-supplied skill directories passed via `skills` —
are installed centrally under the same `goga-` prefix and reach agents through the
same symlinks. A registry at `~/.goga/connect.yml` records which agents are
connected and with which `force_overwrite` setting, plus the recorded custom-skill
source directories, so commands that change the installed packages (`goga install`,
`goga upgrade`) can re-sync them afterwards.

## Usage

```python
from goga.connect import connect

# Install for a single agent
exit_code = connect(agents=["claude"])

# Install for multiple agents
exit_code = connect(agents=["claude", "codex"])

# Install with tool skill overwrite
exit_code = connect(agents=["claude"], force_overwrite=True)

# Re-apply the connection to every registered agent
exit_code = connect()

# Register custom-skill sources and connect in one call
from pathlib import Path

exit_code = connect(agents=["claude"], skills=[Path.home() / "my-skills"])
```

## Parameters

- `agents` — list of target AI agents. Supported: "claude", "codex", "cursor",
  "opencode", "qwen". Omitted or empty — re-apply the connection to every agent
  recorded in `~/.goga/connect.yml`, each with its own recorded `force_overwrite`.
- `force_overwrite` — allow overwriting existing skills from tool packages and
  custom-skill sources. Defaults to False. Persisted per-agent in
  `~/.goga/connect.yml`. With no agents passed it overrides the recorded values of
  all re-connected agents for the run and updates their registry entries.
- `skills` — list of custom-skill source directories. Omitted or empty — the
  recorded source list is left untouched. Non-empty — the list replaces the recorded
  one; relative paths are resolved against the caller's current working directory
  and persisted as absolute paths.

## Return Value

- `0` — success
- `1` — error: no registered agents when none were passed, unsupported agent,
  resources not found, download failure, pipeline installation failure, or an
  invalid `skills` path (missing or not a directory)

## Custom Skills

Each immediate subdirectory of a source directory that contains `SKILL.md` is one
skill. It is installed centrally as `~/.goga/skills/goga-<dirname>` — a directory
name already starting with `goga-` is not double-prefixed. Agents receive the skill
through the regular `goga-*` symlinks; no separate activation is needed.

- Passing `skills` replaces the recorded source list; omitting it leaves the list
  untouched.
- Every subsequent `connect()` or re-sync reinstalls the custom skills from the
  recorded sources — the central purge on each run is compensated by the reinstall.
- A name collision with an internal, tool, or other custom skill is skipped with a
  warning unless `force_overwrite` is set, in which case the existing skill is
  overwritten.
- A subdirectory without `SKILL.md` is skipped with a warning; a source directory
  with no valid skills at all is warning-only and does not affect the exit code.
- A recorded source directory that no longer exists produces a warning on stderr,
  contributes no skills, and leaves the exit code and the registry record unchanged.

## Re-sync API

`resync_registered_agents(goga_home)` re-applies `connect` to every agent listed in
`<goga_home>/connect.yml`, each with its own recorded `force_overwrite`. It is the
single, shared entry point for post-change activation used by `goga install`,
`goga upgrade`, and `goga uninstall`. A missing or empty registry is a no-op that
returns 0. Custom skills recorded in the registry are reinstalled as part of each
re-applied connection.

```python
from goga.connect import resync_registered_agents
from pathlib import Path

# Re-sync every connected agent for the current user after a package change
exit_code = resync_registered_agents(Path.home() / ".goga")
```

Return value: `0` when every agent re-synced or the registry is missing/empty;
otherwise the first non-zero `connect` exit code. The loop continues after a
per-agent failure and reports the first one.

## Diagnostic Output

Every invocation of `connect()` prints a per-agent line to stderr as soon as it
begins processing that agent:

```
Connecting agent: claude
```

When `connect()` runs without agents against a non-empty registry, it first prints
a one-line banner so the user can distinguish a re-apply from an explicit connect:

```
Re-syncing 3 registered agent(s): claude, codex, opencode
```

The banner is followed by the per-agent lines and the regular central-install /
pipeline / symlink summaries. Running without agents against a missing or empty
registry prints a hint to pass an agent explicitly and exits 1 — no filesystem
mutation happens.

## Central Installation Model

`~/.goga/` is the single source of truth:

| Directory               | Contents                                                 |
|-------------------------|----------------------------------------------------------|
| `~/.goga/skills/`       | All goga skills (goga-cell, goga-ast, ...) + goga-tool-* + custom goga-* |
| `~/.goga/commands/`     | goga commands (claude/opencode/qwen consume them via symlink) |
| `~/.goga/pipelines/`    | Pipeline `*.yml` files (populated by `install_pipelines`)|
| `~/.goga/connect.yml`   | Registry of connected agents, per-agent force_overwrite, and custom-skill sources |

## Registry Format

`~/.goga/connect.yml`:

```yaml
agents:
  claude:
    force_overwrite: false
  codex:
    force_overwrite: true
skill_sources:
  - /home/user/my-skills
```

Each call to `connect(agents=[...], force_overwrite=...)` updates the entries for
the listed agents; entries for agents not in the current call are preserved. A
non-empty `skills` list replaces `skill_sources` wholesale; omitting it leaves the
list untouched. `goga install` and `goga upgrade` read this file via
`resync_registered_agents` to re-sync the connected agents after a package change,
using the per-agent `force_overwrite`.

## Side Effects

- Recreates `~/.goga/{skills,commands}` (purge + copy from `goga/assets/`).
- Downloads `dsl.md` from GitHub into `~/.goga/skills/goga-cell/dsl.md`.
- Discovers `goga_tool_*` packages and copies their skills into `~/.goga/skills/`.
- Installs custom skills from the effective source list into `~/.goga/skills/` under
  the `goga-` prefix.
- Purges stale `goga-*` entries under each `~/.<agent>/skills/`.
- Creates symlinks from agent directories into `~/.goga/`.
- Calls `install_pipelines` to populate `~/.goga/pipelines/`. Tool pipelines install
  namespaced as `<tool>:<name>.yml`, so they are run as `goga pipeline <tool>:<name>`
  (e.g. `goga pipeline acme:deploy`); internal goga pipelines stay un-prefixed
  (e.g. `goga pipeline feature`). The `<tool>` prefix is normalized to the canonical
  hyphenated tool name — for a multi-word tool whose package is `goga-tool-hello-world`
  (top-level module `goga_tool_hello_world`), the pipeline lands at
  `hello-world:<name>.yml` and is run as `goga pipeline hello-world:<name>` (underscores
  are replaced with hyphens). Each tool pipeline occupies its own `<tool>:` stem, distinct
  from the un-prefixed internal pipelines and from other tools' stems.
- Writes `~/.goga/connect.yml` (single writer).

## Preconditions

- The user must have write access to `~/.goga/` and to each agent's target directory.
- Custom-skill source paths passed to `skills` must exist and be directories —
  validated before any filesystem mutation.
- On Windows, symlink creation may require elevated privileges or Developer Mode.

## Anti-patterns

- Do not copy assets directly into per-agent directories — the centralized model requires symlinks.
- Do not write to `~/.goga/connect.yml` from outside `goga/connect` — it is the single
  writer. The `goga install` and `goga upgrade` commands call `connect()` /
  `resync_registered_agents()` for activation and never write the registry directly.
- Do not expect an empty `skills` list to clear the recorded sources — the list is
  either replaced by a non-empty one or left untouched.
