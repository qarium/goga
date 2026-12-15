# `goga connect` without agents and custom skills from `--skills` directories

`goga connect` required one or more agents as positional arguments and installed
only internal and tool skills. We decided to make the agent list optional — a
call without agents re-applies the connection to every agent registered in
`~/.goga/connect.yml` — and to add a `--skills <dir>` option that installs
**custom skills** (the agreed term for user-supplied skills, deliberately not
"project" skills since the directory is not tied to a project) into the central
`~/.goga/skills/` under the `goga-` prefix, with their source directories
persisted in the registry so they survive the full `goga-*` purge that every
connect/re-sync run performs.

## Decisions

1. **Agents optional.** `goga connect` with no agents re-applies `connect` to
   every agent recorded in `~/.goga/connect.yml`, each with its persisted
   `force_overwrite`, printing the same `Re-syncing <N> registered agent(s)`
   banner as `resync_registered_agents`.
2. **Nothing to connect is an error.** If the registry file is missing or
   contains no agents when no agents were passed, the command fails with
   exit code 1 and a hint to pass an agent explicitly. Validation happens
   before any filesystem mutation (including `--skills` installation).
3. **`--force-overwrite` in no-agents mode** overrides the persisted values for
   the run and updates the registry entries of all re-connected agents; without
   the flag each agent keeps its own persisted value.
4. **Custom skills layout.** Each immediate subdirectory of a `--skills`
   directory that contains `SKILL.md` is one skill; it is installed centrally
   as `~/.goga/skills/goga-<dirname>`. A name already starting with `goga-` is
   not double-prefixed. Agents receive the skills through the existing
   `goga-*` symlink mechanism — no separate activation path.
5. **Sources are persisted.** The absolute paths of the `--skills` directories
   are recorded in `~/.goga/connect.yml` (relative paths are resolved against
   the caller's cwd at invocation time). Every subsequent `connect`/re-sync
   reinstalls the custom skills from these sources.
6. **Multiple occurrences, replace semantics.** `--skills p1 --skills p2` is
   allowed; the passed set replaces the recorded source list. When the option
   is absent the list is left untouched. An explicit "clear sources" mechanism
   is out of scope for this change.
7. **Conflicts resolve like tool skills.** A name collision with an internal,
   tool, or other custom skill is skipped with a warning unless
   `--force-overwrite` is set, in which case the existing skill is overwritten.
8. **Validation strictness.** A `--skills` path that does not exist or is not a
   directory is a hard error (exit code 1, nothing installed). A subdirectory
   without `SKILL.md` is skipped with a warning; a source directory containing
   no valid skills at all is likewise warning-only and does not affect the
   exit code.
9. **Disappeared source.** A persisted source directory that no longer exists
   at re-sync time produces a warning on stderr, contributes no skills, does
   not affect the exit code, and remains recorded in the registry.
10. **Registry stays `connect.yml`.** The `.yaml` spelling from the original
    TODO note was informal; the canonical file is `~/.goga/connect.yml`, and
    `connect` remains its single writer.

## Considered options

- *Custom-skill persistence*: one-shot installation (skills vanish on the next
  purge) and "smarter purge" that spares unknown `goga-*` entries were rejected
  — the first makes the feature unusable across re-syncs, the second breaks the
  idempotent recreation guarantee that the purge provides.
- *Empty registry without agents*: a silent no-op (exit 0), as in
  `resync_registered_agents`, was rejected for the direct CLI: an interactive
  user must be told there is nothing to connect to.
- *Source list update*: append/merge semantics were rejected in favor of
  replace — the registry should reflect the last explicit `--skills` choice,
  which keeps behavior predictable.

## Consequences

- The registry schema grows beyond the `agents` map (a list of skill-source
  directories); the exact key layout is left to the design stage.
- A custom skill whose directory is named `tool-<x>` lands in the `goga-tool-*`
  namespace; this is accepted and handled by the ordinary conflict rules.
- Removing a custom skill means removing its source from the recorded list
  (by running `connect` with a replacement `--skills` set) — the next run's
  central purge takes care of the leftovers.
