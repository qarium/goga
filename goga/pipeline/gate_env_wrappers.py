"""The ``apply_gate_env_wrappers`` routine — the per-step sh closures delivering gate env layers.

A ``claude`` AI step's closure additionally re-injects the credential pair the
engine withholds from any non-bare AI verifier, so the env-carrying reviewer
authenticates the way the bare-alias form does."""

from __future__ import annotations

import hashlib
import logging
import os
import re
import shlex
from collections import ChainMap
from pathlib import Path
from urllib.parse import quote

from ..agents import resolve_wrapper_path
from .compiler import FlowStage, FlowVerify, FlowVerifyStep
from .stage_env_wrappers import (
    _LEGAL_ENV_NAME_PATTERN,
    _find_stage_block,
    _wrapper_file_name,
    _write_owner_only,
)
from .workflow import WorkflowDocument, WorkflowGateStep, WorkflowStage

logger = logging.getLogger(__name__)

# The container-local base directory of the generated gate closures — never
# under /workspace or the project directory. A module constant so the tests
# (and only they) can relocate it.
_GATE_WRAPPER_BASE = Path("/tmp/goga-gate-env")
_MAX_WRAPPER_NAME_BYTES = 255

# The authored agent of an AI step whose closure re-injects the withheld
# credential pair: the engine withholds the pair from any AI verifier whose
# command is not the bare alias ``claude``, so a closure (never a bare
# command) must carry the credentials itself to keep the verifier
# authenticated.
_CLAUDE_AGENT = "claude"

# The credential keys the engine withholds from a non-bare AI verifier — the
# exact pair afm documents and strips. Captured from the environment afm
# launches with and re-injected beneath the authored env.
_WITHHELD_CLAUDE_CREDENTIAL_KEYS = ("ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL")

# The serialized verify-step field line at an exact indent — the patch target.
# ``run``/``command`` is the only field the rewrite touches; the authored
# ``name``/``timeout``/``prompt`` lines stay byte-identical.
_STEP_FIELD_PATTERN = re.compile(r"^( +)(run|command):")

# The serialized indentation grammar of the verify section: the stage-field
# indent (``verify:`` itself and a list-form step entry), the container-form
# nesting indents (``steps:`` and its entries, then the settings), and the
# depth a block-literal continuation line exceeds its field by.
_STAGE_FIELD_INDENT = 2
_CONTAINER_INDENT = 4


def _line_indent(line: str) -> int:
    """Measure one serialized line's leading-space indent.

    Args:
        line: The serialized flow-file line (``splitlines(keepends=True)`` form).

    Returns:
        The number of leading spaces.
    """
    return len(line) - len(line.lstrip(" "))


def _legacy_gate_owner(
    stage_id: str,
    env_entries: dict[str, WorkflowStage],
) -> WorkflowStage | None:
    """Resolve the boundary-free legacy claim of one compiled stage id.

    Args:
        stage_id: The compiled stage id — the claim target.
        env_entries: The env-declaring workflow stages, keyed by name.

    Returns:
        The claiming workflow stage, or ``None`` when no entry matches.
        An exact id match takes precedence over the ``<name>-<digits>`` loop-expansion
        suffix of a workflow stage name — the same resolution
        :func:`apply_stage_env_wrappers` applies to the per-stage env.
    """
    if stage_id in env_entries:
        return env_entries[stage_id]

    for name, wstage in env_entries.items():
        if re.fullmatch(rf"{re.escape(name)}-\d+", stage_id):
            return wstage

    return None


def _select_gate_claims(
    stages: list[FlowStage],
    workflow: WorkflowDocument,
) -> dict[str, tuple[WorkflowStage, int]]:
    """Map every gate-env-claiming stage id to its declaring workflow stage and prefix.

    Args:
        stages: The compiled flow stages — the claim targets.
        workflow: The effective workflow document (its stages map carries the
            gate instructions).

    Returns:
        The stage-id → (workflow stage, pipeline prefix length) map.
        Selection follows the verify gate's recorded source boundary: a gate
        recording a workflow stage name resolves EXACTLY that workflow stage
        entry (including prefix zero — a loop copy claims through the same
        recorded owner); a positive prefix without a recorded name contributes
        NO claim (a pipeline-only gate borrows nothing — the lookalike-id
        defect the boundary closes); a zero prefix without a recorded name is
        a direct caller of the boundary-free constructor and keeps the legacy
        exact-id then loop-suffix lookup. Only workflow stages whose gates
        carry at least one non-None step env map claim.
    """

    def _claims_gates(wstage: WorkflowStage) -> bool:
        return wstage.gates is not None and any(step.env is not None for step in wstage.gates)

    env_entries = {name: stage for name, stage in workflow.stages.items() if _claims_gates(stage)}
    claims: dict[str, tuple[WorkflowStage, int]] = {}

    for stage in stages:
        verify = stage.fields.get("verify")

        if not isinstance(verify, FlowVerify):
            # Nothing to address — the stage carries no compiled gate.
            continue

        prefix = verify.pipeline_step_count
        recorded = verify.workflow_stage_name

        if recorded is not None:
            wstage = env_entries.get(recorded)
        elif prefix == 0:
            wstage = _legacy_gate_owner(stage.id, env_entries)
        else:
            continue

        if wstage is not None:
            claims[stage.id] = (wstage, prefix)

    return claims


