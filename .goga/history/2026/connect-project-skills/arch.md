# Architecture Plan — `goga connect` optional agents and custom skills

## Topic

Short name: `goga connect` — optional agents and custom skills from `--skills` directories

Plan path: `.goga/history/2026/connect-project-skills/arch.md` (this file)

Source task: `.goga/history/2026/connect-project-skills/task.md`; authoritative decision
record: `.goga/history/2026/connect-project-skills/adr.md`.

## Implementation Order

| # | Cell | Marks | Rationale |
| --- | --- | --- | --- |
| 1 | `goga/connect` | modified | Leaf cell — no Imports; defines the contract that the CLI cell imports. Must land first so the consumer compiles against the final signature. |
| 2 | `goga/commands/connect` | modified | Depends on `goga/connect` (imports `connect AS connect_logic`). Thin wrapper over the new signature. |

No cells are created. `goga/commands/install`, `goga/commands/upgrade`, the
`goga/commands` facade, and the root `goga` facade are untouched.

## Artifacts

### Cell 1: `goga/connect` — MODIFIED

#### CODEMANIFEST diff (`goga/connect/CODEMANIFEST`)

Change list (the result of each change is the current state, not a changelog):

1. **Header — `Usages.connect_yml_schema` (inline practice): REPLACE** the schema text
   with the version below (adds the `skill_sources` key and its semantics).
2. **Header — `Annotations` (global): REPLACE** the registry sentence and add the
   agent-list resolution sentence (full new block below).
3. **Body — routine `connect`: RENAME the declaration key** from
   `"connect(agents: list[str], force_overwrite: bool = False) -> exit_code:int"` to
   the new signature and **REPLACE its `annotations` block** with the full new text
   below. `location` stays `connect.py`.
4. **Body — `install_pipelines`: UNCHANGED** (carried verbatim).
5. **Body — `resync_registered_agents`: UNCHANGED** (carried verbatim).
6. **Footer — `Description`: EXTEND** with the custom-skill sources clause (full new
   text below).

**New header blocks:**

```yaml
Usages:
  convention: .goga/usages/conventions.md
  requests: .goga/usages/cooks/requests.md
  beautiful_yaml: .goga/usages/cooks/beautiful_yaml.md
  connect_yml_schema: |
    Schema for ~/.goga/connect.yml — registry of connected agents and custom-skill sources.

    Format:
    ```yaml
    agents:
      <agent_name>:              # one of: claude, codex, cursor, opencode, qwen
        force_overwrite: <bool>  # per-agent; persisted by connect(), read by upgrade()/install() via resync_registered_agents
    skill_sources:               # custom-skill source directories, absolute paths
      - /abs/path/to/skills_dir
    ```

    Semantics:
    - Each call to connect(agents=[...], force_overwrite=X) updates entries for listed agents only
    - Entries for agents not in the current call are preserved
    - A non-empty skills list passed to connect() replaces skill_sources wholesale;
      omitting it leaves the list untouched
    - skill_sources entries are absolute paths recorded at invocation time
      (relative paths are resolved against the caller's cwd)
    - A source directory that no longer exists at install time stays recorded
      and contributes no skills
    - Missing file = "no agents connected yet" (read returns empty)
    - Written atomically via tmp file + rename
```

```yaml
Annotations: |
  The `convention` practice is used for:
  - Working with the codebase
  - Organizing the REPL development cycle
  - Debugging and testing
  - Organizing the test infrastructure
  - Understanding the general principles and rules of development and testing in the project

  The registry at ~/.goga/connect.yml is the single source of truth for connected
  agents, their per-agent force_overwrite, and the custom-skill source directories;
  it has exactly one writer and is consumed read-only by activation re-sync.

  Use `requests` library for HTTP requests (DSL spec download).
  Use `beautiful_yaml` practice for writing ~/.goga/connect.yml.
  Use `connect_yml_schema` practice for the registry's structure and semantics.
  Use shutil for centralized file copying into ~/.goga/.
  Use os.symlink / pathlib.Path.symlink_to for creating agent-side symlinks into ~/.goga/.
  Read and parse ~/.goga/connect.yml as YAML during registry re-sync and agent-list resolution.
  Route all output through sys.stderr (click is not used).
```

**New body declaration (routine `connect`):**

