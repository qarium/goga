# Design Document: `connect-project-skills`

Topic: `goga connect` without agents and custom skills from `--skills` directories.
Source of truth for the contract: the changed CODEMANIFEST files of cells `goga/connect`
and `goga/commands/connect` (working tree of branch `connect-project-skills`, base `2.1.x`).

---

## Contract Changes

### Changed CODEMANIFEST Files
- `goga/connect/CODEMANIFEST`: `connect_yml_schema` inline practice extended with the
  `skill_sources` registry key and its replace/persist semantics; global `Annotations`
  extended (registry is the source of truth for custom-skill sources; YAML is also read
  for agent-list resolution); the `connect` routine signature changed to
  `(agents: list[str] | None = None, force_overwrite: bool = False, skills: list[Path] | None = None) -> exit_code:int`
  with a rewritten behavioral contract (no-agents mode, skills validation, new 9-step
  algorithm, new requirements and constraints). `install_pipelines` and
  `resync_registered_agents` declarations unchanged. Footer description extended.
- `goga/commands/connect/CODEMANIFEST`: global `Annotations` reworded to the config-verbatim
  bullet list; the `connect` routine signature changed to
  `(agents: tuple[str, ...], force_overwrite: bool = False, skills: tuple[Path, ...])`
  with a rewritten thin-wrapper contract (optional positional agents, repeatable
  `--skills`, no CLI-side validation). Footer unchanged.

### New Entities
- None at the contract level. Implementation-level private helpers are introduced inside
  the existing `connect.py` files (see Algorithm Design): `_read_registry`,
  `_install_custom_skills`, and the extended `_write_connect_registry` /
  `_install_central`.

### Changed Entities
- `goga/connect` → `connect` (routine): `agents` becomes optional (None/empty → no-agents
  re-apply mode), new `skills` parameter (custom-skill source directories, replace
  semantics), new algorithm steps 1–3 (resolution/validation before mutation), 5.6
  (custom-skill installation), 8.4 (skill_sources persistence).
- `goga/commands/connect` → `connect` (routine): optional positional `agents`,
  repeatable `--skills` option, tuple→None/list conversions, exit-code propagation.

### Deleted Entities
- None.

### Usages and Annotations Changes
- `connect_yml_schema` (inline, `goga/connect`): `skill_sources` list added to the schema;
  replace-wholesale semantics; absolute paths recorded at invocation time; a disappeared
  source stays recorded and contributes no skills.
- Global `Annotations` (`goga/connect`): registry sentence covers custom-skill sources;
  YAML parsing also serves agent-list resolution.
- Global `Annotations` (`goga/commands/connect`): bullet list reworded to the
  `.goga/config.yml` verbatim form (cosmetic, no semantic change).
- Cell-level usage files rewritten by the upstream stage and verified consistent
  (see `.usages/` Update): `goga/connect/.usages/connect-usage.md`,
  `goga/connect/.usages/resync-agents.md`, `goga/commands/connect/.usages/connect.md`.

## Applied Fixes

### Fixed CODEMANIFEST Defects
- None. Static validation (Phase 3) found no DSL defects: `goga lint` reports 94 cells /
  0 errors; both manifests parse as exactly 3 YAML documents (header → body → footer);
  signatures carry no `)` inside parameter lists; `location: connect.py` is a same-level
  file with extension in both cells; every connected practice (`convention`, `requests`,
  `beautiful_yaml`, `connect_yml_schema`, `click`) is referenced in at least one
  annotation; every backtick reference in annotations resolves inside its document
  context (signature variables `agents`/`force_overwrite`/`skills`/`exit_code`, practices,
  same-file types `install_pipelines`/`resync_registered_agents`, imported alias
  `connect_logic`). The four consistency dimensions (Interface↔Type, Type↔Mutation — no
  mutations present, Interface↔Interface, Annotations↔Entity) all pass. No user approval
  step was required.

---

## Entity Interaction and Data Flow

### Interaction Diagram

```
                         goga/cli.py (app group)
                                |
                    goga/commands/connect (CLI wrapper)
                    connect(agents: tuple[str,...],
                            force_overwrite: bool,
                            skills: tuple[Path,...])     [click: optional nargs=-1,
                                                          --skills multiple, --force-overwrite]
                                |  agents -> None|list[str]
                                |  skills -> None|list[Path]
                                v
                    goga/connect (business logic)  <──── single writer of ~/.goga/connect.yml
                    connect(agents: list[str]|None,
                            force_overwrite: bool,
                            skills: list[Path]|None) -> int
                      |          |          |            |
                      |          |          |            +-- install_pipelines(pipelines_dir,
                      |          |          |                              force_overwrite) -> int
                      |          |          +-- ~/.goga/connect.yml  (read: agents + skill_sources;
                      |          |                                     atomic write: agents entries,
                      |          |                                     skill_sources replace)
                      |          +-- ~/.goga/skills/goga-*  (purge + internal copy + DSL download
                      |          |                            via requests + tool skills + custom skills)
                      +-- ~/.<agent>/  (pattern purge + symlinks into ~/.goga/)

                    goga/commands/install, goga/commands/upgrade
                                |  read-only
                                v
                    resync_registered_agents(goga_home) -> int
                      -- per recorded agent: connect(agents=[name],
                                                     force_overwrite=recorded)
                         (skills defaults to None -> recorded skill_sources reused)
```

### Data Flows

1. **Explicit connect with custom skills** (`goga connect claude --skills ~/my-skills`):
   CLI collects `agents=("claude",)`, `skills=(Path("~/my-skills"),)` → converts to
   `agents=["claude"]`, `skills=[Path(...)]` → business logic validates skills paths
   against cwd (exit 1 before any mutation on failure) → central install (internal →
   DSL → tool → custom skills) → agent symlinks → pipelines → registry write:
   `agents.claude.force_overwrite` set, `skill_sources` replaced with resolved absolute
   paths → exit code propagated via `ctx.exit`.

2. **No-agents re-apply** (`goga connect`): CLI converts empty tuple → `agents=None` →
   business logic reads `~/.goga/connect.yml`; missing file or empty `agents` map →
   hint + exit 1, zero filesystem mutation; otherwise banner
   `Re-syncing <N> registered agent(s): <list>` → (when `--skills` passed) skill_sources
   pre-recorded (replace) → per recorded agent, recursive explicit-mode application with
   that agent's effective force (`force_overwrite=True` passed overrides) → first
   non-zero result aggregated, else 0.

3. **Post-package-change re-sync** (`goga install` / `goga upgrade` →
   `resync_registered_agents(goga_home)`): unchanged loop calls
   `connect(agents=[name], force_overwrite=recorded)` per agent under a `$HOME` override;
   each call resolves its effective source list from the recorded `skill_sources`
   (`skills=None`) and thereby reinstalls custom skills after the central purge.