def _captured_claude_credentials(launch_layer: dict[str, str]) -> dict[str, str]:
    """Capture the withheld credential pair from the effective AFM environment.

    Args:
        launch_layer: The overrides passed to ``run_flow`` above the process environment.

    Returns:
        The present subset of ``_WITHHELD_CLAUDE_CREDENTIAL_KEYS`` with the effective values.
    """
    env = ChainMap(launch_layer, os.environ)
    return {key: env[key] for key in _WITHHELD_CLAUDE_CREDENTIAL_KEYS if key in env}


def _render_step_closure(
    script: str | None,
    agent: str | None,
    env: dict[str, str],
    credentials: dict[str, str],
) -> str:
    """Render one gate step's sh closure: export the env, then carry the payload.

    Args:
        script: The authored shell command of a script step, or ``None`` on an
            agent step.
        agent: The authored agent name of an AI-review step, or ``None`` on a
            script step.
        env: The step's authored env map — exported VERBATIM (no engine-key
            dropping; a gate layer sits above all global layers).
        credentials: the re-injected credential map of a ``claude`` AI step —
            exported beneath the authored env (an authored key never rides
            twice: the caller drops the captured keys the authored env also
            sets); empty for every other step form.

    Returns:
        The script text: the shebang, the ``credentials`` export lines (a
        ``claude`` AI step only), one ``export`` line per env entry (values
        shell-quoted, authored order), then the payload — the authored script
        lines as-is on a script step (the same shell, working directory, and
        exit status the engine would give the authored ``run`` value), or the
        exec of the agent's in-container wrapper forwarding ``"$@"`` on an AI
        step (the stage-env closure shape).
    """
    credential_exports = "".join(f"export {key}={shlex.quote(value)}\n" for key, value in credentials.items())
    exports = "".join(f"export {key}={shlex.quote(value)}\n" for key, value in env.items())

    if script is not None:
        payload = script if script.endswith("\n") else script + "\n"

        return f"#!/bin/sh\n{credential_exports}{exports}{payload}"

    return f'#!/bin/sh\n{credential_exports}{exports}exec {shlex.quote(resolve_wrapper_path(agent))} "$@"\n'


def _patched_stage(
    stage: FlowStage,
    planned: dict[int, tuple[int, WorkflowGateStep, Path]],
) -> FlowStage:
    """Build one claimed stage's replacement with its env steps rewritten.

    Args:
        stage: The compiled stage — read-only input.
        planned: The compiled index → (authored index, authored step, wrapper
            path) map of this stage's claimed steps — the stored authored step
            is the one at ``compiled index - pipeline prefix`` of the workflow
            gates list (the mixed-suffix law), and its kind decides which
            compiled field each wrapper replaces (``run`` for a script step,
            ``command`` for an agent step).

    Returns:
        A new ``FlowStage`` carrying a fresh fields dict with a rebuilt
        ``verify`` gate: each claimed step is a new ``FlowVerifyStep`` with
        its ``run`` (a script step) or ``command`` (an agent step) pointing
        at the wrapper; every other step is carried verbatim. The rebuilt
        gate preserves the settings AND the source boundary
        (``pipeline_step_count`` / ``workflow_stage_name``) of the input
        gate. The input object and its field values are never mutated.
    """
    verify = stage.fields["verify"]
    steps: list[FlowVerifyStep] = []

    for index, step in enumerate(verify.steps):
        if index not in planned:
            steps.append(step)
            continue

        _authored_index, authored_step, path = planned[index]

        if authored_step.script is not None:
            steps.append(FlowVerifyStep(name=step.name, run=str(path), timeout=step.timeout, prompt=step.prompt))
        else:
            steps.append(
                FlowVerifyStep(
                    name=step.name,
                    command=str(path),
                    timeout=step.timeout,
                    prompt=step.prompt,
                )
            )

    gate = FlowVerify(
        steps=steps,
        max_failures=verify.max_failures,
        review_patience=verify.review_patience,
        fresh_correction=verify.fresh_correction,
        pipeline_step_count=verify.pipeline_step_count,
        workflow_stage_name=verify.workflow_stage_name,
    )
    fields = dict(stage.fields)
    fields["verify"] = gate

    return FlowStage(id=stage.id, name=stage.name, depends_on=stage.depends_on, fields=fields)


