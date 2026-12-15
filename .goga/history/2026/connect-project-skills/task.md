# `goga connect` without agents and custom skills from `--skills` directories

## Current State

- The `goga connect` CLI requires one or more agents as a positional argument; the
  business logic `connect(agents, force_overwrite)` in the `goga/connect` cell exits
  with code 1 when the agent list is empty.
- Only internal skills (`goga/assets/skills/*`) and tool skills from `goga_tool_*`
  packages are installed centrally; every run fully purges `~/.goga/skills/goga-*`
  and reinstalls them (idempotent purge-and-recreate).
- The registry `~/.goga/connect.yml` stores only the `agents` map with per-agent
  `force_overwrite`; `connect` is its single writer.
- `resync_registered_agents` treats a missing or empty registry as a silent no-op
  (exit 0).
- There is no way to install user-supplied skills: anything not originating from
  internal or tool sources is wiped by the purge on the next run.

## Description

Make the agent list of `goga connect` optional and add a `--skills <dir>` option
that installs **custom skills** (the agreed term for user-supplied skills — not
"project" skills, since the directory is not tied to a project) into the central
`~/.goga/skills/` under the `goga-` prefix, with source directories persisted in
the registry so they survive the full `goga-*` purge that every connect/re-sync
run performs. A call without agents re-applies the connection to every agent
registered in `~/.goga/connect.yml`, each with its persisted `force_overwrite`.

Behavioral rules (from the ADR — the authoritative decision record):

1. **Agents optional.** No agents passed → re-apply `connect` to every agent
   recorded in `~/.goga/connect.yml`, each with its persisted `force_overwrite`,
   printing the same `Re-syncing <N> registered agent(s)` banner as
   `resync_registered_agents`.
2. **Nothing to connect is an error.** Registry file missing or containing no
   agents when no agents were passed → the command fails with exit code 1 and a
   hint to pass an agent explicitly. Validation happens before any filesystem
   mutation (including `--skills` installation).
3. **`--force-overwrite` in no-agents mode** overrides the persisted values for
   the run and updates the registry entries of all re-connected agents; without
   the flag each agent keeps its own persisted value.
4. **Custom skills layout.** Each immediate subdirectory of a `--skills`
   directory that contains `SKILL.md` is one skill; it is installed centrally as
   `~/.goga/skills/goga-<dirname>`. A name already starting with `goga-` is not
   double-prefixed. Agents receive the skills through the existing `goga-*`
   symlink mechanism — no separate activation path.
