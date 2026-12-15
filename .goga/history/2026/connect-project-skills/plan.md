# Plan: `connect-project-skills` — `goga connect` no-agents re-apply and custom `--skills` sources

Topic: `connect-project-skills` (`.goga/history/2026/connect-project-skills/`).
Source design: `design.md` in the same topic directory (reviewed and approved — 5 fixes applied).
Contract source of truth: the changed CODEMANIFEST files of cells `goga/connect` and
`goga/commands/connect` (working tree of branch `connect-project-skills`, base `2.1.x`).
**CODEMANIFEST files are read-only for the implementation agent.**

---

## Purpose

Implement the reviewed design: `goga connect` gains a no-agents re-apply mode (re-apply the
recorded connection to every agent registered in `~/.goga/connect.yml`) and custom-skill
support via repeatable `--skills` source directories (wholesale-replace persistence in the
registry). After implementation:

- the business routine `goga/connect/connect.py::connect` has the exact signature
  `connect(agents: list[str] | None = None, force_overwrite: bool = False, skills: list[Path] | None = None) -> int`
  with the full 9-step algorithm (resolution/validation before any filesystem mutation,
  custom-skill installation, registry `skill_sources` persistence);
- the CLI wrapper `goga/commands/connect/connect.py::connect` accepts optional positional
  agents and a repeatable `--skills` option, converts empty tuples to `None`, and propagates
  the exit code — a thin wrapper with no validation of its own;
- `resync_registered_agents` and `install_pipelines` stay behaviorally unchanged and keep
  working through the additive `skills=None` default (re-sync reinstalls custom skills);
- every stale contract pin in the existing test suite is updated in place; new scenario
  files `tests/connect/test_custom_skills.py` and `tests/connect/test_no_agents.py` pin the
  new behavior.

Main gaps between contract and code today: business signature lacks `skills` and the
optional `agents` default; no `_read_registry` / `_install_custom_skills` helpers;
`_write_connect_registry` and `_install_central` do not thread `skill_sources`; the CLI
argument `agents` is required and `--skills` does not exist; the test suite pins the old
surface. Strategy: bottom-up (business cell → CLI cell → integration), TDD per task
(contract tests first), the whole workflow structured around the mandatory rules below.

---

## Context

### Contract Surface

**Entity: `connect` (business routine)** — cell `goga/connect`
- Type: function (Routine — no methods/properties)
- Declared `location`: `connect.py` (i.e. `goga/connect/connect.py`)
- Facade obligation: importable from `goga.connect` (facade `__all__` already lists it; unchanged)
- Signature (exact, per CODEMANIFEST):
  `connect(agents: list[str] | None = None, force_overwrite: bool = False, skills: list[Path] | None = None) -> exit_code:int`
- Semantic requirements (from the CODEMANIFEST annotation, verified by the design review):
  - `agents` omitted/empty → re-apply to every agent recorded in `~/.goga/connect.yml`, each
    with its own recorded `force_overwrite`; a passed `force_overwrite=True` overrides every
    recorded value for the run and updates the registry entries;
  - `skills` omitted/empty → recorded source list untouched; non-empty → replaces the
    recorded list wholesale; each path resolved to absolute against the caller's cwd; every
    path must exist and be a directory (clean error, exit 1, nothing installed otherwise);
  - validation of algorithm steps 1 and 2 happens before ANY filesystem mutation on every
    code path, including combined `skills` usage;
  - custom skills install centrally as `~/.goga/skills/goga-<dirname>` (never double-prefixing
    an existing `goga-` prefix) and flow to agents through the same `goga-*` symlink
    mechanism as internal and tool skills;
  - a disappeared source stays recorded, contributes no skills, is warning-only;
  - `install_pipelines` exit code is propagated into the final return;
  - registry is written per `connect_yml_schema` + `beautiful_yaml`, atomically.
- Imported dependencies: none (same-cell `install_pipelines`); stdlib/third-party per
  practices: `requests`, `yaml`, `shutil`, `pathlib`, `importlib.metadata`.
- Annotation context: global annotations of `goga/connect/CODEMANIFEST` (registry single
  writer; stderr routing; `requests`/`beautiful_yaml`/`connect_yml_schema` practices) cascade
  onto the routine annotation (full 9-step algorithm + Requirements + Constraints — the
  algorithm is reproduced verbatim in Task 2).

**Entity: `connect` (CLI wrapper)** — cell `goga/commands/connect`
- Type: function (click command callback)
- Declared `location`: `connect.py` (i.e. `goga/commands/connect/connect.py`)
- Facade obligation: importable from `goga.commands.connect` (unchanged)
- Callback signature (exact): `connect(ctx, agents: tuple[str, ...], force_overwrite: bool = False, skills: tuple[Path, ...]) -> None`
- Semantic requirements: thin wrapper — parse, convert (empty tuple → `None`), delegate to
  `connect_logic`, propagate the exit code via `ctx.exit`; NO CLI-side validation of
  `--skills` paths (a click usage error would exit 2 and break the 0/1 contract); no
  registry access from the command layer.
- Imported dependencies: `connect AS connect_logic` from `goga/connect` (Types import);
  practices `click`, `convention`.

**Unchanged companions (do not touch their behavior)**
- `install_pipelines(pipelines_dir: Path, force_overwrite: bool = False) -> exit_code:int` —
  `goga/connect/install_pipelines.py` (same cell; called at step 7).
- `resync_registered_agents(goga_home: Path) -> exit_code:int` — `goga/connect/connect.py`
  (same file as the business routine; its code must remain behaviorally — preferably
  byte-identically — unchanged; the additive `skills=None` default keeps its
  `connect(agents=[name], force_overwrite=recorded)` calls valid and reinstalls custom skills).
- Consumers `goga/commands/install`, `goga/commands/upgrade` — unaffected (additive default).

### Interaction Diagram (verbatim from the design)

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

### Data Flows (verbatim from the design)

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

### Re-exports

None — neither changed CODEMANIFEST contains `->Name: {}` blocks.

### Usages Context

**`convention`** — `.goga/usages/conventions.md`
- What it provides: project-wide mandatory Python conventions (engineering principles,
  imports, data models, logging, code formatting, docstrings incl. click-command docstring
  rules, dependencies; the full Testing section; validation commands).
- Where used: both cells — global annotations and per-routine requirements.
- Why chosen: mandatory base practice from `.goga/config.yml` (`codemanifest.usages.convention`).
- How exactly: see **Mandatory Rules** below — extracted and binding for every task.

**`requests`** — `.goga/usages/cooks/requests.md`
- What it provides: HTTP client patterns (GET + `raise_for_status`, typed exception handling).
- Where used: `connect` step 5.4 (`_download_dsl_spec`) — unchanged by this change.
- How exactly: `requests.get(DSL_SPEC_URL, timeout=30)` → `raise_for_status()` → write
  bytes; exceptions wrapped into `OSError` → exit 1. Mocked at the import point in tests
  (`mock.patch.object(_install_mod.requests, "get", ...)`).

**`beautiful_yaml`** — `.goga/usages/cooks/beautiful_yaml.md`
- What it provides: canonical `yaml.dump` invocation for stable, readable output.
- Where used: `_write_connect_registry` (steps 3.2 and 8).
- How exactly: `yaml.dump(registry, sort_keys=False, default_flow_style=False,
  allow_unicode=True, indent=2)`; `skill_sources` serialized as a dash list of absolute
  path strings; key order `agents` then `skill_sources` follows insertion order.

**`connect_yml_schema`** — inline practice in `goga/connect/CODEMANIFEST`
- What it provides: the registry's structure (`agents` map + `skill_sources` list) and
  semantics (per-call entry updates, wholesale replace of sources, absolute paths,
  disappeared sources stay recorded, atomic write, missing file = empty).