### Entity Dependencies
- `goga/commands/connect` → `goga/connect` (imports `connect AS connect_logic`; no
  imported usages).
- `goga/commands/install`, `goga/commands/upgrade` → `goga/connect` (import
  `resync_registered_agents` + usage `resync-agents`) — unaffected by this change
  (additive signature default keeps their calls valid).
- `goga/connect` → `install_pipelines` (same cell), `requests` / `yaml` / `shutil` /
  `pathlib` / `importlib.metadata` (stdlib + third-party, per practices).
- Implementation order: `goga/connect/connect.py` first (leaf), then
  `goga/commands/connect/connect.py`, then tests.

---

## Code Stack Trace

### Trace: `connect` (business logic, `goga/connect/connect.py`) — explicit-agents path

#### Chain
1. **Input**: caller invokes `connect(agents=["claude"], force_overwrite=False, skills=[Path("my-skills")])`
   (or `skills=None`). `agents` non-empty → explicit mode (Algorithm step 1.1).
2. **Step — pre-flight validation** (`_validate_agents` successor logic, before
   `goga_home.mkdir`): each agent name resolved through `AGENT_DIRS`
   (`_resolve_target_dir`); unknown name → `Error: unsupported agent '<name>'` →
   return 1.
   → checkpoint: no filesystem mutation yet; matches Requirement "validation of steps 1
   and 2 before any filesystem mutation". **passed**