def _verify_entry_positions(body: list[str], verify_at: int) -> list[int]:
    """Collect the verify section's step-entry offsets inside one stage block body.

    Args:
        body: The stage block's member lines (``splitlines(keepends=True)``
            form, without the ``- id:`` header).
        verify_at: The offset of the ``  verify:`` line inside ``body``.

    Returns:
        The offsets of the step-entry header lines (``- name: …``), in
        serialized order — the authored order the compiler preserved.
    """
    entry_positions: list[int] = []

    for offset, line in enumerate(body[verify_at + 1 :], verify_at + 1):
        if not line.strip():
            # Truly empty lines occur only INSIDE multi-line scalars — a
            # paragraph break of a step value continues the section.
            continue

        if not line.startswith(" "):
            break

        indent = _line_indent(line)

        if indent == _STAGE_FIELD_INDENT and not line.startswith("  - "):
            # A stage field (e.g. ``depends_on:``) ends the verify section —
            # its own dash items must never count as verify steps.
            break

        if indent in (_STAGE_FIELD_INDENT, _CONTAINER_INDENT) and line.lstrip(" ").startswith("- "):
            entry_positions.append(offset)

    return entry_positions


def _step_field_position(body: list[str], entry_at: int, entry_indent: int) -> int | None:
    """Locate one step entry's ``run``/``command`` field line.

    Args:
        body: The stage block's member lines.
        entry_at: The offset of the step-entry header line.
        entry_indent: The entry header's indent.

    Returns:
        The offset of the entry's ``run``/``command`` field line, or ``None``
        when the entry carries none.
    """
    cursor = entry_at + 1

    while cursor < len(body):
        line = body[cursor]
        match = _STEP_FIELD_PATTERN.match(line)

        # The indent must be EXACTLY the field indent — a block-literal
        # continuation line (a prompt line reading "run: …") sits deeper and
        # must never capture the rewrite.
        if match is not None and len(match.group(1)) == entry_indent + _STAGE_FIELD_INDENT:
            return cursor

        # Blank lines and deeper dashes can belong to a multiline label.
        if line.strip() and _line_indent(line) <= entry_indent:
            break

        cursor += 1

    return None


def _step_value_end(body: list[str], field_at: int, field_indent: int) -> int:
    """Measure the exclusive end of the field's serialized value.

    Args:
        body: The stage block's member lines.
        field_at: The offset of the ``run``/``command`` field line.
        field_indent: The field line's indent.

    Returns:
        The offset one past the field's last value line — the field line plus
        any block-literal continuation lines (deeper than the field indent; a
        blank line belongs to the literal only when a still-deeper line
        follows it — a paragraph break inside the value). A single-line value
        ends at ``field_at + 1``.
    """
    value_end = field_at + 1

    while value_end < len(body):
        line = body[value_end]

        if not line.strip():
            lookahead = next((j for j in range(value_end + 1, len(body)) if body[j].strip()), None)

            if lookahead is None or _line_indent(body[lookahead]) <= field_indent:
                break

            value_end += 1
            continue

        if not line.startswith(" ") or _line_indent(line) <= field_indent:
            break

        value_end += 1

    return value_end