- Where used: `connect` steps 1.2/2.1/3.2/8; `resync_registered_agents` step 3.
- How exactly: writers produce exactly this shape; readers tolerate absence of either key.

**`click`** — `.goga/usages/cooks/click.md`
- What it provides: command construction, repeatable options (`multiple=True` → tuple,
  absent → `()`), option types, `ctx.exit`.
- Where used: `goga/commands/connect` routine.
- How exactly: optional positional via `nargs=-1` without `required=True`; `--skills` via
  `multiple=True, type=click.Path(path_type=Path)` (deliberately WITHOUT existence checks);
  emptiness tested against the tuple, never against `None`.

### Imported Usages

None imported by the changed cells. Traceable dependencies ON this cell's practices:
- `resync-agents` from `goga/connect` — imported by `goga/commands/install` and
  `goga/commands/upgrade`; documents the read-only re-sync consumption of the registry
  (now including custom-skill reinstall). Path: `goga/connect/.usages/resync-agents.md`.
- `connect-usage` (`goga/connect/.usages/connect-usage.md`) — Python-level API consumer
  documentation; not imported by any current cell.

### Local Usages

No new `.usages/` files and no updates needed. The three cell-level usage files were
rewritten by the upstream architecture stage and verified consistent by the design review
(status: current):
- `goga/connect/.usages/connect-usage.md` — current (parameters, return codes, Custom
  Skills section, registry format with `skill_sources`, diagnostics, anti-patterns).
- `goga/connect/.usages/resync-agents.md` — current (Overview paragraph on custom skills;
  reinstall Side Effects bullet).
- `goga/commands/connect/.usages/connect.md` — current (optional-agents table, `--skills`
  row, exit codes, examples, Notes).
Implementation tasks must NOT edit these files (they already match the target contract).

### External Dependencies

- Third-party runtime: `click>=8.2` (CLI 8.2+ behavior required by CliRunner tests),
  `pyyaml>=6.0`, `requests>=2.28.0` — already declared in `pyproject.toml`; no new
  dependencies are introduced by this change.
- Stdlib: `shutil`, `pathlib`, `importlib.metadata`, `sys`, `os`.
- Test tooling (already in `[project.optional-dependencies].test`): `pytest>=8.0`,
  `pytest-cov>=5.0`, `ruff>=0.15.0`.
- Execution environment: Python 3.10+ inside the project virtualenv (see Mandatory Rules).

---

## Mandatory Rules

