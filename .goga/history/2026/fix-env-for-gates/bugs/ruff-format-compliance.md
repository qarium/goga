# Change Plan + Change Execution Report — restore `ruff format` compliance

Topic: fix-env-for-gates (branch `fix-env-for-gates`)

# Change Plan

## Task Classification

bugfix — format-compliance defect; no functional defect.

## Affected Cells

| Cell | Files to Modify | What Changes |
|---|---|---|
| goga/pipeline/compiler | `goga/pipeline/compiler/compile_flow.py` | Collapse the 3-line conditional at lines 1684–1688 into one line (fits the 120-column limit) |
| goga/pipeline (test surface) | `tests/pipeline/test_gate_env_wrappers_logic.py` | Normalize the assertion string at line 270 to single quotes (removes `\"` escapes); wrap the over-length `with mock.patch.dict(...)` at line 295 |

## Root Cause Analysis

Commit `ee669b5c` ("fix: authenticate claude AI gate verifiers and deliver
their env") introduced code without a `ruff format` pass. Three hunks deviate
from the project formatter (`line-length = 120`, ruff quote normalization),
so `ruff format --check goga/ tests/` failed with "2 files would be
reformatted".

## Trace Summary

`_verify_step_from_authored` composes `FlowVerifyStep.command`
(`_BARE_VERIFY_AGENT` special case vs `_WRAPPER_PATH_TEMPLATE`);
`apply_gate_env_wrappers` later patches the run/command fields of
env-declaring steps in the written flow-file. The reformat touches only the
syntactic shape of these paths — the AST is byte-identical before and after.

## Change Strategy

1. `ruff format` on exactly the two affected files (no repo-wide reformat)
2. `ruff format --check goga/ tests/` — zero files to reformat
3. `ruff check goga/ tests/` — clean
4. `pytest tests/ -x` — full suite green

## Specification Impact

None — CODEMANIFEST contracts unchanged (signatures, annotations,
guarantees intact); formatting is not part of the contract.

## Usage Impact

None — no `.usages` or `.goga/usages` changes.

## Compatibility Verification

Backward compatible: the transformation was proven AST-identical on scratch
copies before applying; same arguments produce the same behavior; no paths,
output formats, or return semantics change.

## Test Strategy

No new tests — behavior is unchanged and already covered by the existing
suite (`test_gate_env_wrappers_logic.py`, compiler tests). Validation is the
format check plus the full test run.

## Risk Assessment

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Reformat touches extra hunks | None | — | `ruff format --diff` pre-verified: exactly 3 hunks |
| Accidental repo-wide reformat | Low | Medium | Explicit two-file command |
| Hidden merge conflicts | Low | Low | All hunks originate from one commit |

# Change Execution Report

## Summary

`ruff format --check goga/ tests/` failed on two files after commit
`ee669b5c`. The offending hunks were reformatted with the project formatter,
restoring full format compliance with zero behavioral change (AST-identical
transformation, verified against HEAD). Approved by the user before
implementation.

## Root Cause

Commit `ee669b5c` added three format deviations (git blame confirms all
three hunks): a multi-line conditional that fits on one line
(`compile_flow.py:1684-1688`), a double-quoted string with escaped quotes
(`test_gate_env_wrappers_logic.py:270`), and a `with` statement exceeding
the 120-column limit (`test_gate_env_wrappers_logic.py:295`).

## Modified Cells

| Cell | Files Modified |
|---|---|
| goga/pipeline/compiler | `goga/pipeline/compiler/compile_flow.py` |
| goga/pipeline (test surface) | `tests/pipeline/test_gate_env_wrappers_logic.py` |

## Implemented Changes

| Change | File | Description |
|---|---|---|
| Collapse conditional | `goga/pipeline/compiler/compile_flow.py` | `_BARE_VERIFY_AGENT if step.agent == _BARE_VERIFY_AGENT else _WRAPPER_PATH_TEMPLATE.format(agent=step.agent)` on one line inside `command=(...)` |
| Quote normalization | `tests/pipeline/test_gate_env_wrappers_logic.py` | Assertion literal at line 270 switched to single quotes (no `\"` escapes) |
| Line wrap | `tests/pipeline/test_gate_env_wrappers_logic.py` | `with mock.patch.dict(...)` wrapped to fit 120 columns |

## Tests Added

None — no behavioral change to cover (formatting-only fix).

## Specification Updates

| Cell | CODEMANIFEST Changes | Usage Changes |
|---|---|---|
| goga/pipeline/compiler | none | none |
| goga/pipeline | none | none |

`goga lint`: 94 cells, 0 errors.

## Validation Results

VERIFIED:

- `ruff format --check goga/ tests/` → `1082 files already formatted`
- `ruff check goga/ tests/` → `All checks passed!`
- `goga lint` → `cells: 94 errors: 0`
- `pytest tests/ -q` → `8558 passed, 8 skipped` (run twice: after change and as final gate)
- AST identity vs HEAD confirmed for both files
- `git status` — only the two planned files modified

## Compatibility Status

Compatible (compatibility guard: all checklist items YES). Same arguments →
same behavior; string literal values, file paths, output formats, error
messages, and return semantics unchanged.

## Risks

| Risk | Severity | Mitigation |
|---|---|---|
| Future commits skip the formatter | Low | Process-level; run `ruff format --check` before committing (out of scope for this hotfix) |

## Updated Files

- `goga/pipeline/compiler/compile_flow.py`
- `tests/pipeline/test_gate_env_wrappers_logic.py`