3. **Step — skills resolution** (step 2): `skills` None/empty → effective update is
   `None` (leave recorded); effective install list = recorded `skill_sources` read from
   `~/.goga/connect.yml` via `_read_registry` (missing file → empty list). Non-empty →
   each path `p.resolve()` (anchors at the caller's cwd, normalizes `..`/symlinks);
   `not resolved.is_dir()` → `Error: --skills source not found or not a directory: <p>`
   → return 1, nothing installed.
   → checkpoint: types `list[Path]` absolute; validation precedes `goga_home.mkdir`.
   **passed**
4. **Step — source + central root** (step 4): source dir `_get_source_dir().is_dir()`
   checked (`Error: agent resources not found at <path>` → return 1); then
   `goga_home = Path.home() / ".goga"`; `mkdir(parents=True, exist_ok=True)`.
   → checkpoint: the source check still precedes every filesystem mutation (mkdir,
   purge) — validation-before-mutation holds on this path too. **passed**
5. **Step — central install** (`_install_central(goga_home, source, force_overwrite,
   skill_sources=effective)`, step 5): purge `~/.goga/skills/goga-*` +
   `~/.goga/commands/goga` (5.1) → copy `goga/assets/commands/*` (5.2) → copy each
   `goga/assets/skills/*` (5.3) → `_download_dsl_spec` via `requests.get(DSL_SPEC_URL,
   timeout=30)`, `raise_for_status()`, write bytes to `skills/goga-cell/dsl.md`;
   network failure → `OSError` → caught in `connect` → return 1 (5.4) →
   `_install_tool_skills` (5.5) → `_install_custom_skills(goga_home, skill_sources,
   force_overwrite)` (5.6, new — see Algorithm Design). Returns `(commands, skills)`
   with custom skill names merged into `skills`.
   → checkpoint: dest naming `goga-<dirname>` never double-prefixes (D8 below);
   conflict semantics identical to tool skills. **passed**
6. **Step — per-agent activation** (step 6): for each agent: `Connecting agent: <name>`
   to stderr (6.1) → `_resolve_target_dir` (6.2) → `_create_agent_symlinks`: pattern
   purge of `goga-*` (dirs + stale symlinks) and `commands/goga` for
   claude/opencode/qwen (6.3) → symlink every central `goga-*` skill (internal, tool,
   custom alike — the purge+rescan makes custom skills flow through with no separate
   path) and `commands/goga` (6.4) → symlink `OSError` is caught and reported, loop
   continues (6.5).
   → checkpoint: custom skills require no activation changes — they are ordinary
   `~/.goga/skills/goga-*` entries. **passed**
7. **Step — pipelines** (step 7): `install_pipelines(goga_home / "pipelines",
   force_overwrite=force_overwrite)`; non-zero → return 1 (exit code propagated).
8. **Step — registry** (step 8, `_write_connect_registry(goga_home, agents,
   force_overwrite, skill_sources=update)`): read existing YAML or `{}` (8.1) → set
   `{agent: {"force_overwrite": force}}` per listed agent (8.2) → unlisted entries
   preserved (8.3) → `update is not None` → `registry["skill_sources"] = [str(p) for p
   in update]` (wholesale replace); else key untouched (8.4) → `yaml.dump(...,
   sort_keys=False, default_flow_style=False, allow_unicode=True, indent=2)` per
   `beautiful_yaml`, atomic tmp+`replace` (8.5).
   → checkpoint: schema matches `connect_yml_schema` (`agents` map + `skill_sources`
   list of absolute paths); `None` sentinel cleanly separates "replace" from "untouched"
   (an empty replacement is not representable, per Constraint). **passed**
9. **Output**: `_print_summary` (commands shown only when an agent consumes commands;
   skill count includes custom skills) → `return 0`.
   → checkpoint: return contract 0/1 preserved. **passed**

#### Checkpoint Summary
- Validation-before-mutation on every path (agents, source, skills): **passed**.
- Type flow CLI tuple → list/None → registry str paths: **passed**.
- Registry single-writer and atomicity: **passed**.
- Exit-code propagation from `install_pipelines`: **passed**.

### Trace: `connect` (business logic) — no-agents path

#### Chain
1. **Input**: `connect(agents=None)` or `connect(agents=[])` (CLI converts an empty
   positional tuple to `None`).
2. **Step — registry resolution** (step 1.2): `_read_registry(goga_home)` reads
   `~/.goga/connect.yml` (missing → `{}`); `agents_map = registry.get("agents")`;
   non-dict or empty → hint `Error: no agents are registered in ~/.goga/connect.yml —
   pass an agent explicitly (e.g. goga connect claude)` to stderr → return 1, **no
   filesystem mutation** (the check precedes `goga_home.mkdir`).
   → checkpoint: message names the remediation; behavior distinguishes the direct CLI
   (error) from `resync_registered_agents` (silent no-op), per the ADR. **passed**
3. **Step — recorded-name validation** (design decision D3): each recorded name checked
   against `AGENT_DIRS`; unsupported → `Error: unsupported agent '<name>' in
   connect.yml` → return 1 before mutation (symmetric with the explicit path; the
   contract's continue-after-failure in 3.3 governs runtime failures, not corrupt
   registry content).
4. **Step — skills resolution** (step 2): identical to the explicit path. Combined
   usage (no agents + invalid skills + missing registry): step 1.2 wins — the hint is
   emitted, exit 1 (contract orders agent resolution before skills validation).
   → checkpoint: deterministic ordering. **passed**
5. **Step — banner** (3.1): `Re-syncing <N> registered agent(s): <comma-joined names>`
   to stderr — byte-identical format to `resync_registered_agents`'s banner.
6. **Step — pre-record** (3.2): when `skills` was passed non-empty:
   `_write_connect_registry(goga_home, agents=[], force_overwrite=False,
   skill_sources=resolved)` — empty `agents` loop touches no agent entries, so ONLY
   `skill_sources` is replaced, atomically, before the loop.
   → checkpoint: contract's rationale "so each per-agent application reads it back" —
   the recursion below re-reads the registry with `skills=None` and picks the new list.
   **passed**
7. **Step — per-agent recursion** (3.3, decision D1): for each recorded agent:
   `rc = connect(agents=[name], force_overwrite=(True if force_overwrite else
   recorded_force))` — a full explicit-mode application (central install, symlinks,
   pipelines, per-agent registry write at 8.2 with the effective value). First non-zero
   remembered; loop continues.
   → checkpoint: recursion depth 1 (inner calls are explicit-mode); effective force rule
   "only a passed True overrides" (D2 — the CLI flag cannot express override-to-False);
   inner calls never print the banner (explicit mode), so exactly one banner per run.
   **passed**
8. **Output** (3.4): `return 0` when every agent re-applied, else the first non-zero.

#### Checkpoint Summary
- Banner form equality with `resync_registered_agents`: **passed**.
- Force override semantics: **passed**.
- Single pre-record, idempotent per-agent writes: **passed**.

### Trace: `connect` (CLI wrapper, `goga/commands/connect/connect.py`)

#### Chain
1. **Input**: `goga connect [agents...] [--skills <dir>]... [--force-overwrite]` —
   click parses `agents` (`nargs=-1`, `required=False` → `tuple[str, ...]`, possibly
   `()`), `skills` (`multiple=True`, `type=click.Path(path_type=Path)` →
   `tuple[Path, ...]`, possibly `()`), `force_overwrite` (flag, default `False`).
   → checkpoint: `click.Path(path_type=Path)` performs NO existence validation (no
   `exists=True`), so a bad path never triggers click's usage-error exit 2 — the
   domain's 0/1 exit-code contract is preserved (Constraint). **passed**
2. **Step — conversions** (Algorithm 1–2): `agents or None` → `list(agents)` when
   non-empty else `None`; `skills or None` → `list(skills)` when non-empty else `None`.
   → checkpoint: empty tuple → None (recorded sources untouched); types match
   `connect_logic`'s `list[str] | None` / `list[Path] | None`. **passed**
3. **Step — delegation** (Algorithm 3): `exit_code = connect_logic(agents=...,
   force_overwrite=force_overwrite, skills=...)`.
   → checkpoint: interface alignment with the imported routine's signature — parameter
   names and types match exactly. **passed**
4. **Output** (Algorithm 4): `ctx.exit(exit_code)` — process exit code 0/1.
   → checkpoint: no validation, no registry access in the command layer (Constraints).
   **passed**

#### Checkpoint Summary
- Thin-wrapper contract: **passed**.

### Trace: `resync_registered_agents` (compatibility re-trace)

#### Chain
1. **Input**: `resync_registered_agents(goga_home)` — contract unchanged.
2. **Step**: registry read (missing/empty → 0; malformed → non-zero) → banner →
   `$HOME` override → per-agent `connect(agents=[name], force_overwrite=recorded)`.
   → checkpoint: the call remains signature-compatible with the new `connect`
   (`skills` defaults to `None` → each call reads the recorded `skill_sources` and
   reinstalls custom skills after the central purge — acceptance criterion "re-sync
   reinstalls custom skills" flows through with zero changes to this routine). The
   existing exact-call-args tests (`mock.call(agents=["claude"], force_overwrite=False)`)
   stay valid. **passed**
3. **Output**: first non-zero per-agent result, else 0.

#### Checkpoint Summary
- Additive-signature compatibility: **passed**. No CODEMANIFEST defect surfaced.

---

## Algorithm Design

### `connect` (business routine) — `goga/connect/connect.py`

**Responsibility**: central installation of internal + tool + custom skills, agent-side
symlink activation, pipelines, and registry maintenance (single writer).

**Algorithm:**
```
connect(agents, force_overwrite=False, skills=None) -> int:
  1. plan = resolve invocation (no filesystem mutation):
     1.1. IF agents is non-empty:
          - validate every name via AGENT_DIRS; unknown -> stderr "unsupported agent" -> return 1
          - plan = [(name, force_overwrite) for name in agents]
     1.2. ELSE (no-agents mode):
          - registry = _read_registry(~/.goga)                # missing file -> {}
          - recorded = registry.get("agents") if dict else {}
          - IF recorded is empty:
              stderr "Error: no agents are registered in ~/.goga/connect.yml —
                      pass an agent explicitly (e.g. goga connect claude)"
              return 1                                        # nothing mutated
          - validate every recorded name via AGENT_DIRS; unknown ->
              stderr "unsupported agent '<name>' in connect.yml" -> return 1   (D3)
          - plan = [(name, True if force_overwrite else
                     (bool(entry.get("force_overwrite", False))
                      if isinstance(entry, dict) else False))
                    for name, entry in recorded.items()]       (D2)
  2. sources_update, effective_sources = resolve skills (still no mutation):
     2.1. IF skills is None or empty:
          - sources_update = None                             # leave recorded list
          - effective_sources = registry skill_sources (str paths -> Path), [] when absent
            (in no-agents mode the registry was read at 1.2; reuse that read)
     2.2. ELSE:
          - resolved = [p.resolve() for p in skills]          # anchor: caller's cwd (D6)
          - IF any resolved is not an existing directory:
              stderr "Error: --skills source not found or not a directory: <p>"
              return 1                                        # nothing installed
          - sources_update = resolved; effective_sources = resolved
  3. IF no-agents mode:
     3.1. stderr "Re-syncing <N> registered agent(s): <name1, name2, ...>"
     3.2. IF sources_update is not None:
          _write_connect_registry(home, agents=[], force_overwrite=False,
                                  skill_sources=sources_update)   # replace-only write (3.2)
     3.3. first = 0
          FOR (name, eff_force) IN plan:
              rc = connect(agents=[name], force_overwrite=eff_force)   # recursion, D1
              IF rc != 0 and first == 0: first = rc
     3.4. return first
  4. source = _get_source_dir(); IF not source.is_dir(): stderr, return 1
     goga_home = Path.home()/".goga"; goga_home.mkdir(parents=True, exist_ok=True)
  5. (commands, skills_names) = _install_central(goga_home, source, force_overwrite,
                                                 skill_sources=effective_sources)
     5.1-5.4 unchanged (purge goga-*, copy commands, copy skills, download dsl.md)
     5.5. _install_tool_skills unchanged
     5.6. skills_names += _install_custom_skills(goga_home, effective_sources,
                                                  force_overwrite)
  6. FOR (name, eff_force) IN plan:                           # explicit mode: plan built at 1.1
     6.1-6.5 unchanged (diagnostic line, target dir, pattern purge, symlinks,
          non-fatal symlink OSError)
  7. IF install_pipelines(goga_home/"pipelines", force_overwrite) != 0: return 1
  8. _write_connect_registry(goga_home, [name for name,_ in plan],
                             effective force per plan entry, skill_sources=sources_update)
     # explicit mode: single force value; 8.4 replace-or-untouched per sentinel
  9. _print_summary(...); return 0
```

**Errors:**
- Unsupported agent (explicit or recorded) → stderr message → exit 1, no mutation.
- Missing/empty registry in no-agents mode → hint → exit 1, no mutation.
- Invalid skills path → stderr message naming the path → exit 1, no mutation.
- Source assets missing / central install `OSError`/`shutil.Error` → stderr `Error:` → exit 1.
- DSL download failure (`requests` HTTPError/RequestException → `OSError`) → exit 1.
- `install_pipelines` non-zero → propagated as exit 1.

**Edge Cases:**
- `agents=[]` and `agents=None` are the same no-agents mode.
- No-agents + a non-dict registry entry or an entry missing `force_overwrite` →
  treated as False (mirror of `resync_registered_agents`' defensive guard).
- No-agents + `--skills` + missing registry → step 1.2 hint wins (deterministic order).
- No-agents + per-agent failure → skill_sources pre-record persists; loop continues;
  first non-zero returned (accepted by contract 3.2/3.3).
- Registry with only `skill_sources`, no agents → empty agents map → hint, exit 1.

### `_install_custom_skills` (new private helper) — `goga/connect/connect.py`

**Responsibility**: install custom skills from the effective source list into
`~/.goga/skills/` under the `goga-` prefix, mirroring `_install_tool_skills`.

**Algorithm:**
```
_install_custom_skills(goga_home, skill_sources, force_overwrite) -> list[str]:
  installed = []
  FOR source_str IN skill_sources:                            # recorded order preserved
    source = Path(source_str)
    1. IF not source.is_dir():
         stderr "Warning: skills source <source> no longer exists, skipping"
         continue                        # warning-only; exit code and registry untouched
    TRY:                                  # per-source guard, mirrors _install_tool_skills
      2. FOR entry IN sorted(source.iterdir()):               # deterministic order
           2.1. IF not entry.is_dir(): continue               # stray files ignored
           2.2. IF not (entry / "SKILL.md").is_file():
                  stderr "Warning: <entry> has no SKILL.md, skipping"
                  continue                                    # warning-only
           2.3. name = entry.name if entry.name.startswith("goga-") else "goga-" + entry.name
                dest = goga_home/"skills"/name
           2.4. IF dest.exists():
                  IF not force_overwrite:
                      stderr "Warning: skill <name> already exists, skipping"
                      continue                                # collision: internal/tool/custom
                  shutil.rmtree(dest)
           2.5. shutil.copytree(entry, dest); installed.append(name)
    EXCEPT (OSError, shutil.Error) AS e:
      stderr "Warning: failed to install skills from <source>: <e>"
      continue                    # remaining entries of the failed source are skipped
  RETURN installed
```

**Errors:** `OSError`/`shutil.Error` raised inside one source directory's loop →
warning to stderr naming the source, continue with the next source directory
(per-source guard, the mirror of `_install_tool_skills`' per-package guard); the
remaining entries of the failed source are skipped.

**Edge Cases:**
- Source with zero valid skills → warnings only, exit code unaffected.
- Directory named `tool-<x>` → lands as `goga-tool-<x>` (tool namespace) — accepted
  risk, ordinary conflict rules apply.
- Two sources contributing the same name → first installed wins; second skips unless
  force (then later overwrites earlier).
- A source path that is a file (only possible from a hand-edited registry — validated
  paths at invocation are directories) → treated by `is_dir()` as disappeared → warning.

### `_read_registry` (new private helper) — `goga/connect/connect.py`

**Responsibility**: read and parse `~/.goga/connect.yml` tolerantly for resolution
purposes.

**Algorithm:** read text → `yaml.safe_load` → non-dict or `OSError`/`yaml.YAMLError` →
return `{}` for resolution purposes (the no-agents mode then sees an empty agents map →
hint + exit 1). Distinct from `resync_registered_agents`, which treats a malformed
registry as a hard non-zero failure — there the caller just performed a package change
and silence would hide corruption; here the direct user gets the explicit hint.

### `_write_connect_registry` (extended) — `goga/connect/connect.py`

**Responsibility**: atomic registry update preserving untouched entries; replaces the
skill-source list only when given one.

**Algorithm:** as today (read-or-`{}` → set per-agent entries → preserve others) plus:
`IF skill_sources is not None: registry["skill_sources"] = [str(p) for p in
skill_sources]` (wholesale replace; key ordering `agents` then `skill_sources` follows
insertion order and `beautiful_yaml`'s `sort_keys=False`). `None` → the recorded list,
including a legacy registry without the key, is left untouched. Write stays
tmp-file + `os.replace`.

### `connect` (CLI wrapper) — `goga/commands/connect/connect.py`

**Responsibility**: click surface — parse, convert, delegate, propagate exit code.

**Algorithm:**
```
@click.command()
@click.argument("agents", nargs=-1)                           # required dropped -> optional
@click.option("--force-overwrite", is_flag=True, default=False,
              help="Overwrite existing tool and custom skills")
@click.option("--skills", "skills", multiple=True,
              type=click.Path(path_type=Path),                # NO exists=True (constraint)
              help="Custom-skill source directory (repeatable; replaces the recorded set)")
@click.pass_context
def connect(ctx, agents, force_overwrite, skills):
    """<concise summary line; \b Examples: ...; no Args/Returns/Raises>"""
    agents_arg = list(agents) if agents else None             # () -> None
    skills_arg = list(skills) if skills else None             # () -> None
    ctx.exit(connect_logic(agents=agents_arg, force_overwrite=force_overwrite,
                           skills=skills_arg))
```

**Errors:** none owned — every failure is the business logic's exit code.

**Edge Cases:** `goga connect` with no args at all → `agents=None` → no-agents mode.

---

## Cross-cutting Concerns

- **Error handling**: all diagnostics via `print(..., file=sys.stderr)` (click is not
  used in the business cell); exit-code contract is strictly 0/1; per-agent and
  per-skill failures continue the loop with first-failure aggregation; symlink
  `OSError` is caught and reported, never crashing.
- **Logging**: no logging framework — the cell's established channel is stderr lines
  (`Connecting agent:`, `Re-syncing ...`, `Installed ...`, `Warning:`, `Error:`); the
  new messages reuse the same prefixes so output filtering stays uniform.
- **Validation**: three pre-mutation gates in fixed order — (1) agent-set resolution
  (explicit names, or registry presence/content in no-agents mode), (2) skills path
  resolution against the caller's cwd, (3) source-assets presence. Registry-write is
  the last step of a successful run; the no-agents pre-record (3.2) is the single
  sanctioned early write, possible only when the registry already exists.
- **Caching**: none (idempotent purge-and-recreate model is the project's chosen
  strategy; every run rebuilds from sources).
- **Concurrency**: no thread-safety requirements (single-user CLI); atomic
  tmp+rename keeps the registry crash-consistent.

---

## Usages Analysis

### `convention`
- **What it provides**: project-wide Python conventions (relative imports, docstring
  standard incl. click-command docstring rules, test mirroring/layout/naming, mock
  policy, ruff).
- **Where used**: both cells — global annotations and per-routine requirements.
- **Why chosen**: mandatory base practice from `.goga/config.yml`.
- **How exactly**: Google docstrings for `connect`/helpers (Args/Returns), click-callback
  docstring without Args/Returns/Raises rendered as `--help`; tests mirrored under
  `tests/` with `tmp_path` for all filesystem I/O; ruff-clean code.

### `requests`
- **What it provides**: HTTP client patterns (GET + `raise_for_status`, typed exception
  handling).
- **Where used**: `connect` step 5.4 (`_download_dsl_spec`).
- **Why chosen**: mandated library for the DSL-spec download; unaffected by this change.
- **How exactly**: unchanged `requests.get(DSL_SPEC_URL, timeout=30)` →
  `raise_for_status()` → `write_bytes`; exceptions wrapped into `OSError` → exit 1.

### `beautiful_yaml`
- **What it provides**: canonical `yaml.dump` invocation for stable, readable output.
- **Where used**: `_write_connect_registry` (steps 3.2 and 8).
- **Why chosen**: registry must stay diff-friendly and key-ordered.
- **How exactly**: `yaml.dump(registry, sort_keys=False, default_flow_style=False,
  allow_unicode=True, indent=2)`; `skill_sources` serialized as a dash list of absolute
  path strings.

### `connect_yml_schema`
- **What it provides**: the registry's structure (`agents` map + `skill_sources` list)
  and semantics (per-call entry updates, wholesale replace of sources, absolute paths,
  disappeared sources stay recorded, atomic write).
- **Where used**: `connect` steps 1.2/2.1/3.2/8; `resync_registered_agents` step 3.
- **Why chosen**: inline form — the schema is specific to this cell and referenced by
  both routines.
- **How exactly**: writers produce exactly this shape; readers tolerate absence of
  either key.

### `click`
- **What it provides**: command construction, repeatable options (`multiple=True` →
  tuple, absent → `()`), option types, `ctx.exit`.
- **Where used**: `goga/commands/connect` routine.
- **Why chosen**: project CLI framework.
- **How exactly**: optional positional via `nargs=-1` without `required=True`;
  `--skills` via `multiple=True, type=click.Path(path_type=Path)` (deliberately without
  existence checks — a usage error would exit 2 and break the 0/1 contract);
  emptiness tested against the tuple, never against `None`.

### Imported Usages
- None imported by the changed cells. Traceable dependencies ON this cell's practices:
  - `resync-agents` from `goga/connect` — imported by `goga/commands/install` and
    `goga/commands/upgrade`; documents the read-only re-sync consumption of the
    registry (now including custom-skill reinstall). Path:
    `goga/connect/.usages/resync-agents.md`.
  - `connect-usage` (file `connect-usage.md`) documents the Python-level API for the
    same audience; not imported by any current cell — consumer documentation only.

---

## `.usages/` Update

### Cell: `goga/connect`

#### Existing Files — Consistency
- **`connect-usage`** → `goga/connect/.usages/connect-usage.md`
  - Status: **current** (rewritten by the upstream architecture stage).
  - Verified against the CODEMANIFEST: parameters (`agents` optional, `force_overwrite`
    no-agents override, `skills` replace semantics), return codes (incl. invalid skills
    path), Custom Skills section (naming, conflicts, disappeared source), registry
    format with `skill_sources`, banner/hint diagnostics, side effects, preconditions,
    anti-patterns — all match the contract.
  - Additions needed: none.
  - Updates needed: none.
- **`resync-agents`** → `goga/connect/.usages/resync-agents.md`
  - Status: **current** (two planned insertions applied: Overview paragraph on custom
    skills; first Side Effects bullet on reinstall compensating the purge).
  - Additions needed: none. Updates needed: none.

### Cell: `goga/commands/connect`

#### Existing Files — Consistency
- **`connect`** → `goga/commands/connect/.usages/connect.md`
  - Status: **current** (rewritten by the upstream stage).
  - Verified: optional-agents syntax/argument table, `--skills` option row (repeatable,
    replace semantics, default `()`), exit-code enumeration, examples (no-args re-apply,
    `--skills`, force override), Notes (hint behavior, cwd resolution) — all match.
  - Additions needed: none. Updates needed: none.

No new `.usages/` files: the changes stay within the existing functional domains
(connection API, re-sync API, CLI usage), and no CODEMANIFEST `Usages` references point
at own `.usages/` files (forbidden by the DSL).

---

## Test Stack Trace

### General Setup

- Business-logic tests reuse/extend `tests/connect/conftest.py`: `agent_resources`
  (minimal `goga/assets` tree), `mock_requests_response`, and `connect_ctx(source,
  home, agents, **kwargs)` — the helper already forwards `**kwargs`, so `skills=[...]`
  and `force_overwrite=` pass through unchanged; `Path.home` and `requests.get` are
  mocked, keeping every write inside `tmp_path`.
- CLI tests use `CliRunner` from `click.testing` plus `mock.patch.object(_cmd_module,
  "connect_logic")` for pure delegation checks (established pattern in
  `tests/commands/test_connect.py`).
- Registry fixtures write `connect.yml` via `yaml.dump` into `tmp_path/".goga"`.
- No new dependencies; pytest + ruff per `convention`.

### Source File Registry
- `goga/connect/connect.py` — business logic under change.
- `goga/commands/connect/connect.py` — CLI wrapper under change.
- Unchanged but exercised: `goga/connect/install_pipelines.py`,
  `goga/connect/__init__.py`, `goga/commands/connect/__init__.py`.

---

### Positive Tests

#### `test_custom_skills_installs_each_valid_subdir` (tests/connect/test_custom_skills.py)

**Setup**: `agent_resources` tree; `home = tmp_path/"home"`; source dir `tmp_path/"src"`
with `my-skill/SKILL.md` ("# mine") and `other/SKILL.md`.

**Input**: `connect_ctx(source, home, ["claude"], skills=[src])`

**Trace**:
```
connect(agents=["claude"], skills=[src])
  → _resolve skills: src.resolve().is_dir() True        # validation passes
  → _install_central(..., skill_sources=[src])
    → purge + internal copy + dsl download (mocked)
    → _install_custom_skills(home, [src], False)
      → entry my-skill has SKILL.md -> dest skills/goga-my-skill (copytree)
      → entry other has SKILL.md      -> dest skills/goga-other (copytree)
  → _create_agent_symlinks("claude", ...)
    → symlink .claude/skills/goga-my-skill -> ~/.goga/skills/goga-my-skill
  → _write_connect_registry(..., skill_sources=[src_resolved])
```
**Assertions**:
```
exit_code == 0
(home/".goga"/"skills"/"goga-my-skill"/"SKILL.md").read_text() == "# mine"
(home/".claude"/"skills"/"goga-my-skill").is_symlink()
yaml: registry["skill_sources"] == [str(src.resolve())]
```
**Sufficiency**: pins the core acceptance — discovery by `SKILL.md`, `goga-<dirname>`
naming, central install + symlink delivery, absolute persistence.

#### `test_custom_skills_no_double_prefix_for_goga_named_dir`

**Setup**: source dir with `goga-extra/SKILL.md`.

**Input**: `connect_ctx(source, home, ["claude"], skills=[src])`

**Trace**: `_install_custom_skills` → name stays `goga-extra` (startswith check).

**Assertions**: `exit_code == 0`; `(home/".goga"/"skills"/"goga-extra"/"SKILL.md").is_file()`;
`not (home/".goga"/"skills"/"goga-goga-extra").exists()`.

**Sufficiency**: prevents the double-prefix regression explicitly called out by the
contract (Requirement "never double-prefixing").

#### `test_custom_skills_reinstalled_from_recorded_sources_on_later_connect`

**Setup**: first call registers `skills=[src]` (src has `my-skill/SKILL.md`).

**Input**: second call `connect_ctx(source, home, ["claude"])` (no `skills`).

**Trace**: second call `skills=None` → effective = recorded `[src]` → central purge
removes `goga-my-skill` → `_install_custom_skills` reinstalls it; registry
`skill_sources` unchanged.

**Assertions**: `exit_code == 0`; skill present after second run;
`registry["skill_sources"] == [str(src.resolve())]` (still exactly one entry).

**Sufficiency**: acceptance "every subsequent connect reinstalls custom skills"; guards
the purge-compensated persistence model.

#### `test_no_agents_reapplies_each_registered_agent_with_own_force` (tests/connect/test_no_agents.py)

**Setup**: `home/".goga"/connect.yml` =
`agents: {claude: {force_overwrite: false}, codex: {force_overwrite: true}}`.

**Input**: `connect_ctx(source, home, [])` (empty list → no-agents mode).

**Trace**:
```
connect(agents=[])
  → _read_registry -> {claude: F, codex: T}
  → stderr "Re-syncing 2 registered agent(s): claude, codex"
  → connect(["claude"], False) -> full application, registry entry stays F
  → connect(["codex"], True)   -> full application, registry entry stays T
  → return 0
```
**Assertions**: `exit_code == 0`; `"Re-syncing 2 registered agent(s): claude, codex"`
in stderr; both `.claude` and `.codex` skill trees exist; registry forces unchanged
(false/true).

**Sufficiency**: the headline no-agents acceptance criterion (banner + per-agent
persisted force).

#### `test_no_agents_force_overwrite_overrides_recorded_values`

**Setup**: registry `agents: {claude: {force_overwrite: false}}`.

**Input**: `connect_ctx(source, home, [], force_overwrite=True)`.

**Trace**: plan force = True (override) → recursive `connect(["claude"], True)` →
registry 8.2 writes True.

**Assertions**: `exit_code == 0`; `registry["agents"]["claude"]["force_overwrite"] is
True` after the run.

**Sufficiency**: acceptance "force override in no-agents mode updates registry entries".

#### `test_no_agents_with_skills_prerecords_source_list`

**Setup**: registry with `claude`; new source dir `src2` with `fresh/SKILL.md`.

**Input**: `connect_ctx(source, home, [], skills=[src2])`.

**Trace**: banner → `_write_connect_registry(agents=[], skill_sources=[src2])`
(replace-only) → recursion `connect(["claude"], recorded_force)` reads `src2` back →
installs `goga-fresh`.

**Assertions**: `exit_code == 0`; `registry["skill_sources"] == [str(src2.resolve())]`;
`(home/".goga"/"skills"/"goga-fresh"/"SKILL.md").is_file()`.

**Sufficiency**: contract step 3.2 — the pre-record makes the per-agent application
see the NEW list; prevents the old-list regression.

#### `test_cli_no_agents_delegates_none` (tests/commands/test_connect.py)

**Setup**: `mock.patch.object(cmd_module, "connect_logic")` returning 0.

**Input**: `CliRunner().invoke(app, ["connect"])`.

**Trace**: click `agents=()` → conversion `None` → `connect_logic(agents=None,
force_overwrite=False, skills=None)` → `ctx.exit(0)`.

**Assertions**: `result.exit_code == 0`; `mock_logic.call_args.kwargs["agents"] is
None`; `kwargs["skills"] is None`.

**Sufficiency**: the CLI empty-tuple→None contract (Algorithm 1–2).

#### `test_cli_skills_option_collects_paths_in_order`

**Setup**: mocked `connect_logic`.

**Input**: `invoke(app, ["connect", "claude", "--skills", str(a), "--skills", str(b)])`.

**Trace**: click `multiple=True` → `skills=(Path(a), Path(b))` → list conversion.

**Assertions**: `kwargs["skills"] == [Path(a), Path(b)]` (order preserved); exit 0.

**Sufficiency**: repeatable-option collection and delegation shape.

---

### Negative Tests

#### `test_no_agents_missing_registry_hints_and_exits_clean`

**Setup**: `home` with NO `connect.yml`.

**Input**: `connect_ctx(source, home, [])`.

**Trace**: `_read_registry` → `{}` → empty map → hint to stderr → return 1 before
`goga_home.mkdir`.

**Assertions**: `exit_code == 1`; `"pass an agent explicitly" in captured.err`;
`not (home/".goga").exists()`; `not (home/".claude").exists()`.

**Sufficiency**: acceptance "empty registry → exit 1 hint, no mutation" — the
strongest guard of validation-before-mutation.

#### `test_no_agents_empty_agents_map_hints_and_exits`

**Setup**: `connect.yml` containing only `skill_sources: [/x]`.

**Input**: `connect_ctx(source, home, [])`.

**Assertions**: `exit_code == 1`; hint in stderr; no `~/.goga/skills` created.

**Sufficiency**: empty-agents-map branch distinct from missing file.

#### `test_no_agents_malformed_registry_hints_and_exits`

**Setup**: `home/".goga"/connect.yml` with the content `"agents: [unclosed"`
(invalid YAML); `agent_resources`; `connect_ctx`.

**Input**: `connect_ctx(source, home, [])`.

**Trace**: step 1.2 `_read_registry` → `yaml.safe_load` raises `yaml.YAMLError` →
caught → `{}` → empty agents map → hint to stderr → return 1; the check precedes
`goga_home.mkdir` and any purge.

**Assertions**: `exit_code == 1`; `"pass an agent explicitly" in captured.err`;
`not (home/".goga"/"skills").exists()` (no mutation beyond the pre-existing file).

**Sufficiency**: pins the tolerant `_read_registry` contract (distinct from the
strict parse of `resync_registered_agents`) — a corrupted registry neither crashes
with a traceback nor mutates the filesystem; mirrors
`test_resync_malformed_registry_returns_nonzero` and fixes the intentional
difference between the two readers.

#### `test_skills_missing_path_exits_before_any_install`

**Setup**: valid `agent_resources`; `skills=[tmp_path/"nope"]`.

**Input**: `connect_ctx(source, home, ["claude"], skills=[nope])`.

**Trace**: step 2.2 `nope.resolve().is_dir()` False → error names the path → return 1.

**Assertions**: `exit_code == 1`; `"nope" in captured.err`;
`"not a directory" in captured.err` (message text); `not (home/".goga").exists()`.

**Sufficiency**: acceptance "nonexistent --skills path exits 1 with nothing installed".

#### `test_skills_file_path_is_rejected`

**Setup**: `skills=[tmp_path/"afile.md"]` where `afile.md` is a regular file.

**Input**: `connect_ctx(source, home, ["claude"], skills=[afile])`.

**Assertions**: `exit_code == 1`; path named in stderr; nothing installed.

**Sufficiency**: the is-dir half of the validation rule.

#### `test_no_agents_with_invalid_skills_and_missing_registry_emits_agent_hint`

**Setup**: no registry; `skills=[nope]`.

**Input**: `connect_ctx(source, home, [], skills=[nope])`.

**Assertions**: `exit_code == 1`; agent hint (not the skills error) in stderr —
step 1 wins.

**Sufficiency**: deterministic validation ordering on the combined path (Requirement
"including combined skills usage").

#### `test_cli_does_not_validate_skills_paths`

**Setup**: mocked `connect_logic` returning 1.

**Input**: `invoke(app, ["connect", "claude", "--skills", "/definitely/missing"])`.

**Assertions**: `result.exit_code == 1` (not click's usage-error 2);
`connect_logic` called once with the unchecked path.

**Sufficiency**: constraint "no CLI-side validation" — guards the exit-code contract
against a `click.Path(exists=True)` regression.

---

### Edge Case Tests

#### `test_custom_skill_subdir_without_skill_md_skipped_with_warning`

**Setup**: source with `good/SKILL.md` and `bad/notes.txt` (no SKILL.md).

**Input**: `connect_ctx(source, home, ["claude"], skills=[src])`.

**Assertions**: `exit_code == 0`; `"SKILL.md" in captured.err` (warning);
`goga-good` installed; `goga-bad` absent.

**Sufficiency**: warning-only skip rule (validation strictness boundary).

#### `test_custom_skill_source_with_no_valid_skills_is_warning_only`

**Setup**: source dir containing only `notaskill/README.md`.

**Input**: `connect_ctx(source, home, ["claude"], skills=[src])`.

**Assertions**: `exit_code == 0`; warning in stderr; no `goga-*` from that source;
registry still records the source.

**Sufficiency**: "a source directory containing no valid skills at all is
warning-only and does not affect the exit code".

#### `test_disappeared_recorded_source_warns_and_stays_recorded`

**Setup**: first call registers `skills=[src]`; then `shutil.rmtree(src)`.

**Input**: `connect_ctx(source, home, ["claude"])` (no skills arg).

**Assertions**: `exit_code == 0`; `"no longer exists" in captured.err`;
`registry["skill_sources"] == [str(src.resolve())]` (unchanged record).

**Sufficiency**: acceptance "disappeared source → warning-only, registry unchanged".

#### `test_custom_skill_collision_with_internal_skill`

**Setup**: source with `cell/SKILL.md` ("hijack") — internal `goga-cell` exists.

**Input**: without force → `connect_ctx(source, home, ["claude"], skills=[src])`;
then with `force_overwrite=True` after re-registering.

**Trace**: step 5.3 installs internal `goga-cell` first; 5.6 finds dest exists →
skip-with-warning (no force) / rmtree+copy (force).

**Assertions**: without force: exit 0, warning, `goga-cell/SKILL.md` still the internal
content; with force: content == "hijack".

**Sufficiency**: conflict resolution mirrors tool skills; internal wins by default.

#### `test_custom_skill_collision_between_two_sources`

**Setup**: `src_a/dup/SKILL.md` ("A"), `src_b/dup/SKILL.md` ("B").

**Input**: `connect_ctx(source, home, ["claude"], skills=[src_a, src_b])`.

**Assertions**: exit 0; warning; `goga-dup/SKILL.md` == "A" (first wins);
with force: == "B" (later overwrites).

**Sufficiency**: custom-vs-custom conflict ordering.

#### `test_custom_skill_named_tool_prefix_lands_in_tool_namespace`

**Setup**: source with `tool-demo/SKILL.md`; a fake `goga_tool_demo`-style collision
is out of scope — instead assert the naming consequence.

**Input**: `connect_ctx(source, home, ["claude"], skills=[src])`.

**Assertions**: `(home/".goga"/"skills"/"goga-tool-demo"/"SKILL.md").is_file()`.

**Sufficiency**: documents the accepted risk — `tool-<x>` dirs enter the tool
namespace and follow ordinary conflict rules.

#### `test_registry_skill_sources_replaced_wholesale_and_untouched`

**Setup**: record `[src_a]` first.

**Input**: (a) `skills=[src_b, src_c]` → replace; (b) no skills → untouched;
(c) `skills=[]` → untouched.

**Assertions**:
```
(a) registry["skill_sources"] == [str(b), str(c)]     # replace, no merge
(b) registry["skill_sources"] == [str(b), str(c)]     # preserved
(c) registry["skill_sources"] == [str(b), str(c)]     # empty is not a clear
```
**Sufficiency**: replace semantics + the not-representable-empty-replacement
constraint.

#### `test_relative_skills_path_resolved_against_cwd`

**Setup**: `monkeypatch.chdir(tmp_path)`; source at `tmp_path/"rel-src"` with
`s/SKILL.md`.

**Input**: `connect_ctx(source, home, ["claude"], skills=[Path("rel-src")])`.

**Assertions**: exit 0; `registry["skill_sources"] == [str(tmp_path/"rel-src")]`
(absolute).

**Sufficiency**: acceptance "relative paths resolved against the caller's cwd".

#### `test_resync_reinstalls_custom_skills_after_purge` (tests/connect/test_resync.py)

**Setup**: registry `agents: {claude: {force_overwrite: false}}`, `skill_sources:
[src]` with `my-skill/SKILL.md`; `Path.home` mocked to `tmp_path`; `requests.get`
mocked.

**Input**: `resync_registered_agents(home/".goga")`.

**Trace**: banner → `connect(["claude"], False)` → purge removes `goga-my-skill` →
effective sources = recorded `[src]` → reinstall → symlinks recreated.

**Assertions**: `rc == 0`; `(home/".claude"/"skills"/"goga-my-skill"/"SKILL.md").is_file()`.

**Sufficiency**: acceptance "re-sync path reinstalls custom skills" through the
unchanged `resync_registered_agents` contract.

#### `test_no_agents_unsupported_recorded_agent_exits_before_mutation`

**Setup**: registry `agents: {claude: ..., unknown: ...}`.

**Input**: `connect_ctx(source, home, [])`.

**Assertions**: `exit_code == 1`; `"unsupported agent" in captured.err`;
`not (home/".claude").exists()`.

**Sufficiency**: design decision D3 — corrupt registry content fails fast, symmetric
with the explicit path.

#### `test_no_agents_non_dict_entry_defaults_force_false`

**Setup**: registry `agents: {claude: true, codex: {}}` (non-dict entry; dict entry
missing `force_overwrite`).

**Input**: `connect_ctx(source, home, [])`.

**Trace**: plan force resolution — `claude` entry is not a dict → False; `codex`
dict without the key → `.get("force_overwrite", False)` → False; recursion applies
both with force=False; step 8.2 persists False for both.

**Assertions**: `exit_code == 0`; both `.claude` and `.codex` skill trees exist;
`registry["agents"]["claude"]["force_overwrite"] is False`;
`registry["agents"]["codex"]["force_overwrite"] is False`.

**Sufficiency**: pins the defensive default mirrored from
`resync_registered_agents` (`test_resync_non_dict_or_keyless_entry_defaults_force_false`)
— prevents an `AttributeError`/`KeyError` traceback on a hand-edited registry.

#### Contract-pin updates (tests/connect/test_contract.py, tests/connect/test_install.py, tests/connect/test_connect_pipelines.py, tests/commands/test_connect.py)

**Setup/Trace**: direct signature inspection of the facade `connect` and the click
command object.

**Assertions** (updated expectations):
```
params == ["agents", "force_overwrite", "skills"]
agents default is None; skills default is None
hints["agents"] == list[str] | None; hints["skills"] == list[Path] | None
CLI: agents_param.required is False; "skills" in param names; skills_param.multiple
```
**Sufficiency**: keeps the compiled contract pinned to the new surface; the old pins
(`["agents", "force_overwrite"]`, `required is True`) are updated in place, not
deleted — `test_connect_agents_default_is_none` flips from `Parameter.empty` to `None`,
and `TestFacadeAvailability.test_connect_agents_is_required` becomes
`test_connect_agents_is_optional`.

Complete stale-pin inventory (every test that pins the old surface and must be
updated in the same change):

- `tests/connect/test_contract.py` — `test_connect_has_correct_signature`
  (params list), `test_connect_agents_param_is_list_str`
  (`hints["agents"] == list[str]` → `list[str] | None`),
  `test_connect_agents_default_is_none` (`Parameter.empty` → `None`).
- `tests/connect/test_install.py::TestConnectSignatureContract` —
  `test_connect_has_two_parameters` → params ==
  `["agents", "force_overwrite", "skills"]`;
  `test_agents_default_is_empty` → `test_connect_agents_default_is_none`
  (default is `None`); `test_param_and_return_annotations` →
  `hints["agents"] == list[str] | None`, `hints["skills"] == list[Path] | None`,
  `hints["return"] is int`.
- `tests/connect/test_connect_pipelines.py::TestConnectPipelinesContract.test_connect_signature_unchanged`
  → `parameters == ["agents", "force_overwrite", "skills"]` (force default stays
  `False`).
- `tests/commands/test_connect.py` — `TestFacadeAvailability.test_connect_agents_is_required`
  → `test_connect_agents_is_optional` (`agents_param.required is False`), plus the new
  `--skills` param assertions above.

#### `test_install_no_agents_message_updated` (tests/connect/test_install.py or successor)

**Trace**: `connect_handler([])` against an empty HOME.

**Assertions**: `exit_code == 1`; stderr contains the new hint (replaces "at least one
agent is required"); still no mutation.

**Sufficiency**: the old test asserted only non-zero; the update pins the new
diagnostic so the hint cannot silently regress to the old wording.

---

## Additional Instructions for the Implementation Agent

- Implement bottom-up: `goga/connect/connect.py` → `goga/commands/connect/connect.py` →
  tests. Do not touch `install_pipelines.py`, `resync_registered_agents`,
  `goga/commands/install`, `goga/commands/upgrade`, the `goga/commands` facade, or the
  root `goga` facade — `git diff` must show no changes there.
- Keep the business signature exactly
  `connect(agents: list[str] | None = None, force_overwrite: bool = False, skills:
  list[Path] | None = None) -> int` and the callback signature
  `connect(ctx, agents: tuple[str, ...], force_overwrite: bool = False, skills:
  tuple[Path, ...]) -> None` (per the CODEMANIFEST declarations).
- Reuse the established helper style (`_install_custom_skills` mirrors
  `_install_tool_skills`; `_read_registry` is tolerant, unlike resync's strict parse).
  No new public names; the cell facade `goga/connect/__init__.py` stays unchanged.
- Follow the no-agents recursion (D1) and the only-True-overrides force rule (D2);
  do not add a `--no-force-overwrite` surface.
- Update the stale contract pins listed above in the same change; add the new test
  files `tests/connect/test_custom_skills.py` and `tests/connect/test_no_agents.py`
  (mirror structure, `tmp_path` for all filesystem I/O, `convention` naming).
- Validation gates 1–2 must run before `goga_home.mkdir(...)` on every path — the
  "no filesystem mutation" assertions depend on it.
- Verify with: `pytest tests/connect tests/commands/test_connect.py -x` and
  `ruff check goga/`; the full suite `pytest tests/ -x` must stay green; `goga lint`
  must report 0 errors.
- Docstrings: Google style with Args/Returns for the business routine and helpers;
  the click callback docstring stays help-rendered (concise summary, `\b` examples
  including the no-args re-apply and `--skills` forms, no Args/Returns/Raises).