```yaml
"connect(agents: list[str] | None = None, force_overwrite: bool = False, skills: list[Path] | None = None) -> exit_code:int":
  location: connect.py
  annotations: |
    Install goga skills, commands, and pipelines centrally into ~/.goga/, create symlinks
    from each agent directory into ~/.goga/, install pipeline files into ~/.goga/pipelines/,
    and persist a per-agent connection record plus the custom-skill source list in
    ~/.goga/connect.yml.

    `agents`: target AI agents. Supported: claude, codex, cursor, opencode, qwen.
      Omitted or empty — re-apply the connection to every agent recorded in
      ~/.goga/connect.yml, each with its own recorded force_overwrite.
    `force_overwrite`: allow overwriting existing skills. Defaults to False. Persisted
      per-agent in connect.yml. With no agents passed it overrides the recorded values
      of all re-connected agents for the run and updates their registry entries.
    `skills`: source directories with custom skills. Omitted or empty — the recorded
      source list in connect.yml is left untouched. Non-empty — the list replaces the
      recorded one; each path is resolved to absolute against the caller's current
      working directory and must exist and be a directory.
    `exit_code`: return code (0 success, 1 error)

    Algorithm:
    1. Resolve the agent set and the effective force values (no filesystem mutation):
       1.1. `agents` non-empty — the explicit list; the passed `force_overwrite` applies
          to every listed agent
       1.2. `agents` omitted or empty (no-agents mode):
          - Read the registry ~/.goga/connect.yml per `connect_yml_schema`
          - Missing file or empty agents map — emit a hint to pass an agent explicitly
            to sys.stderr and exit with code 1; no filesystem mutation happens
          - Otherwise the recorded agents form the list, each with its own recorded
            force_overwrite
          - A passed force_overwrite=True overrides every recorded value for this run
            and the registry entries of all re-connected agents are updated to True
    2. Validate `skills` (still before any filesystem mutation):
       2.1. Omitted or empty — the effective source list is the one recorded in the registry
       2.2. Non-empty — resolve every path against the caller's current working directory;
          a path that does not exist or is not a directory is a clean error naming the
          path, exit code 1, nothing installed
    3. No-agents mode execution:
       3.1. Emit the re-sync banner "Re-syncing <N> registered agent(s): <list>" to
          sys.stderr, of the same form as `resync_registered_agents`
       3.2. When `skills` was passed: record the resolved absolute source list in the
          registry (replace) before the loop, so each per-agent application reads it back
       3.3. For each recorded agent, apply the connection flow of steps 4-8 to that
          single agent with that agent's effective force_overwrite; continue after a
          per-agent failure and remember the first non-zero result
       3.4. Return 0 when every agent re-applied, otherwise the first non-zero result
    4. Resolve ~/.goga/ as the central installation root; create it if missing.
       The explicit-agents execution proceeds through steps 4-9 once with the full list;
       the no-agents loop of step 3.3 applies them per recorded agent
    5. Install central assets into ~/.goga/{skills,commands,pipelines}:
       5.1. Purge existing ~/.goga/skills/goga-*, ~/.goga/commands/goga (if present)
       5.2. Copy goga/assets/commands/* → ~/.goga/commands/ (only used by agents that
          consume commands — claude, opencode, qwen)
       5.3. Copy goga/assets/skills/* → ~/.goga/skills/
       5.4. Fetch the DSL specification:
          - URL: https://raw.githubusercontent.com/qarium/codemanifest/refs/heads/0.0.x/specs/en.md
          - HTTP GET via `requests`
          - Write response to ~/.goga/skills/goga-cell/dsl.md
          - On network failure, exit with code 1
       5.5. Install skills from goga_tool_* packages:
          - Discover via importlib.metadata.packages_distributions()
          - For each goga_tool_<tool_name>: validate <package>/skills/<tool_name>/SKILL.md
            exists; copy <package>/skills/* into ~/.goga/skills/ with goga-tool- prefix
          - Conflict resolution: skip-with-warning when force_overwrite=False, overwrite when True
       5.6. Install custom skills from the effective source list:
          - For each source directory: when it no longer exists, emit a warning to
            sys.stderr, contribute no skills, leave the exit code and the registry
            record unchanged
          - Each immediate subdirectory containing SKILL.md is one skill, installed
            centrally as ~/.goga/skills/goga-<dirname>; a name already starting with
            goga- is not double-prefixed
          - An immediate subdirectory without SKILL.md is skipped with a warning; a
            source directory containing no valid skills at all is likewise warning-only
          - Conflict resolution: a name collision with an internal, tool, or other
            custom skill is skipped with a warning unless force_overwrite is in effect,
            in which case the existing skill is overwritten
    6. For each agent in the resolved list:
       6.1. Emit a diagnostic line "Connecting agent: <name>" to sys.stderr so the user
          can tell which agent is being processed (used by direct connect and the
          re-apply loops)
       6.2. Resolve the agent's target directory:
          - claude → ~/.claude/
          - codex → ~/.codex/
          - cursor → ~/.cursor/
          - opencode → ~/.config/opencode/
          - qwen → ~/.qwen/
       6.3. Pattern-matching purge of stale installations at symlink targets:
          - Scan ~/.<agent>/skills/ for entries matching goga-* naming pattern
            (both real directories AND stale symlinks); delete all matches
          - For claude, opencode, and qwen: also scan and delete ~/.<agent>/commands/goga
            if it exists as a real directory or stale symlink
       6.4. Create symlinks (after purge in 6.3, targets are clean):
          - For each ~/.goga/skills/goga-* entry (internal, tool, and custom alike):
            create symlink ~/.<agent>/skills/<basename> → ~/.goga/skills/<basename>
          - For claude, opencode, and qwen: also create ~/.<agent>/commands/goga → ~/.goga/commands
       6.5. On symlink creation failure (existing real dir not purged, Windows privilege
          error): emit clear message to stderr, do not corrupt existing state, continue
          with other agents
    7. Install pipelines by calling `install_pipelines` with target ~/.goga/pipelines/
       and force_overwrite propagated (executed once after all agents; pipelines are shared)
    8. Update ~/.goga/connect.yml registry via the `beautiful_yaml` and `connect_yml_schema`
       practices:
       8.1. Read existing connect.yml if present; otherwise start with empty dict
       8.2. For each agent in the resolved list: set/replace entry
          {<agent>: {force_overwrite: <effective value>}}
       8.3. Preserve entries for agents not in the current call
       8.4. When `skills` was passed (non-empty): set skill_sources to the resolved
          absolute paths, replacing the recorded list; otherwise leave skill_sources untouched
       8.5. Write atomically (tmp file + rename)
    9. Return 0 if all agents processed and install_pipelines succeeded; otherwise 1
       (the exit_code of `install_pipelines` MUST be propagated: if install_pipelines
       returns 1, connect returns 1)

    Requirements:
    - Perform the complete validation of steps 1 and 2 before any filesystem mutation
      (no central purge, no skill installation) on every code path, including combined
      `skills` usage
    - Fully recreate central goga directories at step 5.1 (delete + copy)
    - Create symlinks at step 6.4 (not copies); purging at 6.3 is mandatory
    - Pattern-matching purge principle: before creating symlinks, scan each
      ~/.<agent>/skills/ for entries matching the goga-* naming pattern (both real
      directories AND stale symlinks) and delete all matches; for claude, opencode, and
      qwen, also match ~/.<agent>/commands/goga. This guarantees idempotent re-creation
      of symlinks without leftover state
    - Detect existing real directories at symlink targets and refuse to overwrite without purge
    - Do not modify content belonging to other extensions
    - Do not touch CLAUDE.md, settings.json, README.md in the target agent directories
    - Download dsl.md from the external repository on every central install
    - Use importlib.metadata from the standard library
    - Abort with code 1 if dsl.md download fails
    - Derive tool skill names as goga-tool-<skill_dir_name>
    - Skip any tool package that lacks an entry-point skill entirely
    - Derive custom skill names as goga-<skill_dir_name>, never double-prefixing an
      existing goga- prefix
    - Agents receive custom skills through the same goga-* symlink mechanism as internal
      and tool skills
    - Recreate ~/.goga/pipelines/ on every run via install_pipelines (delete + copy)
    - Propagate the effective `force_overwrite` to `install_pipelines` at step 7
    - Propagate `install_pipelines` exit_code into the final return value
    - Persist per-agent force_overwrite and the custom-skill source list in connect.yml
      via the `connect_yml_schema` practice (format: agents dict + skill_sources list
      of absolute paths)
    - Resolve relative `skills` paths against the caller's current working directory
      at invocation time
    - In no-agents mode, re-apply each agent with its own effective force_overwrite;
      a passed force_overwrite=True overrides every recorded value and updates the
      registry entries
    - A custom-skill source directory that has disappeared is warning-only: no skills,
      no exit-code effect, and the registry record stays unchanged

    Constraints:
    - Do not install pipelines into project-level .goga/pipelines/ (that directory is user-owned)
    - Do not write ~/.goga/connect.yml from outside this cell — `connect` is the single
      writer; the install and upgrade commands consume it read-only through
      `resync_registered_agents`
    - Do not clear the recorded skill_sources implicitly — an empty replacement is not
      representable; removing a source means passing a replacement `skills` set, and the
      next run's central purge cleans up the leftovers
    - Windows symlink privilege limitations are documented as a known constraint;
      OSError from symlink_to MUST be caught and reported (do not crash)
```