def _patch_verify_step(text: str, stage_id: str, index: int, wrapper: str) -> str:
    """Rewrite exactly one verify step's ``run``/``command`` field in the serialized text.

    Args:
        text: The flow-file text.
        stage_id: The claimed stage id — locates the stage block.
        index: The step's position in the stage's verify list (the authored
            order the compiler preserved).
        wrapper: The absolute wrapper path — the new field value.

    Returns:
        The patched text. The step's ``run``/``command`` line is rewritten in
        place (a block-literal old value — a multi-line authored script — is
        consumed with its continuation lines); every other byte stays
        untouched (a targeted text patch, never a YAML round-trip). Both
        emission forms are handled: the list form nests the step entries at
        two spaces under ``verify:``, the container form at four under
        ``steps:`` — the entry indent is read from the serialized text, never
        assumed.

    Raises:
        ValueError: When the stage block carries no ``verify:`` section or
        fewer than ``index + 1`` step entries (the flow-file and the compiled
        gate disagree — an internal invariant breach).
    """
    lines = text.splitlines(keepends=True)
    start, end = _find_stage_block(lines, stage_id)
    body = lines[start + 1 : end]

    try:
        verify_at = body.index("  verify:\n")
    except ValueError:
        raise ValueError(f"stage {stage_id!r} carries no verify gate in the flow-file") from None

    entry_positions = _verify_entry_positions(body, verify_at)

    if index >= len(entry_positions):
        raise ValueError(f"stage {stage_id!r} carries fewer than {index + 1} verify steps in the flow-file")

    entry_at = entry_positions[index]
    entry_indent = _line_indent(body[entry_at])
    field_indent = entry_indent + _STAGE_FIELD_INDENT

    field_at = _step_field_position(body, entry_at, entry_indent)

    if field_at is None:
        raise ValueError(f"verify step {index} of stage {stage_id!r} carries no run/command field in the flow-file")

    key = _STEP_FIELD_PATTERN.match(body[field_at]).group(2)
    value_end = _step_value_end(body, field_at, field_indent)

    body[field_at:value_end] = [" " * field_indent + f"{key}: {wrapper}\n"]

    return "".join(lines[: start + 1] + body + lines[end:])


def _validate_env_names(claims: dict[str, tuple[WorkflowStage, int]]) -> None:
    """Validate every claimed step's env keys as legal environment variable names.

    Args:
        claims: The stage-id → (workflow stage, pipeline prefix length) map
            of the delivery.

    Raises:
        ValueError: When a claimed step's env key is not a legal environment
            variable name (POSIX shape) — naming the stage, the step, and the
            key. Raised before any wrapper file is written: a key with a
            shell metacharacter would inject into (or break) the generated
            export line, so no partial wrapper set can reach a gate launch.
    """
    for stage_id, (wstage, _prefix) in claims.items():
        for step in wstage.gates:
            if step.env is None:
                continue

            for key in step.env:
                if _LEGAL_ENV_NAME_PATTERN.fullmatch(key) is None:
                    raise ValueError(
                        f"invalid environment variable name in the {stage_id} stage gate {step.name} env: {key!r}"
                    )


def _plan_gate_closures(
    base: Path,
    claims: dict[str, tuple[WorkflowStage, int]],
    stages: list[FlowStage],
) -> dict[str, dict[int, tuple[int, WorkflowGateStep, Path]]]:
    """Plan every claimed step's closure — indices, authored step, and target path.

    Args:
        base: The container-local closure base directory the wrapper paths
            compose under (not created here — planning touches no file).
        claims: The stage-id → (workflow stage, pipeline prefix length) map
            of the delivery.
        stages: The compiled flow stages — the in-memory verify steps the
            planned addresses preflight against.

    Returns:
        The stage-id → (compiled index → (authored index, authored step,
        wrapper path)) map — one entry per env-carrying step. The compiled
        index addresses the serialized entry and the rebuilt in-memory step
        (the pipeline prefix length plus the authored workflow index — the
        workflow suffix of the compiled verify list); the authored index
        keeps the step-kind lookup and the closure rendering, and composes
        the file name with the stage id and the safe step name. Longer names
        use a digest of the composed name, including the authored index so
        repeated step names still get distinct wrappers.

    Raises:
        ValueError: When a prefix is negative or a compiled index addresses
            no in-memory verify step. Validation runs before any directory
            or file is created.
    """
    gates_by_id = {stage.id: stage.fields.get("verify") for stage in stages}
    plans: dict[str, dict[int, tuple[int, WorkflowGateStep, Path]]] = {}

    for stage_id, (wstage, prefix) in claims.items():
        if prefix < 0:
            raise ValueError(f"stage {stage_id} gate env has a negative pipeline step count")

        verify = gates_by_id[stage_id]
        planned: dict[int, tuple[int, WorkflowGateStep, Path]] = {}
        stage_key = quote(stage_id, safe="")

        for authored_index, step in enumerate(wstage.gates):
            if step.env is None:
                continue

            compiled_index = prefix + authored_index

            if not isinstance(verify, FlowVerify) or compiled_index >= len(verify.steps):
                raise ValueError(
                    f"stage {stage_id} gate env addresses verify step {compiled_index} the compiled gate does not carry"
                )

            # The encoded stage id and safe step name cannot contain the separator.
            wrapper_name = f"{stage_key}+{authored_index}+{_wrapper_file_name(step.name)}"
            # All components are ASCII. The digest form has only one separator.
            if len(wrapper_name) > _MAX_WRAPPER_NAME_BYTES:
                wrapper_name = f"gate+{hashlib.sha256(wrapper_name.encode()).hexdigest()}"

            planned[compiled_index] = (authored_index, step, base / wrapper_name)

        plans[stage_id] = planned

    return plans