Extracted from the project convention practice — `.goga/usages/conventions.md` (referenced
as `convention` by both changed CODEMANIFESTs and by `.goga/config.yml`, which lists
"Organizing the REPL development cycle" among the practice's declared uses). These rules are
**binding for every task in this plan** — including infrastructure and test tasks. Where a
rule quotes the convention, the wording is normative ("MUST").

**Rule precedence** (per the convention's own structure and the project's convention layer):
1. the contract first (CODEMANIFEST annotations + this plan's task context),
2. package boundary and facade obligations second,
3. the project convention (this section) next,
4. target-language idioms last.
One deliberate contract-level override exists and is called out under A.4.

### A. Coding style (strictly per `convention` — "Development")

1. **Engineering principles** — code MUST prioritize: readable, explicit code; predictable,
   straightforward control flow; stable abstractions; operational stability and maintainability.
2. **Environment** — Python 3.10+ only; all configuration via `pyproject.toml`; ALL code
   execution (tests, REPL, checks) happens inside a virtualenv — create it if missing.
3. **Imports** — relative imports for ALL intra-package references inside `goga/`
   (`from .models import User` style: within `goga.connect` use relative form where a
   same-package module is referenced); absolute imports ONLY for stdlib and third-party.
   Exception — tests: inside `tests/`, cross-directory references use absolute imports
   rooted at the `tests` package (`from tests.conftest import helper`); the relative-import
   rule applies to the source package only. `from goga.connect.connect import connect` in
   tests follows the established test-file pattern (`tests/connect/conftest.py`).
4. **Logging** — the convention's default is the `logging` library (structlog for
   structured needs; loguru only in single-file CLI utilities). **Contract-level override
   for these two cells** (CODEMANIFEST global annotation "Route all output through
   sys.stderr (click is not used)" + design Cross-cutting Concerns): no logging framework
   is introduced — diagnostics are stderr lines via `print(..., file=sys.stderr)` reusing
   the established prefixes (`Connecting agent:`, `Re-syncing ...`, `Installed ...`,
   `Warning:`, `Error:`) so output filtering stays uniform. Precedence rule 1 applies:
   the contract wins over the convention's logging default.
5. **Data models** — any NEW data model uses stdlib `dataclasses` with `kw_only=True` and
   empty defaults (`None` only for explicit absence). (No new data models are planned in
   this change; the rule binds if one appears.)
6. **Code formatting** — inside function and method bodies, logical blocks are separated by
   one blank line: variable initialization vs conditionals/loops; data preparation vs its
   processing; processing vs returning the result.
7. **Docstrings** — ALL public functions, methods, and classes MUST have Google-style
   docstrings: first line capitalized and ending with a period; `Args` section when the
   function accepts parameters; `Returns` when it returns a value; `Raises` for exceptions
   beyond built-in types. Brief, professional, one point per comment.
8. **CLI command docstrings** — a click callback's docstring is rendered verbatim as
   `--help`: omit `Args` (click auto-generates the options block), omit `Returns`, omit
   `Raises`; keep the concise summary line; use `\b` for verbatim-rendered example blocks
   (the design's CLI docstring spec: summary line, `\b` `Examples:` including the no-args
   re-apply and `--skills` forms); use `\f` to hide developer-facing notes from `--help`.
   The general Google-style rules still apply to every other public function in the module.
9. **Dependencies** — third-party libraries only via `pyproject.toml` with a minimum
   version. This change adds none.

### B. Test writing rules (strictly per `convention` — "Testing")

1. **Tools** — pytest (running), ruff (linting and formatting test code), pytest-cov
   (coverage); test libraries live under `[project.optional-dependencies].test`; test code
   is Python 3.10+ compatible; run inside a virtualenv.
2. **Structure** — tests mirror the source structure directly:
   `goga/connect/connect.py` → `tests/connect/…`; every test directory contains
   `__init__.py`; local fixtures in `tests/connect/conftest.py`, shared fixtures in
   `tests/conftest.py`; integration tests covering multiple packages in `tests/integration/`.
   The design-mandated scenario files `tests/connect/test_custom_skills.py` and
   `tests/connect/test_no_agents.py` follow the established thematic placement in
   `tests/connect/` (precedent: `test_resync.py`, `test_contract.py`).
3. **Naming** — files `test_<module>.py`; functions `test_<what>_<scenario>`
   (e.g. `test_complexity_with_empty_input`); grouping `class Test<Component>:`; names are
   self-documenting, comments minimal.
4. **Test types** — unit tests for every public function's main scenario and typical data;
   edge cases for empty inputs (`None`, `""`, `[]`, `{}`), boundary values, invalid types,
   expected exceptions via `pytest.raises`; integration tests only for interaction between
   modules/packages. Integration tests never replace contract or logic tests.
5. **CLI testing** — test CLI commands by calling the command handler directly via Python
   call; the established project pattern is `click.testing.CliRunner` plus
   `mock.patch.object(<command module>, "connect_logic")` for pure delegation checks
   (`tests/commands/test_connect.py`) — no subprocesses.
6. **Boundary tests** — for thresholds, ranges, state transitions use
   `@pytest.mark.parametrize` with a table including each boundary (binary scenarios here
   use plain scenario tests).
7. **Mocks** — pure logic: no mocks; file I/O: the `tmp_path` fixture EXCLUSIVELY;
   subprocesses: `mock.patch` the call; external dependencies: `mock.patch` at the import
   point. Mock only at external boundaries; keep business logic tests mock-free. The
   existing `tests/connect/conftest.py` fixtures (`agent_resources`, `mock_requests_response`,
   `connect_ctx`) already mock `Path.home`, `_get_source_dir` and `requests.get` — reuse them.
8. **Isolation** — the root `tests/conftest.py` autouse `_isolate_home` fixture redirects
   `$HOME` to a tmp dir; every new test keeps all writes inside `tmp_path`.
9. **Skips** — `pytest.mark.skipif` for integration tests with unavailable external
   dependencies (not needed here — network is always mocked).

### C. Linters and formatters — enforced at every development stage and every local commit

1. **ruff is the project's linter AND formatter.** Configuration lives in `pyproject.toml`:
   `[tool.ruff]` (target `py310`, `line-length = 120`, `src = ["goga"]`), the full lint
   rule selection (`E,W,F,I,N,UP,B,SIM,PL,PLR,C4,DTZ,PT,ARG,RUF,PTH,C90`), mccabe
   `max-complexity = 10`, test-specific per-file-ignores, and `[tool.ruff.format]`
   (double quotes, space indent, LF endings). The convention's canonical commands are
   `pytest tests/ -x` and `ruff check <src>/`.
2. **Per-task gate (ralphex STEP 7 — LINT, every coding task):** `ruff check goga/` must
   report zero errors, and `ruff format` must be applied to every file the task touched
   (source and test files alike — the convention assigns ruff both roles for test code).
   Prefer decomposition when `C901` (complexity > 10) triggers; the existing
   `# noqa: C901` on `_install_tool_skills` is precedent — do not add new suppressions
   without cause.
3. **Per-commit gate (local commits):** a local commit is allowed ONLY after, in order:
   `ruff check goga/` is clean, the touched files are `ruff format`-ed, and the task-scope
   test run (`pytest tests/connect tests/commands/test_connect.py -x`) is green. Never
   commit red, unformatted, or untested code. ralphex makes the automatic per-task commit
   only after its validation passes — keep that invariant for any manual intermediate
   commit.
4. **Plan-level gate:** the full suite `pytest tests/ -x` green, `ruff check goga/` clean,
   facade import checks pass, and `goga lint` reports 0 errors (baseline: 94 cells,
   0 errors).

### D. REPL development cycle rules (structuring the workflow)

The convention practice is the declared source for "Organizing the REPL development cycle"
(`.goga/config.yml` and both CODEMANIFESTs' global annotations). Every coding task in this
plan executes inside a REPL-driven loop with continuous interactive evaluation, hot
reloading, and mandatory migration of validated code into source files:

1. **Continuous interactive evaluation.** Each coding task opens and keeps an interactive
   Python session inside the project virtualenv (`python -i` / IPython). Every behavior is
   evaluated immediately in-session against a sandbox: a temporary `$HOME`, tmp source
   trees, and `requests.get` stubbed at the import point — the real `~/.goga` and real
   agent directories are NEVER touched from the REPL. The session mirrors the test
   isolation rules of section B (same mock/boundary discipline).
2. **Hot reloading.** After every source edit, reload the changed module in-session —
   `importlib.reload(goga.connect.connect)` (and re-import the updated names; re-import
   `goga.commands.connect.connect` for the click layer) — instead of restarting the
   session. Re-run the interactive probe after each reload to observe the edit's effect,
   and keep the session alive across the task so crafted state (registry YAML, fake agent
   trees, source dirs) is reused between iterations.
3. **Code migration to source files.** The REPL is a scratchpad, never the deliverable.
   Code validated interactively is migrated into the declared `location` files
   (`goga/connect/connect.py`, `goga/commands/connect/connect.py`) with Google docstrings,
   type hints, relative intra-package imports, and blank-line block formatting — then
   passes the ruff gates of section C. No behavior may exist only in a session. After
   migration, re-evaluate the scenario in the reloaded session to confirm parity between
   the REPL finding and the committed code.
4. **From REPL to tests.** Expectations discovered or confirmed in the REPL are codified
   as the task's logic tests (assertions mirror the interactively observed behavior), so
   every REPL finding ends as permanent regression coverage. A REPL experiment is never a
   substitute for a committed test.

---

## Facts

- The facade `goga/connect/__init__.py` exposes `__all__ = ["connect", "install_pipelines",
  "resync_registered_agents"]`; `goga/commands/connect/__init__.py` exposes `connect` —
  both stay unchanged (no new public names; helpers are private).
- Current business signature: `connect(agents: list[str], force_overwrite: bool = False) -> int`
  (`goga/connect/connect.py:308`). Current CLI callback:
  `connect(ctx, agents, force_overwrite)` with `agents` a REQUIRED click argument.
- Existing private helpers in `goga/connect/connect.py`: `_resolve_target_dir`,
  `_get_source_dir`, `_download_dsl_spec`, `_cleanup_goga_skills`, `_print_summary`,
  `_install_tool_skills(target, force_overwrite) -> list[str]` (carries `# noqa: C901`),
  `_install_central(goga_home, source, force_overwrite) -> tuple[list[str], list[str]]`,
  `_safe_symlink`, `_purge_commands_goga`, `_create_agent_symlinks`,
  `_write_connect_registry(goga_home, agents, force_overwrite)`, `_validate_agents`,
  `_home_override`.
- `tests/connect/conftest.py` provides `agent_resources`, `mock_requests_response`, and
  `connect_ctx(source, home, agents, **kwargs)` — the helper already forwards `**kwargs`,
  so `skills=[...]` and `force_overwrite=` pass through unchanged; `Path.home`,
  `_get_source_dir` and `requests.get` are mocked, keeping every write inside `tmp_path`.
- The root `tests/conftest.py` has an autouse `_isolate_home` fixture redirecting `$HOME`
  to `tmp_path/.pytest_home` — a bare `connect(agents=[])` in tests reads a MISSING
  registry (hint path), never the developer's real one.
- `tests/commands/test_connect.py` imports `connect as connect_handler` (business) and the
  command module `_cmd_connect_module`; established CLI test pattern:
  `CliRunner().invoke(app, [...])` + `mock.patch.object(_cmd_module, "connect_logic")`.
- Stale pins that currently pass against the old surface (all must be updated in place):
  `tests/connect/test_contract.py::TestInstallContract::test_connect_has_correct_signature`
  (params `["agents", "force_overwrite"]`), `::test_connect_agents_param_is_list_str`
  (`list[str]`), `::test_connect_agents_default_is_none` (`Parameter.empty`);
  `tests/connect/test_install.py::TestConnectSignatureContract::test_connect_has_two_parameters`,
  `::test_agents_default_is_empty`, `::test_param_and_return_annotations`;
  `tests/connect/test_connect_pipelines.py::TestConnectPipelinesContract::test_connect_signature_unchanged`;
  `tests/commands/test_connect.py::TestFacadeAvailability::test_connect_agents_is_required`
  (`required is True`);
  `tests/integration/test_integration_split.py::TestInstallDelegation::
  test_install_delegates_to_connect_logic` (asserts `call_args[0][0] == ["claude"]`),
  `::test_install_delegates_with_multiple_agents` (asserts `call_args[0][0] ==
  ["claude", "codex"]`), and `::TestAllCommandsDelegationViaApp::
  test_install_via_app_delegates` (asserts `mock_logic.call_args[0][0] == ["claude"]`)
  — all three pin the OLD positional call convention `connect_logic(list(agents),
  force_overwrite=...)`; the new keyword-form call makes `call_args[0]` empty →
  `IndexError` (plan-review finding; not listed by the design).
- Two message-pinned no-agents tests exist: `tests/connect/test_install.py::
  TestConnectLogicNegative::test_connect_empty_agents_returns_error` (asserts the OLD
  "at least one agent" wording — will fail with the new hint unless updated) and
  `tests/commands/test_connect.py::TestLogicPositive::test_install_no_agents`
  (`connect_handler([])`, asserts only `exit_code != 0` — to be upgraded to pin the new hint).
- `pyproject.toml` declares test extras (`pytest>=8.0`, `pytest-cov>=5.0`, `ruff>=0.15.0`)
  and the full ruff configuration (see Mandatory Rules C.1); `tool.pytest.ini_options` sets
  `testpaths = ["tests"]`, `addopts = "-v --tb=short"`.
- `goga lint` baseline: 94 cells, 0 errors.
- Environment: the goga Docker image ships a root-owned `/opt/goga` virtualenv with the
  package installed; passwordless sudoers allows `pip install`/`pip uninstall` as root
  (HOME preserved). Test tooling may be absent from `/opt/goga` — Task 1 ensures a venv
  with `-e ".[test]"` (convention: create the virtualenv if missing;
  `SETUPTOOLS_SCM_PRETEND_VERSION` fallback per the Dockerfile if setuptools-scm cannot
  resolve a version).
- `resync_registered_agents` treats a malformed registry as a hard non-zero failure; the
  NEW `_read_registry` used by `connect` is deliberately tolerant (malformed → `{}` →
  hint + exit 1) — an intentional, design-approved difference between the two readers.

## Gap Analysis

- **Missing contract behavior (business)**: optional `agents` (None/empty → no-agents
  re-apply mode with banner, per-agent recorded force, D1 recursion, D2 only-True-override,
  D3 recorded-name validation); `skills` parameter (resolution, validation, wholesale-replace
  persistence); custom-skill installation step 5.6; validation-before-mutation ordering.
- **Missing helpers**: `_read_registry` (tolerant), `_install_custom_skills` (mirrors
  `_install_tool_skills`); extensions of `_write_connect_registry` (skill_sources
  replace-or-untouched via `None` sentinel) and `_install_central` (thread
  `skill_sources`, merge custom skill names).
- **Missing contract behavior (CLI)**: optional positional `agents` (`nargs=-1` without
  `required=True`); repeatable `--skills` (`multiple=True`, `click.Path(path_type=Path)`,
  NO `exists=` checks); tuple→None/list conversions; exit-code propagation unchanged.
- **API mismatches**: all seven business signature pins and the CLI `required` pin assert
  the old surface (inventory in Facts) — they fail the moment the signature changes and
  must be updated in the SAME tasks (TDD: update first, watch fail, implement, watch pass).
- **Test coverage gaps**: no tests for custom skills, no-agents mode, skills validation,
  registry replace/untouched semantics, relative-path resolution, resync×custom-skills
  compatibility; two message-pinned tests assert the old/weak diagnostic.
- **Existing code that can be reused**: the whole `_install_central` pipeline
  (purge/copy/download/tool-skills), `_create_agent_symlinks` (custom skills need NO
  activation changes — they are ordinary `goga-*` entries), `install_pipelines`,
  `resync_registered_agents`, all conftest fixtures, the `_home_override` context manager.
- **Not gaps (verified current)**: the three cell-level `.usages/` files — no updates
  needed; facades — unchanged; CODEMANIFESTs — already changed upstream, read-only here.
- **Missing visibility in workspace or git**: none — all target files are tracked; the
  working tree already carries the CODEMANIFEST/`.usages` changes this plan implements
  against (`git diff --stat`: 5 files, contracts + usages only).

---

## Tasks

> **Package ordering rule**: coding tasks for each package are completed before starting the
> next. Within each coding task, contract tests are written first (TDD workflow). Order:
> `goga/connect` (Task 2) → `goga/commands/connect` (Task 3) → integration (Task 4).
>
> **Mandatory Rules apply to every task** (style A, tests B, lint/format gates C, REPL cycle D).
> Tasks reference the design document `.goga/history/2026/connect-project-skills/design.md`
> as the verified knowledge source; algorithm blocks and test specifications below are
> transferred from it verbatim.

### Task 1: Development environment, baseline, shared registry fixture (infrastructure)

Prepare the execution environment and the shared test fixture used by Tasks 2 and 4. No
production code changes. The project virtualenv must exist with test extras per the
convention ("Execute all code within a virtualenv environment — create it if missing");
the image's `/opt/goga` venv ships the installed package but may lack pytest/ruff.

**Usages relevant to this task:**
- `convention` (Mandatory Rules A.2, B.1–B.3, C, D): virtualenv + `.[test]` extras; fixture
  placement in `tests/connect/conftest.py`; ruff for test code; REPL session for the task.
- `beautiful_yaml`: the fixture writes `connect.yml` with the canonical dump settings
  (`sort_keys=False, default_flow_style=False, allow_unicode=True, indent=2`).

**CRITICAL: `CODEMANIFEST` files — read-only contract definitions. Do NOT modify them. If implementation does not match the contract, fix the implementation — never fix the contract.**

- [x] Ensure the project virtualenv: reuse `/opt/goga` if it already provides `pytest`,
  `ruff` and an importable `goga`; otherwise create a venv (e.g. `python3 -m venv .venv`)
  and install `-e ".[test]"` (export `SETUPTOOLS_SCM_PRETEND_VERSION=0.0.0` if
  setuptools-scm cannot resolve a version; inside the goga Docker image `sudo pip install`
  is permitted by the documented sudoers rule)
- [x] Verify the toolchain in the active venv: `pytest --version` and `ruff --version` run
  clean; `python -c "from goga.connect import connect"` succeeds (facade importable)
- [x] Record the baseline: `pytest tests/connect tests/commands/test_connect.py -x` — all
  green on the OLD surface (the stale pins currently pass; any red here must be fixed
  before proceeding — it is pre-existing breakage, not this plan's scope)
- [x] Record the lint baseline: `ruff check goga/` — zero errors
- [x] Add a local fixture `connect_yml` to `tests/connect/conftest.py`: a factory that
  takes `(home: Path, registry: dict)` (or `(home, agents: dict, skill_sources: list | None)`),
  creates `<home>/.goga/` when missing, and writes `connect.yml` via `yaml.dump` with the
  `beautiful_yaml` settings; Google-style docstring; reuse it from Tasks 2 and 4 instead of
  duplicating registry setup in every test
- [x] Open the task's REPL session (Mandatory Rules D.1) and interactively verify the new
  fixture against a `tempfile` home: write a registry with `agents` + `skill_sources`,
  `yaml.safe_load` it back, confirm the dash-list serialization of absolute paths — then
  leave the validated fixture in `conftest.py` (migration D.3: nothing stays REPL-only)
- [x] Verify: `pytest tests/connect/test_resync.py tests/connect/test_install.py -x` still
  green (the conftest change breaks nothing) and `ruff check tests/connect/conftest.py`
  clean; apply `ruff format` to the touched file (gate C.2)
- [x] Lint: `ruff check goga/ tests/connect/conftest.py` — fix formatting if necessary

### Task 2: Business routine `connect` — signature, no-agents mode, custom skills (TDD coding)

Implement the full business contract in `goga/connect/connect.py` (cell `goga/connect`,
`location: connect.py`). Covers contract entity `connect`; introduces private helpers
`_read_registry` and `_install_custom_skills`; extends `_write_connect_registry` and
`_install_central`. `resync_registered_agents` and `install_pipelines` code stays unchanged.
Facade `goga/connect/__init__.py` stays unchanged.

**Usages relevant to this task:**
- `convention` (Mandatory Rules A, B, C, D — binding for every step below).
- `connect_yml_schema`: registry structure and semantics — `agents` map + `skill_sources`
  list; per-call entry updates; wholesale replace; absolute paths recorded at invocation;
  disappeared sources stay recorded; atomic tmp+rename write; readers tolerate absent keys.
- `beautiful_yaml`: canonical `yaml.dump` in `_write_connect_registry` (both the 3.2
  pre-record and step 8).
- `requests`: step 5.4 `_download_dsl_spec` — UNCHANGED code path; keep
  `requests.get(DSL_SPEC_URL, timeout=30)` → `raise_for_status()` → write bytes, network
  failure wrapped into `OSError` → exit 1.

**Design decisions binding this task** (from the reviewed design):
- **D1** — no-agents mode recurses into explicit-mode `connect(agents=[name], …)` calls
  (depth 1); inner calls never print the banner, so exactly one banner per run.
- **D2** — force override rule: only a passed `True` overrides; the CLI flag cannot
  express override-to-False.
- **D3** — recorded-name validation: an unsupported name in `connect.yml` is a clean
  pre-mutation error (corrupt registry content fails fast), symmetric with the explicit path.
- **D6** — relative `skills` paths resolve via `Path.resolve()` against the caller's cwd.
- **D8** — destination naming `goga-<dirname>` never double-prefixes an existing `goga-`.
- Defensive no-agents plan construction (design-review fix 1):
  `bool(entry.get("force_overwrite", False)) if isinstance(entry, dict) else False`.

**Algorithm (verbatim from the design — the implementation blueprint):**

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

**`_install_custom_skills` (new private helper — verbatim from the design):**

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

**`_read_registry` (new private helper):** read text → `yaml.safe_load` → non-dict or
`OSError`/`yaml.YAMLError` → return `{}` for resolution purposes (the no-agents mode then
sees an empty agents map → hint + exit 1). Deliberately distinct from
`resync_registered_agents`' strict parse (there, silence would hide corruption after a
package change; here, the direct user gets the explicit hint).

**`_write_connect_registry` (extension):** as today (read-or-`{}` → set per-agent entries →
preserve others) plus `IF skill_sources is not None: registry["skill_sources"] = [str(p)
for p in skill_sources]` (wholesale replace; key ordering `agents` then `skill_sources`
follows insertion order and `beautiful_yaml`'s `sort_keys=False`). `None` → the recorded
list, including a legacy registry without the key, is left untouched. Write stays
tmp-file + `os.replace`.

**Cross-cutting concerns (from the design):** all diagnostics via
`print(..., file=sys.stderr)`; exit-code contract strictly 0/1; per-agent and per-skill
failures continue the loop with first-failure aggregation; symlink `OSError` is caught and
reported; no logging framework; no caching; atomic tmp+rename keeps the registry
crash-consistent.

**Errors/edge cases to honor (from the design):** `agents=[]` ≡ `agents=None` (no-agents
mode); non-dict registry entry or entry missing `force_overwrite` → False; no-agents +
`--skills` + missing registry → the 1.2 hint wins; no-agents + per-agent failure →
skill_sources pre-record persists, loop continues, first non-zero returned; registry with
only `skill_sources` → hint, exit 1; source with zero valid skills → warnings only; a
source path that is a file (hand-edited registry) → treated as disappeared → warning.

**CRITICAL: `CODEMANIFEST` files — read-only contract definitions. Do NOT modify them. If implementation does not match the contract, fix the implementation — never fix the contract.**

- [ ] **STEP 0 (DECLARATION)**: declare this task; open the REPL session per Mandatory
  Rules D.1 (virtualenv, sandbox `$HOME`, tmp `agent_resources`-style tree,
  `requests.get` stubbed) and keep it for the whole task
- [ ] **STEP 1 (CONTRACT TESTS — updated first, they must FAIL against the old code)**:
  update the stale business signature pins in place with the exact new expectations —
  `tests/connect/test_contract.py::TestInstallContract`:
  `test_connect_has_correct_signature` → params `["agents", "force_overwrite", "skills"]`;
  `test_connect_agents_param_is_list_str` → `hints["agents"] == list[str] | None`;
  `test_connect_agents_default_is_none` → default `is None` (was `Parameter.empty`);
  `tests/connect/test_install.py::TestConnectSignatureContract`:
  `test_connect_has_two_parameters` → params `["agents", "force_overwrite", "skills"]`
  (rename to reflect three params); `test_agents_default_is_empty` → renamed
  `test_connect_agents_default_is_none`, default `is None`;
  `test_param_and_return_annotations` → `hints["agents"] == list[str] | None`,
  `hints["skills"] == list[Path] | None`, `hints["force_overwrite"] is bool`,
  `hints["return"] is int`;
  `tests/connect/test_connect_pipelines.py::TestConnectPipelinesContract::
  test_connect_signature_unchanged` → `parameters == ["agents", "force_overwrite",
  "skills"]`, `force_overwrite` default stays `False`
- [ ] Verify the pins fail: `pytest tests/connect/test_contract.py
  tests/connect/test_install.py::TestConnectSignatureContract
  tests/connect/test_connect_pipelines.py -x` — signature tests RED (expected at this stage)
- [ ] **STEP 2 (IMPLEMENTATION via the REPL cycle — Mandatory Rules D.2/D.3)**: change the
  business signature to exactly
  `connect(agents: list[str] | None = None, force_overwrite: bool = False, skills: list[Path] | None = None) -> int`;
  develop each piece interactively (hot-reload `goga.connect.connect` after every edit;
  probe against the sandbox home), then migrate into `goga/connect/connect.py`:
- [ ] Implement `_read_registry` (tolerant reader, per the spec above)
- [ ] Implement step 1 — plan resolution: explicit-name validation via `AGENT_DIRS`
  (reuse the `_validate_agents` successor logic); no-agents branch with hint
  `Error: no agents are registered in ~/.goga/connect.yml — pass an agent explicitly (e.g. goga connect claude)`,
  D3 recorded-name validation (`Error: unsupported agent '<name>' in connect.yml`), and the
  defensive D2 force resolution
- [ ] Implement step 2 — skills resolution: `p.resolve()` per path (D6), `is_dir()` gate
  (`Error: --skills source not found or not a directory: <p>`), `sources_update` None
  sentinel vs `effective_sources` from the recorded registry
- [ ] Implement step 3 — no-agents execution: banner
  `Re-syncing <N> registered agent(s): <comma-joined names>` (byte-identical form to
  `resync_registered_agents`), 3.2 replace-only pre-record via
  `_write_connect_registry(home, agents=[], force_overwrite=False, skill_sources=…)`,
  D1 recursion with effective force, first-non-zero aggregation
- [ ] Implement steps 4–7 flow with `_install_central(goga_home, source, force_overwrite,
  skill_sources=effective)` (source-assets check at step 4, BEFORE `goga_home.mkdir`,
  after skills resolution — design-review fix 2); keep 5.1–5.5 unchanged
- [ ] Implement `_install_custom_skills` exactly per the verbatim pseudo-code above
  (per-source `TRY/EXCEPT (OSError, shutil.Error)` guard — design-review fix 3; warning
  text of the failed source names the source; remaining entries of the failed source are
  skipped, other sources proceed) and wire it as step 5.6, merging returned names into the
  skills list for `_print_summary`
- [ ] Extend `_write_connect_registry` with the `skill_sources` parameter
  (replace-when-not-None, untouched-when-None) keeping atomic tmp+`os.replace` and
  `beautiful_yaml` dump settings
- [ ] Docstrings + formatting pass: Google style with `Args`/`Returns` for `connect` and
  the helpers; blank-line logical blocks; relative imports unchanged; REPL parity check —
  re-run the interactive probes against the reloaded module
- [ ] **STEP 3 (INTERFACE VERIFICATION)**: `pytest tests/connect/test_contract.py
  tests/connect/test_install.py::TestConnectSignatureContract
  tests/connect/test_connect_pipelines.py -x` — all updated pins GREEN
- [ ] **STEP 4 (LOGIC TESTS)**: create `tests/connect/test_custom_skills.py` and
  `tests/connect/test_no_agents.py` (mirror structure, `tmp_path` for all filesystem I/O,
  `convention` naming `test_<what>_<scenario>`, class grouping; reuse `agent_resources`,
  `connect_ctx`, `mock_requests_response`, and the Task-1 `connect_yml` fixture) with the
  scenarios specified below (verbatim from the design's Test Stack Trace)
- [ ] **STEP 5 (DEBUGGING)**: `pytest tests/connect tests/commands/test_connect.py -x` —
  fix implementation code until all tests pass (do NOT fix test code to make it pass;
  design-review-fixed expectations are normative)
- [ ] **STEP 6 (CONTRACT RE-VERIFICATION)**: facade `from goga.connect import connect`
  importable; `__all__` unchanged; signature exactly
  `(agents: list[str] | None = None, force_overwrite: bool = False, skills: list[Path] | None = None) -> int`;
  exit codes strictly 0/1; validation gates 1–2 run before `goga_home.mkdir(...)` on every
  path; `resync_registered_agents` code untouched
- [ ] **STEP 7 (LINT)**: `ruff check goga/` zero errors; `ruff format` applied to
  `goga/connect/connect.py` and the touched test files; decompose if `C901` triggers
  (prefer decomposition over `noqa`)
- [ ] **STEP 8 (COMPLETION)**: mark this task's checkboxes; commit gate per Mandatory
  Rules C.3 (lint clean + scope tests green before the local commit)

**Logic-test scenarios for STEP 4 (verbatim specifications from the design):**

`tests/connect/test_custom_skills.py` — custom-skill installation (explicit-agents path):

- `test_custom_skills_installs_each_valid_subdir` — Setup: `agent_resources` tree;
  `home = tmp_path/"home"`; source dir `tmp_path/"src"` with `my-skill/SKILL.md` ("# mine")
  and `other/SKILL.md`. Input: `connect_ctx(source, home, ["claude"], skills=[src])`.
  Trace: `_install_custom_skills` installs `goga-my-skill` and `goga-other` (copytree);
  `_create_agent_symlinks("claude", …)` symlinks `goga-my-skill`. Assert: `exit_code == 0`;
  `(home/".goga"/"skills"/"goga-my-skill"/"SKILL.md").read_text() == "# mine"`;
  `(home/".claude"/"skills"/"goga-my-skill").is_symlink()`;
  registry `skill_sources == [str(src.resolve())]`. (Pins: discovery by `SKILL.md`,
  `goga-<dirname>` naming, central install + symlink delivery, absolute persistence.)
- `test_custom_skills_no_double_prefix_for_goga_named_dir` — Setup: source dir with
  `goga-extra/SKILL.md`. Input: `connect_ctx(source, home, ["claude"], skills=[src])`.
  Assert: `exit_code == 0`; `(home/".goga"/"skills"/"goga-extra"/"SKILL.md").is_file()`;
  `not (home/".goga"/"skills"/"goga-goga-extra").exists()`. (Requirement "never
  double-prefixing".)
- `test_custom_skills_reinstalled_from_recorded_sources_on_later_connect` — Setup: first
  call registers `skills=[src]` (src has `my-skill/SKILL.md`). Input: second call
  `connect_ctx(source, home, ["claude"])` (no `skills`). Assert: `exit_code == 0`; skill
  present after the second run (purge compensated by reinstall);
  `registry["skill_sources"] == [str(src.resolve())]` (still exactly one entry).
- `test_skills_missing_path_exits_before_any_install` — Setup: valid `agent_resources`;
  `skills=[tmp_path/"nope"]`. Input: `connect_ctx(source, home, ["claude"],
  skills=[nope])`. Assert: `exit_code == 1`; `"nope" in captured.err`;
  `"not a directory" in captured.err`; `not (home/".goga").exists()`.
- `test_skills_file_path_is_rejected` — Setup: `skills=[tmp_path/"afile.md"]` where
  `afile.md` is a regular file. Assert: `exit_code == 1`; path named in stderr; nothing
  installed. (The is-dir half of the validation rule.)
- `test_custom_skill_subdir_without_skill_md_skipped_with_warning` — Setup: source with
  `good/SKILL.md` and `bad/notes.txt` (no SKILL.md). Assert: `exit_code == 0`;
  `"SKILL.md" in captured.err` (warning); `goga-good` installed; `goga-bad` absent.
- `test_custom_skill_source_with_no_valid_skills_is_warning_only` — Setup: source dir
  containing only `notaskill/README.md`. Assert: `exit_code == 0`; warning in stderr; no
  `goga-*` from that source; registry still records the source.
- `test_disappeared_recorded_source_warns_and_stays_recorded` — Setup: first call
  registers `skills=[src]`; then `shutil.rmtree(src)`. Input: `connect_ctx(source, home,
  ["claude"])` (no skills arg). Assert: `exit_code == 0`; `"no longer exists" in
  captured.err`; `registry["skill_sources"] == [str(src.resolve())]` (unchanged record).
- `test_custom_skill_collision_with_internal_skill` — Setup: source with `cell/SKILL.md`
  ("hijack") — internal `goga-cell` exists. Without force → exit 0, warning,
  `goga-cell/SKILL.md` still the internal content; re-registering with
  `force_overwrite=True` → content == "hijack". (Internal wins by default; conflict rules
  mirror tool skills.)
- `test_custom_skill_collision_between_two_sources` — Setup: `src_a/dup/SKILL.md` ("A"),
  `src_b/dup/SKILL.md` ("B"). Input: `connect_ctx(source, home, ["claude"],
  skills=[src_a, src_b])`. Assert: exit 0; warning; `goga-dup/SKILL.md` == "A" (first
  wins); with force: == "B" (later overwrites).
- `test_custom_skill_named_tool_prefix_lands_in_tool_namespace` — Setup: source with
  `tool-demo/SKILL.md`. Assert: `(home/".goga"/"skills"/"goga-tool-demo"/"SKILL.md").is_file()`.
  (Accepted risk: `tool-<x>` dirs enter the tool namespace; ordinary conflict rules.)
- `test_registry_skill_sources_replaced_wholesale_and_untouched` — Setup: record `[src_a]`
  first. Input: (a) `skills=[src_b, src_c]` → replace; (b) no skills → untouched;
  (c) `skills=[]` → untouched. Assert: (a) `skill_sources == [str(b), str(c)]` (replace,
  no merge); (b) preserved; (c) empty is not a clear (not-representable-empty-replacement
  constraint).
- `test_relative_skills_path_resolved_against_cwd` — Setup: `monkeypatch.chdir(tmp_path)`;
  source at `tmp_path/"rel-src"` with `s/SKILL.md`. Input:
  `connect_ctx(source, home, ["claude"], skills=[Path("rel-src")])`. Assert: exit 0;
  `registry["skill_sources"] == [str(tmp_path/"rel-src")]` (absolute).

`tests/connect/test_no_agents.py` — no-agents re-apply mode:

- `test_no_agents_reapplies_each_registered_agent_with_own_force` — Setup: registry
  `agents: {claude: {force_overwrite: false}, codex: {force_overwrite: true}}`. Input:
  `connect_ctx(source, home, [])`. Assert: `exit_code == 0`; stderr contains
  `"Re-syncing 2 registered agent(s): claude, codex"`; both `.claude` and `.codex` skill
  trees exist; registry forces unchanged (false/true).
- `test_no_agents_force_overwrite_overrides_recorded_values` — Setup: registry
  `agents: {claude: {force_overwrite: false}}`. Input: `connect_ctx(source, home, [],
  force_overwrite=True)`. Assert: `exit_code == 0`;
  `registry["agents"]["claude"]["force_overwrite"] is True` after the run.
- `test_no_agents_with_skills_prerecords_source_list` — Setup: registry with `claude`; new
  source dir `src2` with `fresh/SKILL.md`. Input: `connect_ctx(source, home, [],
  skills=[src2])`. Assert: `exit_code == 0`;
  `registry["skill_sources"] == [str(src2.resolve())]`;
  `(home/".goga"/"skills"/"goga-fresh"/"SKILL.md").is_file()`. (Step 3.2: the pre-record
  makes each per-agent application read the NEW list.)
- `test_no_agents_missing_registry_hints_and_exits_clean` — Setup: `home` with NO
  `connect.yml`. Input: `connect_ctx(source, home, [])`. Assert: `exit_code == 1`;
  `"pass an agent explicitly" in captured.err`; `not (home/".goga").exists()`;
  `not (home/".claude").exists()`. (Strongest validation-before-mutation guard.)
- `test_no_agents_empty_agents_map_hints_and_exits` — Setup: `connect.yml` containing only
  `skill_sources: [/x]`. Assert: `exit_code == 1`; hint in stderr; no `~/.goga/skills`
  created.
- `test_no_agents_malformed_registry_hints_and_exits` — Setup: `connect.yml` content
  `"agents: [unclosed"` (invalid YAML). Trace: `_read_registry` catches `yaml.YAMLError` →
  `{}` → empty map → hint → return 1 before `mkdir`/purge. Assert: `exit_code == 1`;
  `"pass an agent explicitly" in captured.err`;
  `not (home/".goga"/"skills").exists()`. (Pins the tolerant `_read_registry` contract,
  distinct from resync's strict parse — design-review fix 5.)
- `test_no_agents_with_invalid_skills_and_missing_registry_emits_agent_hint` — Setup: no
  registry; `skills=[nope]`. Assert: `exit_code == 1`; the AGENT hint (not the skills
  error) in stderr — step 1 wins (deterministic ordering incl. combined skills usage).
- `test_no_agents_unsupported_recorded_agent_exits_before_mutation` — Setup: registry
  `agents: {claude: …, unknown: …}`. Assert: `exit_code == 1`;
  `"unsupported agent" in captured.err`; `not (home/".claude").exists()`. (D3.)
- `test_no_agents_non_dict_entry_defaults_force_false` — Setup: registry
  `agents: {claude: true, codex: {}}` (non-dict entry; dict entry missing the key).
  Trace: plan force — `claude` non-dict → False; `codex` `.get("force_overwrite", False)`
  → False; recursion applies both with force=False; step 8.2 persists False for both.
  Assert: `exit_code == 0`; both `.claude` and `.codex` skill trees exist;
  `registry["agents"]["claude"]["force_overwrite"] is False`;
  `registry["agents"]["codex"]["force_overwrite"] is False`. (Design-review fix 1 —
  prevents `AttributeError`/`KeyError` on a hand-edited registry.)

Message-pin updates in existing files (same STEP 4):

- `tests/connect/test_install.py::TestConnectLogicNegative::test_connect_empty_agents_returns_error`
  — keep calling `connect(agents=[])` (autouse `_isolate_home` makes the registry missing);
  update the assertion from `"at least one agent"` to the new hint substring
  `"pass an agent explicitly"`; rename to `test_connect_empty_agents_hints_and_returns_error`
  (or successor name per `convention` naming).
- `tests/commands/test_connect.py::TestLogicPositive::test_install_no_agents` — the
  design's `test_install_no_agents_message_updated` successor: `connect_handler([])`
  against an empty HOME must assert `exit_code == 1` AND stderr contains the new hint
  (the old test asserted only non-zero; the upgrade pins the diagnostic so the hint cannot
  silently regress).

### Task 3: CLI wrapper `connect` — optional agents and repeatable `--skills` (TDD coding)

Implement the CLI contract in `goga/commands/connect/connect.py` (cell
`goga/commands/connect`, `location: connect.py`). Thin wrapper: parse, convert, delegate,
propagate. No validation, no registry access on the CLI side. The command module imports
`connect AS connect_logic` from `goga/connect` (already in place).

**Usages relevant to this task:**
- `click`: optional positional via `@click.argument("agents", nargs=-1)` (required dropped);
  `--skills` via `@click.option("--skills", "skills", multiple=True,
  type=click.Path(path_type=Path))` — deliberately NO `exists=True` (a usage error would
  exit 2 and break the domain's 0/1 contract); `ctx.exit(exit_code)`; absent `multiple=`
  option yields `()` — emptiness is tested against the tuple, never against `None`.
- `convention` (Mandatory Rules A, B, C, D; in particular A.8 for the callback docstring).

**Algorithm (verbatim from the design):**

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

Callback signature (exact, per CODEMANIFEST):
`connect(ctx, agents: tuple[str, ...], force_overwrite: bool = False, skills: tuple[Path, ...]) -> None`.
Errors: none owned — every failure is the business logic's exit code. Edge case:
`goga connect` with no args at all → `agents=None` → no-agents mode. Docstring: concise
summary line; `\b` `Examples:` block including the no-args re-apply and `--skills` forms;
NO `Args`/`Returns`/`Raises` (rendered verbatim as `--help` per the `convention` practice).

**CRITICAL: `CODEMANIFEST` files — read-only contract definitions. Do NOT modify them. If implementation does not match the contract, fix the implementation — never fix the contract.**

- [ ] **STEP 0 (DECLARATION)**: declare this task; open the REPL session (D.1) — import the
  command module, keep a sandbox home; verify the current required-argument behavior first
- [ ] **STEP 1 (CONTRACT TESTS — updated first, must FAIL against the old command)**:
  in `tests/commands/test_connect.py::TestFacadeAvailability` flip
  `test_connect_agents_is_required` → `test_connect_agents_is_optional`
  (`agents_param.required is False`); add `--skills` surface pins: `"skills"` present in
  the command's params, `skills_param.multiple is True`, `skills_param.type` is a
  `click.Path` with `path_type=Path` and NO existence check (`exists` falsy);
  in `tests/integration/test_integration_split.py` update the three delegation
  assertions that pin the old positional call convention to the keyword form:
  `TestInstallDelegation::test_install_delegates_to_connect_logic` →
  `call_args.kwargs["agents"] == ["claude"]`,
  `TestInstallDelegation::test_install_delegates_with_multiple_agents` →
  `call_args.kwargs["agents"] == ["claude", "codex"]`,
  `TestAllCommandsDelegationViaApp::test_install_via_app_delegates` →
  `mock_logic.call_args.kwargs["agents"] == ["claude"]` (the new callback calls
  `connect_logic(agents=..., force_overwrite=..., skills=...)` with keywords only, so
  the positional `call_args[0][0]` assertions would raise `IndexError`)
- [ ] Verify the pins fail: `pytest tests/commands/test_connect.py -x` — command-surface
  tests RED (expected at this stage)
- [ ] **STEP 2 (IMPLEMENTATION via the REPL cycle)**: apply the decorator/callback change
  exactly per the verbatim algorithm (drop `required` from the argument, add the
  `--skills` option, add the tuple→None/list conversions, delegate via
  `connect_logic(…)` and `ctx.exit(exit_code)`); hot-reload
  `goga.commands.connect.connect` after each edit and probe interactively (invoke through
  the click command object in-session); migrate the validated code with the help-rendered
  docstring (summary + `\b` Examples: no-args re-apply, `--skills`, force override)
- [ ] **STEP 3 (INTERFACE VERIFICATION)**: `pytest tests/commands/test_connect.py -x` —
  command-surface pins GREEN; interface alignment with `connect_logic`'s signature
  (parameter names and types match exactly: `list[str] | None` / `list[Path] | None`)
- [ ] **STEP 4 (LOGIC TESTS)**: add to `tests/commands/test_connect.py` (established
  pattern: `CliRunner` + `mock.patch.object(_cmd_module, "connect_logic")` for pure
  delegation checks):
  - `test_cli_no_agents_delegates_none` — Setup: mocked `connect_logic` returning 0.
    Input: `CliRunner().invoke(app, ["connect"])`. Assert: `result.exit_code == 0`;
    `call_args.kwargs["agents"] is None`; `kwargs["skills"] is None`. (Empty-tuple→None.)
  - `test_cli_skills_option_collects_paths_in_order` — Setup: mocked `connect_logic`.
    Input: `invoke(app, ["connect", "claude", "--skills", str(a), "--skills", str(b)])`.
    Assert: `kwargs["skills"] == [Path(a), Path(b)]` (order preserved); exit 0.
  - `test_cli_does_not_validate_skills_paths` — Setup: mocked `connect_logic`
    returning 1. Input: `invoke(app, ["connect", "claude", "--skills",
    "/definitely/missing"])`. Assert: `result.exit_code == 1` (NOT click's usage-error 2);
    `connect_logic` called once with the unchecked path. (Guards the exit-code contract
    against a `click.Path(exists=True)` regression.)
  - Plus the `test_install_no_agents` message upgrade already landed in Task 2's STEP 4 —
    confirm it passes through the real command path here
- [ ] **STEP 5 (DEBUGGING)**: `pytest tests/connect tests/commands/test_connect.py -x` —
  all green; fix implementation code, not test code
- [ ] **STEP 6 (CONTRACT RE-VERIFICATION)**: thin-wrapper constraints hold — no
  validation, no registry access in the command layer; exit codes propagate 0/1 (no
  click usage-error 2 for bad `--skills` paths); `goga/commands/connect/__init__.py`
  unchanged; business logic untouched by this task
- [ ] **STEP 7 (LINT)**: `ruff check goga/` zero errors; `ruff format` applied to
  `goga/commands/connect/connect.py` and `tests/commands/test_connect.py`
- [ ] **STEP 8 (COMPLETION)**: mark checkboxes; commit gate per Mandatory Rules C.3

### Task 4: Integration test — re-sync custom-skill reinstall + full validation (integration tests)

Cross-entity scenario: `resync_registered_agents` (unchanged) × new `connect` (custom
skills) × registry. The additive `skills=None` default must make the recorded
`skill_sources` flow through the unchanged re-sync loop (design Data Flow 3, acceptance
"re-sync reinstalls custom skills").

**Usages relevant to this task:**
- `connect_yml_schema`: the fixture writes `agents` + `skill_sources`;
  `resync_registered_agents` reads it strictly (malformed → non-zero — unchanged).
- `convention` (Mandatory Rules B — integration tests, `tmp_path` isolation, naming).

**CRITICAL: `CODEMANIFEST` files — read-only contract definitions. Do NOT modify them. If implementation does not match the contract, fix the implementation — never fix the contract.**

- [ ] Add `test_resync_reinstalls_custom_skills_after_purge` to
  `tests/connect/test_resync.py` (verbatim spec from the design) — Setup: registry
  `agents: {claude: {force_overwrite: false}}`, `skill_sources: [src]` with
  `my-skill/SKILL.md`; `Path.home` mocked to `tmp_path`; `requests.get` mocked. Input:
  `resync_registered_agents(home/".goga")`. Trace: banner → `connect(["claude"], False)` →
  purge removes `goga-my-skill` → effective sources = recorded `[src]` → reinstall →
  symlinks recreated. Assert: `rc == 0`;
  `(home/".claude"/"skills"/"goga-my-skill"/"SKILL.md").is_file()`.
- [ ] Run the scope suite: `pytest tests/connect tests/commands/test_connect.py -x` — green
- [ ] Run the full suite (convention's canonical command): `pytest tests/ -x` — green
- [ ] Facade checks: `python -c "from goga.connect import connect, install_pipelines,
  resync_registered_agents"` and `python -c "from goga.commands.connect import connect"`
- [ ] Contract integrity: `goga lint` — 0 errors (baseline 94 cells)
- [ ] Scope audit (design's Additional Instructions): `git diff --stat` shows changes ONLY
  in `goga/connect/connect.py`, `goga/commands/connect/connect.py`,
  `tests/connect/*` (conftest + new/updated test files),
  `tests/commands/test_connect.py`, and the three updated delegation assertions in
  `tests/integration/test_integration_split.py` (Task 3 STEP 1) — `install_pipelines.py`, the
  `resync_registered_agents` code, `goga/commands/install`, `goga/commands/upgrade`, the
  `goga/commands` facade, the root `goga` facade, both CODEMANIFESTs and all `.usages/`
  files are untouched
- [ ] Final lint/format gate: `ruff check goga/` clean; all touched files `ruff format`-ed
  (Mandatory Rules C.4)

---

## Validation Commands

- `pytest tests/connect tests/commands/test_connect.py -x`: Run the task-scope suite (business + CLI)
- `pytest tests/ -x`: Run all tests (convention's canonical run-all command)
- `ruff check goga/`: Lint check (convention's canonical lint command; zero errors required)
- `ruff format --check goga/connect/connect.py goga/commands/connect/connect.py`: Formatter compliance of the touched source files (apply `ruff format` to every touched file, source and test alike)
- `python -c "from goga.connect import connect, install_pipelines, resync_registered_agents"`: Facade check — business cell
- `python -c "from goga.commands.connect import connect"`: Facade check — CLI cell
- `goga lint`: CODEMANIFEST integrity (0 errors; baseline 94 cells)

---

## Completion Criteria

- [ ] Every contract entity is implemented in the correct `location` (`connect` in
  `goga/connect/connect.py`; `connect` in `goga/commands/connect/connect.py`)
- [ ] Business signature is exactly
  `connect(agents: list[str] | None = None, force_overwrite: bool = False, skills: list[Path] | None = None) -> int`;
  callback signature is exactly
  `connect(ctx, agents: tuple[str, ...], force_overwrite: bool = False, skills: tuple[Path, ...]) -> None`
- [ ] Both entities are accessible from their facades; no facade `__all__` changed
- [ ] The 9-step algorithm, requirements, and constraints from the CODEMANIFEST annotation
  are reflected in behavior (validation-before-mutation incl. combined `skills` usage;
  custom-skill naming without double prefix; wholesale replace vs untouched registry
  semantics; disappeared source warning-only; `install_pipelines` exit-code propagation)
- [ ] D1 (recursion), D2 (only-True force override), D3 (recorded-name validation),
  D6 (cwd-anchored path resolution), D8 (no double prefix) hold as tested behavior
- [ ] `resync_registered_agents` and `install_pipelines` remain behaviorally unchanged and
  the re-sync path reinstalls custom skills (Task 4 integration test)
- [ ] Every coding task followed the TDD workflow (contract tests → code → verification →
  logic tests → debugging → re-verification → lint) with the ralphex STEP 0–8 protocol
- [ ] Every coding task ran inside the REPL development cycle (continuous interactive
  evaluation, hot reloading, migration of validated code into source files — Mandatory
  Rules D)
- [ ] All Mandatory Rules were obeyed: coding style (A), test writing rules (B),
  lint/format gates at every task and every local commit (C)
- [ ] Every stale contract pin was updated in place (not deleted), per the complete
  inventory in Facts; both message-pinned no-agents tests assert the new hint
- [ ] Contract tests and logic tests cover facade, API, and behavior within each coding
  task; the integration test exists for the cross-entity re-sync scenario
- [ ] No package boundary was expanded; no new cells; no new public names; helpers are
  private and mirror the established style (`_install_custom_skills` mirrors
  `_install_tool_skills`; `_read_registry` tolerant vs resync's strict parse)
- [ ] `CODEMANIFEST` files, `.usages/` files, `install_pipelines.py`, the resync code,
  `goga/commands/install`, `goga/commands/upgrade`, and both facades were not modified
- [ ] All validation commands pass (scope suite, full suite, ruff, facade checks, goga lint)
- [ ] Every Usages entry is exercised by at least one task: `convention` (all tasks),
  `connect_yml_schema` + `beautiful_yaml` + `requests` (Task 2), `click` (Task 3),
  `connect_yml_schema` again in Task 4
