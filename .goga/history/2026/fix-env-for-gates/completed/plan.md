# Fix env for gates — Change Plan (rev. 2, approved) + Change Execution Report

## Task

A workflow gate AI-review step (`stages.<name>.gates[*].agent: claude`) never authenticated: the
verifier answered `Not logged in · Please run /login`, afm retried and failed the stage although
the stage's own work was completed. The task (`.goga/history/2026/fix-env-for-gates/todo.md`):
make the LLM gate check work in goga, per afm's documented model — with the user's explicit
directive that the authored step `env` must be delivered working, not rejected.

## Root Cause

goga composed the gate AI step's verify `command` as the wrapper path
`/home/goga/bin/<agent>-as-claude.sh` (and, for env-carrying steps, a generated
`/tmp/goga-gate-env/…` closure exec-ing that wrapper), while afm withholds the author's Claude
credentials — exactly `ANTHROPIC_API_KEY` and `ANTHROPIC_BASE_URL` — from any AI verifier whose
command is not exactly the bare alias `claude` (AI-verify trust note). `claude-as-claude.sh` is
an invocation-shape wrapper (no format conversion, `exec claude "$@"`), so the bare alias is
protocol-equivalent — but goga never emitted it. Evidence chain: the two composition points
(`compile_flow.py` `_verify_step_from_authored`; `gate_env_wrappers.py` `_render_step_closure`),
the fetched afm verify documentation (trust note), the task's experiment matrix (wrapper/alias/
closure lose the key and fail; bare `claude` receives the key, returns verdicts, drives
corrections), and the wrapper's own source. Non-claude agents are unaffected: their format
converter wrappers are required and their own auth env flows through the engine untouched.

## Approved Design (rev. 2)