def _write_step_closures(
    base: Path,
    plans: dict[str, dict[int, tuple[int, WorkflowGateStep, Path]]],
    launch_layer: dict[str, str],
) -> None:
    """Render and write one sh closure per planned step under the container-local base.

    Args:
        base: The container-local closure base directory (created owner-only).
        plans: The stage-id → (compiled index → (authored index, authored
            step, wrapper path)) map planned by :func:`_plan_gate_closures`.
            The caller has already validated each address against the
            in-memory gate and the serialized flow text.
        launch_layer: The AFM environment overrides used to capture Claude credentials.

    One owner-only closure per planned step: the authored env exported
    verbatim (a ``claude`` AI step re-injecting the captured credential pair
    beneath it), then the payload.
    """
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    # mkdir(exist_ok=True) keeps the mode of an existing directory — pin it
    # so a pre-existing base never widens the closure visibility.
    base.chmod(0o700)

    claude_credentials = _captured_claude_credentials(launch_layer)

    for planned in plans.values():
        for _authored_index, step, path in planned.values():
            credentials = (
                {key: value for key, value in claude_credentials.items() if key not in step.env}
                if step.agent == _CLAUDE_AGENT
                else {}
            )
            _write_owner_only(path, _render_step_closure(step.script, step.agent, step.env, credentials))


def apply_gate_env_wrappers(
    stages: list[FlowStage],
    workflow: WorkflowDocument | None,
    flow_path: Path,
) -> list[FlowStage]:
    """Deliver the per-step gate env instructions of a compiled flow.

    Selection follows the verify gate's recorded source boundary: a gate
    recording a workflow stage name claims through EXACTLY that workflow
    entry (including prefix zero); a positive prefix without a recorded name
    contributes no claim (a pipeline-only gate borrows nothing); a zero
    prefix without a recorded name — a direct caller of the boundary-free
    constructor — keeps the legacy exact-id then ``<name>-<digits>``
    loop-suffix lookup. Every claimed workflow step's env is delivered
    through one sh closure wrapper under a container-local temp directory,
    and its ``run`` (a script step) or ``command`` (an agent step) field in
    the ALREADY WRITTEN flow-file is patched to point at the wrapper at its
    COMPILED index — the pipeline prefix length plus the authored workflow
    index. With no claims the input list returns unchanged and the flow-file
    is neither read nor written (the env-free invariant). Address and patch
    validation finish in memory before any closure or flow write.

    Args:
        stages: The compiled flow stages.
        workflow: The effective workflow document (its stages map carries the
            gate instructions), or ``None`` (no step is wrapped).
        flow_path: The path of the flow-file written by ``compile_flow`` —
            the target of the post-compile verify-step patch.

    Returns:
        The new stage list — claimed stages are new objects carrying rebuilt
        ``verify`` gates whose env steps point at their wrappers (the
        settings and the source boundary preserved); every other stage is
        the SAME input object.

    Raises:
        ValueError: When a claimed step's env key is not a legal environment
            variable name (naming the stage, the step, and the key), when a
            prefix is negative, or when a planned address has no matching
            verify step in memory or in the flow-file. These checks run
            before any wrapper file is written.
    """
    return _apply_gate_env_wrappers(stages, workflow, flow_path, launch_layer={})


def _apply_gate_env_wrappers(
    stages: list[FlowStage],
    workflow: WorkflowDocument | None,
    flow_path: Path,
    *,
    launch_layer: dict[str, str],
) -> list[FlowStage]:
    """Deliver gate env using the same environment overrides as the AFM launch."""
    if workflow is None:
        return stages

    claims = _select_gate_claims(stages, workflow)

    if not claims:
        return stages

    _validate_env_names(claims)
    plans = _plan_gate_closures(_GATE_WRAPPER_BASE, claims, stages)

    # Preflight the serialized targets in memory BEFORE any file is created —
    # a missing patch target aborts the delivery with no wrapper written and
    # the flow-file untouched.
    text = flow_path.read_text()

    for stage_id, planned in plans.items():
        for compiled_index, (_authored_index, _step, path) in planned.items():
            text = _patch_verify_step(text, stage_id, compiled_index, str(path))

    _write_step_closures(_GATE_WRAPPER_BASE, plans, launch_layer)
    flow_path.write_text(text)

    logger.info("wrote gate env wrappers", extra={"stages": sorted(plans)})

    return [_patched_stage(stage, plans[stage.id]) if stage.id in plans else stage for stage in stages]