**New footer:**

```yaml
Author: Goga
CreatedAt: 28/06/26

Description: |
  Manifest describing the centralized goga skill/command/pipeline installation logic:
  assets are installed once into ~/.goga/, agents receive symlinks into ~/.goga/,
  and a per-agent connection registry is maintained at ~/.goga/connect.yml together
  with the recorded custom-skill source directories. Provides the shared re-sync
  that re-applies activation to every registered agent after a package change.
```

#### `.usages/` files

**File:** `goga/connect/.usages/connect-usage.md` — UPDATE (full new content):

```md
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
```

**File:** `goga/connect/.usages/resync-agents.md` — UPDATE (minor). Two insertions;
everything else is carried verbatim:

1. **Overview** — append after the first paragraph:
   > Custom-skill sources recorded in the registry are reinstalled as part of each
   > re-applied connection, so the centrally installed skills track both the installed
   > packages and the recorded sources.
2. **Side Effects** — insert as the first bullet:
   > - Reinstalls custom skills from the `skill_sources` recorded in the registry —
   >   the central `goga-*` purge on each pass is compensated by the reinstall.

### Cell 2: `goga/commands/connect` — MODIFIED

#### CODEMANIFEST diff (`goga/commands/connect/CODEMANIFEST`)

Change list:

1. **Header — `Imports`, `Usages`: UNCHANGED** (existing `connect AS connect_logic`
   edge, `click`, `convention`). **Global `Annotations`: REPLACE** — align the base
   bullet list verbatim with the project config; cell-specific sentences preserved
   (full new block below).