5. **Sources are persisted.** Absolute paths of the `--skills` directories are
   recorded in `~/.goga/connect.yml` (relative paths resolved against the
   caller's cwd at invocation time). Every subsequent connect/re-sync reinstalls
   the custom skills from these sources.
6. **Multiple occurrences, replace semantics.** `--skills p1 --skills p2` is
   allowed; the passed set replaces the recorded source list. When the option is
   absent the list is left untouched.
7. **Conflicts resolve like tool skills.** A name collision with an internal,
   tool, or other custom skill is skipped with a warning unless
   `--force-overwrite` is set, in which case the existing skill is overwritten.
8. **Validation strictness.** A `--skills` path that does not exist or is not a
   directory is a hard error (exit code 1, nothing installed). A subdirectory
   without `SKILL.md` is skipped with a warning; a source directory containing no
   valid skills at all is likewise warning-only and does not affect the exit
   code.
9. **Disappeared source.** A persisted source directory that no longer exists at
   re-sync time produces a warning on stderr, contributes no skills, does not
   affect the exit code, and remains recorded in the registry.
10. **Registry stays `connect.yml`.** The canonical file is
    `~/.goga/connect.yml`, and `connect` remains its single writer.

## Scope

**In scope:**
- `connect` business logic in the `goga/connect` cell: optional `agents`,
  new `skills` source parameter, custom-skill discovery and central installation,
  registry schema extension (agents map + skill-source list)
- `goga connect` CLI in the `goga/commands/connect` cell: optional positional
  `agents`, repeatable `--skills` option, `--force-overwrite` pass-through in the
  no-agents mode
- Re-sync path reinstalls custom skills from persisted sources (flows through
  the existing re-apply loop)
- Mirror tests for both modules (filesystem I/O via `tmp_path`)

**Out of scope:**
- An explicit "clear sources" mechanism
- Renaming the registry to `connect.yaml`
- A separate activation path for custom skills (the existing `goga-*` symlink
  mechanism is used as-is)
- Changing the purge semantics or the idempotent recreation guarantee
- UI changes beyond the CLI flags listed above
- Changes to the DSL-spec download path or `install_pipelines`

## Acceptance Criteria

- `goga connect` with no agents re-applies the connection to every agent
  registered in `~/.goga/connect.yml`, each with its persisted
  `force_overwrite`, and prints the `Re-syncing <N> registered agent(s)` banner.
- `goga connect` with no agents and a missing or empty registry exits with code
  1, prints a hint to pass an agent explicitly, and performs no filesystem
  mutation (no central purge, no `--skills` installation).
- `--force-overwrite` with no agents overrides the persisted values for the run
  and updates the registry entries of all re-connected agents; without the flag
  each agent keeps its own persisted value.
- Each immediate subdirectory of a `--skills` directory containing `SKILL.md` is
  installed centrally as `~/.goga/skills/goga-<dirname>`, without double
  prefixing an existing `goga-` prefix.
- Source directories are persisted as absolute paths in `~/.goga/connect.yml`
  (a relative `--skills` path is resolved against the caller's cwd at
  invocation time); passing multiple `--skills` values replaces the recorded
  list; omitting the option leaves the list untouched.
- Every subsequent connect/re-sync reinstalls the custom skills from the
  persisted sources; agents receive them via the existing `goga-*` symlinks.
- A name collision with an internal, tool, or other custom skill is
  skipped-with-warning without `--force-overwrite` and overwritten with it.
- A nonexistent or non-directory `--skills` path exits 1 with nothing installed;
  a subdirectory without `SKILL.md` and a source directory with no valid skills
  are warning-only and do not affect the exit code.
- A persisted source directory that disappeared produces a stderr warning,
  contributes no skills, leaves the exit code and the registry record unchanged.
- The registry file remains `~/.goga/connect.yml` with `connect` as its single
  writer; `install`/`upgrade` keep consuming it read-only.
- Existing behavior with explicit agents is unchanged apart from the registry
  gaining the skill-source list.
- Tests mirror the source structure, cover the rules above (unit + edge cases),
  and lint passes.

## Stack

- **Frameworks:** none (CLI built with click)
- **Libraries:** click (CLI decorators — optional positional argument,
  repeatable `--skills` option via `multiple=True`, `--force-overwrite` flag);
  PyYAML (read/atomic write of `~/.goga/connect.yml` per the `beautiful_yaml`
  practice); requests (DSL-spec download — unaffected by this task)
- **Infrastructure:** none (local filesystem only: `~/.goga/` and agent
  directories)
- **Standard library:** `pathlib`, `shutil`, `os` (symlinks),
  `importlib.metadata`
- **Testing:** pytest, ruff, pytest-cov per the project conventions

## External Dependencies

| Component    | Usage file                          | Status  |
|--------------|-------------------------------------|---------|
| click        | `.goga/usages/cooks/click.md`       | existing |
| beautiful_yaml (PyYAML) | `.goga/usages/cooks/beautiful_yaml.md` | existing |
| requests     | `.goga/usages/cooks/requests.md`    | existing (unaffected) |
| conventions  | `.goga/usages/conventions.md`       | existing (base) |

No new external dependencies. All required usage patterns (repeatable click
options, YAML writing, project conventions) are already covered by existing
usage files — nothing to create or update in `.goga/usages/cooks/`.

Synced usage files are managed by `goga usages sync` — reference them read-only, never create or update them in the task.

## Risks and Constraints

- The registry schema grows beyond the `agents` map (a list of skill-source
  directories); the exact key layout is left to the design stage.
- A custom skill whose directory is named `tool-<x>` lands in the `goga-tool-*`
  namespace; this is accepted and handled by the ordinary conflict rules.
- Purge semantics stay unchanged to preserve the idempotent recreation
  guarantee: removing a custom skill means removing its source from the recorded
  list (by running `connect` with a replacement `--skills` set) — the next run's
  central purge cleans up the leftovers.
- Validation ordering (registry check before any filesystem mutation) must hold
  on every code path, including combined `--skills` usage.
- Windows symlink privilege limitations remain a documented known constraint.
- Test filesystem I/O must use the `tmp_path` fixture exclusively.

## Scope Estimate

Single task; no decomposition. No additional topics created.

## Existing Architecture

Affected cells:
- `goga/connect` — the `connect` routine's contract changes (optional `agents`,
  new skill-source parameter); the registry schema (`connect_yml_schema`
  practice, inline usage) is extended with the persisted source list; custom
  skills install into the central `~/.goga/skills/` next to internal and tool
  skills; the re-sync loop reinstalls them from persisted sources.
- `goga/commands/connect` — the CLI wrapper makes the positional `agents`
  optional, adds the repeatable `--skills` option and the `--force-overwrite`
  pass-through, and delegates to the business logic as before.

Integration requirements: `connect` remains the single writer of
`~/.goga/connect.yml`; `install`/`upgrade` consume it read-only through
`resync_registered_agents`; agents receive skills exclusively through the
existing `goga-*` symlink mechanism; `install_pipelines` semantics are
untouched.

## Notes

- Term fixed as **custom skills** — the user rejected "project skills" because
  the `--skills` directory is not tied to a project.
- The `connect.yaml` spelling in the original TODO note was informal; the
  canonical registry file is `~/.goga/connect.yml`.
- Sources are persisted as absolute paths; relative paths are resolved against
  the caller's cwd at invocation time.
- One-shot installation and "smarter purge" alternatives were rejected in the
  ADR (the first makes the feature unusable across re-syncs, the second breaks
  the idempotent recreation guarantee); append/merge source-list semantics were
  rejected in favor of replace.
- A silent no-op (exit 0) for an empty registry without agents was rejected for
  the direct CLI: an interactive user must be told there is nothing to connect
  to. `resync_registered_agents` keeps its own silent no-op behavior.
- The authoritative decision record is the ADR at
  `.goga/history/2026/connect-project-skills/adr.md`.