1. **Compiler**: agent-aware composition — `agent: claude` (exact) → `command: claude` (the
   engine's native credential channel for an env-free verifier); every other agent → the wrapper
   path (unchanged).
2. **Gate env delivery**: a `claude` AI step's closure re-injects the withheld pair — the
   `ANTHROPIC_API_KEY`/`ANTHROPIC_BASE_URL` values present in the goga process environment,
   captured at closure-generation time (the container entrypoint inherits the launch env the
   engine re-distributes) — exported BENEATH the authored env; a key the authored env also sets
   is dropped (authored value wins, one export line per key); a missing key contributes no line.
   The pair lives only in the owner-only per-launch closure (0o700 file under the 0o700 base,
   container-local, never logged) — the trust posture of afm's own bare-claude exception.
3. **No authoring restriction**: `env` stays valid on both step kinds (a rev. 1 parse-time
   rejection was considered and dropped per the user's directive).
4. **Wrapper naming** (unchanged, uniqueness never relies on the step name):
   `f"{stage_id}-{index}-{step.name}"` through the shared safe-name helper — the step index is
   the identity, the stage id disambiguates across stages, loop copies carry their own ids, and
   unsafe names get a sha256 digest suffix.

Breaking-change note: the compiled `command` for claude gate steps changes (a manifest- and
ADR-pinned rule) — escalated per the goga-change policy and overridden by the user's plan
approval (stage dialog q3). The affected path never worked, so no working configuration
regresses.

---

# Change Execution Report

## Summary

The goga-change pipeline ran end-to-end over the `fix-env-for-gates` topic: scope resolution,
tracing and investigation (confidence HIGH), planning (two revision rounds driven by the user —
first "env must work, not error", then the wrapper-name uniqueness question), compatibility
guard (breaking change detected, user override recorded), implementation, testing, manifest and
usage reconciliation, drift analysis, and validation. The fix makes an LLM gate check
authenticate on both forms: env-free `agent: claude` steps compile to the bare `command: claude`
(afm's credential exception), and env-carrying steps get a closure that re-injects the withheld
credential pair beneath the authored env. All gates are green: 8558 tests passed, ruff clean,
`goga lint` 94 cells / 0 errors.

## Root Cause

See above — wrapper-path verify command never matches afm's bare-alias credential exception.

## Modified Cells

| Cell | Files Modified |
|---|---|
| `goga/pipeline/compiler` | `compile_flow.py`, `CODEMANIFEST`, `.usages/compile-flow.md` |
| `goga/pipeline` | `gate_env_wrappers.py`, `CODEMANIFEST`, `.usages/gate-env.md` |
| (project docs/facts) | `.goga/usages/cooks/afm.md`, `docs/features/pipelines/workflows.md` |
| (tests) | `tests/pipeline/compiler/test_compile_flow_gates.py`, `tests/pipeline/test_gate_env_wrappers_logic.py`, `tests/pipeline/test_run_pipeline.py` |

## Implemented Changes

| Change | File | Description |
|---|---|---|
| Agent-aware verify command | `goga/pipeline/compiler/compile_flow.py` | `_BARE_VERIFY_AGENT` constant; `_verify_step_from_authored` emits the bare alias for `claude`, the wrapper path otherwise |
| Credential capture | `goga/pipeline/gate_env_wrappers.py` | `_captured_claude_credentials()` reads the present withheld pair from the process environment |
| Closure re-injection | `goga/pipeline/gate_env_wrappers.py` | `_write_step_closures` passes the pair (minus authored keys) for claude AI steps; `_render_step_closure` exports it beneath the authored env |
| Manifest reconciliation | `goga/pipeline/compiler/CODEMANIFEST`, `goga/pipeline/CODEMANIFEST` | Gates-compilation rule; delivery algorithm step 3 + new requirement; header delivery sentence |
| Usage/docs reconciliation | 4 files | `gate-env.md` (re-injection subsection), `compile-flow.md` (translation row), `afm.md` (trust-note fact + stance), `workflows.md` (table row + Gate step env section) |

## Tests Added

| Test | File | What It Validates |
|---|---|---|
| `test_ai_step_claude_agent_composes_bare_alias_command` | `tests/pipeline/compiler/test_compile_flow_gates.py` | `command: claude` emitted; no wrapper path; env never emitted |
| `test_claude_agent_step_closure_reinjects_withheld_credentials` | `tests/pipeline/test_gate_env_wrappers_logic.py` | Captured pair → authored env → exec; rebuilt command points at the wrapper |
| `test_claude_agent_step_authored_env_overrides_captured_pair` | `tests/pipeline/test_gate_env_wrappers_logic.py` | Authored `ANTHROPIC_*` key replaces the captured one; single export line |
| `test_claude_agent_step_without_pair_in_environment_skips_dead_lines` | `tests/pipeline/test_gate_env_wrappers_logic.py` | Empty environment → plain authored-env closure |
| `test_non_claude_agent_step_closure_never_captures_credentials` | `tests/pipeline/test_gate_env_wrappers_logic.py` | codex closure credential-free with the pair pinned ambient |
| `test_run_pipeline_delivers_claude_gate_step_env_with_credentials` | `tests/pipeline/test_run_pipeline.py` | Full chain: bare `command: claude` untouched; env step patched to the credential-carrying closure |

## Specification Updates

| Cell | CODEMANIFEST Changes | Usage Changes |
|---|---|---|
| `goga/pipeline/compiler` | Gates compilation: agent-aware `agent → command` | `compile-flow.md` translation row + downstream env note |
| `goga/pipeline` | Delivery algorithm step 3 (capture + suppression) and a new credential-hygiene requirement; header sentence | `gate-env.md` "The claude credential re-injection" |
| `goga/pipeline/workflow` | none (parse contract unchanged) | none (authoring-only practice verified) |
| (facts/docs) | — | `afm.md` trust-note fact (fetch 2026-12-01); `workflows.md` gates table + Gate step env |

## Validation Results

**VERIFIED** — `pytest tests/ -x`: 8558 passed, 8 skipped; `ruff check goga/`: clean;
`goga lint`: cells 94, errors 0; facade import OK; drift fully resolved (one comment-level drift
found and fixed); triple consistency holds for every affected cell.

## Compatibility Status

Formally BREAKING (compiled verify `command` for claude gate steps; closure content;
manifest-pinned rule rewritten) — detected by the guard, escalated, and overridden by the user's
approved plan (stage dialog q3). No working behavior regressed (the path was dead in every
configuration); no authoring surface narrowed; signatures, defaults, naming, and error messages
unchanged; codex/script gates and all stage-level surfaces byte-identical.

## Risks

| Risk | Severity | Mitigation |
|---|---|---|
| afm changes the bare-alias exception or the withheld pair | medium | Fact recorded in `afm.md` with source and fetch date; the composition and the pair are isolated constants |
| Secret handling in closures | low | Owner-only per-launch temp files, never logged, exactly the two withheld keys |
| Live engine behavior differs from docs | low | The design matches the task's empirical matrix (bare `claude` proven end-to-end); a live `afm run` check in the user's environment is the recommended follow-up |

## Updated Files

- `goga/pipeline/compiler/compile_flow.py`
- `goga/pipeline/gate_env_wrappers.py`
- `goga/pipeline/compiler/CODEMANIFEST`
- `goga/pipeline/CODEMANIFEST`
- `goga/pipeline/compiler/.usages/compile-flow.md`
- `goga/pipeline/.usages/gate-env.md`
- `.goga/usages/cooks/afm.md`
- `docs/features/pipelines/workflows.md`
- `tests/pipeline/compiler/test_compile_flow_gates.py`
- `tests/pipeline/test_gate_env_wrappers_logic.py`
- `tests/pipeline/test_run_pipeline.py`