2. **Body — routine `connect`: RENAME the declaration key** from
   `"connect(agents: tuple[str, ...], force_overwrite: bool = False)"` to the new
   signature and **REPLACE its `annotations` block** with the full new text below.
   `location` stays `connect.py`.
3. **Footer: UNCHANGED.**

**New header block:**

```yaml
Annotations: |
  The `convention` practice is used for:
  - Working with the codebase
  - Organizing the REPL development cycle
  - Debugging and testing
  - Organizing the test infrastructure
  - Understanding the general principles and rules of development and testing in the project

  Use the `click` practice to create the command.
  The command delegates business logic through `connect_logic`.
```

**New body declaration (routine `connect`):**

```yaml
"connect(agents: tuple[str, ...], force_overwrite: bool = False, skills: tuple[Path, ...])":
  location: connect.py
  annotations: |
    CLI wrapper for the connect command. Delegates business logic to `connect_logic`.

    `agents`: target AI agents (optional positional argument, zero or more).
      Supported: claude, codex, cursor, opencode, qwen. Omitted — the business
      logic re-applies the connection to every agent registered in
      ~/.goga/connect.yml, each with its persisted force_overwrite.
    `force_overwrite`: allow overwriting existing skills. With no agents passed
      it overrides the persisted values of all registered agents for the run.
    `skills`: custom-skill source directories, one directory per repeated
      --skills occurrence. Omitted — the recorded source list is left untouched.

    CLI arguments:
    - agents: zero or more AI agents (positional, optional)
    - --skills <dir>: custom-skill source directory (repeatable; the passed set
      replaces the recorded source list; no existence validation on the CLI
      side — the business logic owns validation and the exit-code contract)
    - --force-overwrite: overwrite existing skills when installing from tool
      packages and custom-skill sources

    Algorithm:
    1. Convert `agents` to None when the tuple is empty, otherwise to a list
    2. Convert `skills` to None when the tuple is empty, otherwise to a list of Path
    3. Call `connect_logic` with the converted `agents`, `force_overwrite`, and `skills`
    4. Propagate the returned exit_code

    Requirements:
    - Keep the command a thin wrapper: parsing, conversion, delegation, exit-code
      propagation — no validation or business logic on the CLI side
    - Collect --skills via a repeatable option; an absent option yields an empty
      tuple, which delegates as None (the recorded source list stays untouched)
    - Render the command docstring as the --help text per the `convention` practice
      (concise summary line; no Args/Returns/Raises sections)

    Constraints:
    - Do not validate --skills paths on the CLI side (no click.Path existence
      checks) — a usage error would exit with click's code 2 and break the
      domain's exit-code contract
    - Do not read or write ~/.goga/connect.yml from the command layer
```

#### `.usages/` files

**File:** `goga/commands/connect/.usages/connect.md` — UPDATE (full new content):

```md
# CLI Command: connect

## Purpose

CLI wrapper for the connect command. Parses click arguments and delegates business logic to `goga/connect`.

## Syntax

```
goga connect [<agent> ...] [--skills <dir>]... [--force-overwrite]
```

## Arguments

| Argument | Type | Required | Description |
|----------|------|----------|-------------|
| `agents` | tuple[str, ...] | No | Zero or more target AI agents. Omitted — re-apply the connection to every agent registered in `~/.goga/connect.yml` |

## Options

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| `--skills` | repeatable, directory path | () | Custom-skill source directory. Each occurrence takes one directory; the passed set replaces the recorded source list in `~/.goga/connect.yml` |
| `--force-overwrite` | flag | False | Overwrite existing skills when installing from tool packages and custom sources. With no agents it overrides the persisted values of all registered agents |

## Exit code

- 0 — success
- 1 — error: no registered agents when none were passed, invalid `--skills` path (missing or not a directory), unsupported agent, download failure, pipeline installation failure

## Examples

```bash
goga connect claude
goga connect codex
goga connect claude codex cursor opencode qwen
goga connect claude --force-overwrite
# Re-apply the connection to every registered agent (prints the re-sync banner)
goga connect
# Register custom-skill sources (replace semantics) and connect
goga connect claude --skills ~/my-skills --skills ~/team-skills
# Re-apply registered agents and override their persisted force_overwrite
goga connect --force-overwrite
```

## Notes

- A missing or empty registry with no agents passed prints a hint to pass an
  agent explicitly and exits 1 — nothing is installed or purged.
- `--skills` paths are validated by the business logic before any filesystem
  mutation; a relative path is resolved against the current working directory.
```

## Dependency Map

```
                          ┌──────────────────────────────┐
                          │  goga/connect   (LEAF)       │
                          │  connect          [modify]   │
                          │  install_pipelines [—]        │
                          │  resync_reg_agents [—]        │
                          └──────────┬───────────────────┘
              connect AS connect_logic │ resync_registered_agents (+resync-agents)
         ┌────────────────────────────┼────────────────────────────┐
         ▼                            ▼                            ▼
┌─────────────────────┐   ┌─────────────────────┐    ┌─────────────────────┐
│ goga/commands/      │   │ goga/commands/      │    │ goga/commands/      │
│ connect   [modify]  │   │ install   [—]       │    │ upgrade   [—]       │
└──────────┬──────────┘   └─────────────────────┘    └─────────────────────┘
           │ re-export (unchanged)
           ▼
   goga/commands ──► goga (root facade)      [both unchanged]
```

Arrows read "consumer imports supplier". The direction is strictly one-way; no new
edges are introduced; no cycles exist.

## Verification Checklist

After implementing each artifact:

- [ ] `goga lint` over both cells reports no violations (DSL keys exact-casing,
      Header/Body/Footer separated by `---`, `location` is a same-level file with
      extension).
- [ ] `goga schema goga/connect goga/commands/connect` shows the new `connect`
      signature on both cells; `connect_yml_schema` renders `skill_sources`.
- [ ] All backtick references in annotations resolve inside each CODEMANIFEST
      context; every connected practice (`convention`, `requests`, `beautiful_yaml`,
      `connect_yml_schema`, `click`) is referenced in at least one annotation.
- [ ] No "X from Imports" phrasing and no comparative references to previous
      functionality appear in any annotation.
- [ ] `.usages/` files are self-contained (no cross-practice references), names in
      examples match the declared signatures, and each file covers one functional
      domain.
- [ ] Implementation keeps `install_pipelines` and `resync_registered_agents`
      contracts untouched; `goga/commands/install` and `goga/commands/upgrade`
      require no changes.
- [ ] Mirror tests cover the behavioral rules: no-agents re-apply with banner;
      empty registry without agents exits 1 with no filesystem mutation; force
      override updates registry entries; `goga-<dirname>` without double prefix;
      absolute-path persistence with replace semantics; reinstall on every run via
      `goga-*` symlinks; conflict skip/overwrite; invalid path exits 1 with nothing
      installed; warning-only cases; disappeared source warning. Filesystem I/O via
      `tmp_path`; CLI tested via `CliRunner` per the `convention` practice.
- [ ] Exit-code contract: `--skills` validation errors surface as exit code 1
      (no click-side usage validation that would exit 2).
- [ ] Acceptance criteria 1-12 of the task file are each covered by at least one
      designed behavior or test requirement (mapping in the CELL_ASSEMBLY_REPORT).
