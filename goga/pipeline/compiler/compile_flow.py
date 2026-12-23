"""The ``compile_flow`` entry point — read a pipeline-file, compile, write a flow-file."""

from __future__ import annotations

import copy
import logging
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..workflow import (
    WorkflowAssistant,
    WorkflowDocument,
    WorkflowExtendStage,
    WorkflowGates,
    WorkflowGateStep,
    WorkflowMemory,
    WorkflowRepeat,
    WorkflowStage,
)
from .body_format import BodyFormat
from .flow_assistant import FlowAssistant
from .flow_collaboration import FlowCollaboration
from .flow_document import FlowDocument
from .flow_memory import FlowMemory
from .flow_pre_completion import FlowPreCompletion
from .flow_repeat import FlowRepeat
from .flow_stage import FlowStage
from .flow_team_member import FlowTeamMember
from .flow_verify import FlowVerify
from .flow_verify_step import FlowVerifyStep
from .parse_dsl import StructuralError, parse_dsl
from .phase_step import PhaseStep
from .phases_body import PhasesBody
from .pipeline_assistant import PipelineAssistant
from .pipeline_document import PipelineDocument
from .pipeline_gate_step import PipelineGateStep
from .pipeline_header import PipelineHeader
from .serialize_flow import serialize_flow
from .stage_step import StageStep
from .stages_body import StagesBody

logger = logging.getLogger(__name__)

# Canonical key order for the output stage fields. ``serialize_flow`` emits
# ``FlowStage.fields`` verbatim, so canonical order must be established here.
# ``command`` and ``description`` are populated by per-stage workflow overrides
# (workflow branch); when absent they are simply skipped by the loop below.
# ``supervisor`` and ``supervisor_prompt`` sit between ``agents`` and ``skills``
# so the supervisor block reads as a continuation of the agents block.
# ``auto_approve`` (bool) sits right after ``interactive`` and is present only
# when an approve directive driving the roles effect (``auto``/``dialog``) +
# planner-in-roles fired (workflow-driven). ``auto_run`` (bool) sits right after
# ``auto_approve`` and is present ONLY when the stage's effective trigger is
# ``manual`` (the value is always ``False`` — ``auto_run: true`` is never
# assembled; afm pauses such a stage until a manual launch). The author
# script directives (``before_script``/``script``/``after_script``) are translated
# to ``script_before``/``script``/``script_after`` and slotted after ``skills``;
# a list payload is the script's lines, joined with newlines into one
# multi-line string (shell-identical to authoring the same text as a block
# scalar); they appear only when authored, so flow-files without them compile
# byte-identically.
# ``script_timeout`` (str) sits immediately after ``script_after`` — the
# translated form of the authoring ``timeout`` directive — and is likewise
# present only when authored (or directly authored under its output name).
# ``buttons`` (map of str→str) sits immediately after ``description`` — the
# compiled form of the workflow ``notes`` instruction (the map verbatim, one
# deep copy per ``FlowStage``); present only when the workflow supplied a
# non-empty notes instruction for the stage, so pipelines without notes
# compile byte-identically.
# ``reflect`` (map of file + mode) and ``memory_use`` (bool) close the list —
# the compiled form of the workflow memory instructions. ``reflect`` is present
# only when the memory block is emitted and the stage's reflect instruction is
# effective (the authored file verbatim, the materialized mode), uniform across
# every loop-expanded copy. ``memory_use`` is present only when the block is
# emitted under the alignment method — ``True`` on a participating stage, an
# explicit ``False`` on every non-participating one. A stage of a memory-free
# workflow carries neither key, so pipelines without memory participation
# compile byte-identically. ``pre_completion`` (FlowPreCompletion) — the
# compiled pre-completion correction budget, present only when the stage
# carries at least one gate assistant (a gated ``finish`` attachment — an
# engine pre-completion review participant), so gate-assistant-free
# workflows compile byte-identically. ``assistants`` (list of FlowAssistant) —
# the compiled form of the workflow stage attachments, present only when
# the stage carries a non-empty effective attachment list (uniform across
# every loop-expanded copy), so attachment-free workflows compile
# byte-identically. ``verify`` (FlowVerify) closes the list — the compiled
# form of the workflow stage gates, present only when the stage carries a
# non-empty effective gates list (uniform across every loop-expanded copy),
# so gate-free workflows compile byte-identically.
_CANONICAL_KEY_ORDER = [
    "interactive",
    "auto_approve",
    "auto_run",
    "command",
    "prompt",
    "description",
    "buttons",
    "agents",
    "supervisor",
    "supervisor_prompt",
    "skills",
    "script_before",
    "script",
    "script_after",
    "script_timeout",
    "reflect",
    "memory_use",
    "pre_completion",
    "assistants",
    "verify",
]

# The fixed per-gate-assistant share of the emitted pre-completion correction
# budget — a stage's limit materializes as (gate-assistant count times this
# multiplier). Without the block the engine allows one correction round per
# attempt, capping the gate assistants at one round's worth of findings; the
# computed budget lifts that cap. Single composition site (with
# ``_assemble_pre_completion``) — the value is never authored, never
# materialized elsewhere.
_PRE_COMPLETION_FAILURES_PER_GATE = 10

# The fixed project-memory root of the emitted memory block. The authored
# ``memory.path`` suffix is joined onto this root (``.goga/memory/<suffix>``);
# a ``None`` suffix emits the bare root. The root is fixed here — the workflow
# cell carries the authored suffix only, and this cell composes the final path
# (the single composition site).
_MEMORY_ROOT = ".goga/memory"

# Sentinel key threaded by ``_apply_per_stage_overrides`` into a reconstructed
# step body to carry the effective ``approve`` directive through loop-expansion
# (it survives ``copy.deepcopy`` in ``_expand_loops``/``_make_expanded_copy``)
# into ``_canonical_fields``, where it is READ (not popped) and consumed to drive
# the two approve effects (interactive suppression + ``auto_approve`` emission,
# each on its own directive subset — see ``_APPROVE_SUPPRESS_INTERACTIVE`` /
# ``_APPROVE_EMIT_AUTO_APPROVE``). The sentinel is output-only plumbing — it is
# EXCLUDED from the
# fresh dict ``_canonical_fields`` builds, so it NEVER reaches
# ``FlowStage.fields``. ``_canonical_fields`` never mutates its ``body`` argument
# (it reads the sentinel and rebuilds a new dict), so on the non-workflow path —
# where ``body`` is the caller's shared dict — nothing is mutated either.
_APPROVE_SENTINEL = "_approve_directive"

# The two INDEPENDENT ``approve`` effects each fire on their own trigger and on
# their own subset of the accepted directives (``auto``/``plan``/``dialog``).
# ``auto`` fires BOTH; ``plan`` fires only interactive suppression (the
# communication effect) and ``dialog`` fires only ``auto_approve`` (the roles
# effect). ``None`` (no directive) fires neither. The accepted value set is
# owned by ``goga/pipeline/workflow/parse_workflow.py`` (``_APPROVE_DIRECTIVES``);
# these two tuples select which directives drive each effect here.
_APPROVE_SUPPRESS_INTERACTIVE: tuple[str, ...] = ("auto", "plan")
_APPROVE_EMIT_AUTO_APPROVE: tuple[str, ...] = ("auto", "dialog")

# In-container wrapper path template consumed by afm >= 0.4.15 as the per-stage
# ``command:`` override. Composed directly from the ``WorkflowStage`` agent name
# — the cell does NOT call any host-side wrapper resolver.
_WRAPPER_PATH_TEMPLATE = "/home/goga/bin/{agent}-as-claude.sh"

# The authored agent whose verify-step command composes as the bare alias, not
# the wrapper path: the engine withholds the author's Claude credentials from
# any AI verifier whose command is not EXACTLY ``claude``, so a wrapper-path
# verifier of the claude CLI (an invocation-shape wrapper — no format
# conversion) cannot authenticate. The bare alias rides the engine's own
# credential exception; every other agent keeps the wrapper (its format
# converter is required, and its own auth environment flows through the
# engine untouched).
_BARE_VERIFY_AGENT = "claude"

# Loop count at and above which a stage is expanded into multiple copies.
# ``>= _LOOP_EXPANSION_THRESHOLD`` triggers expansion (and an external
# depends_on rewrite to the LAST expanded id); a count of ``1`` is a no-op.
_LOOP_EXPANSION_THRESHOLD = 2

# Default value injected into ``FlowStage.fields`` when the source step body
# carries no usable ``roles`` value. A missing ``roles`` key, an explicit
# ``None``, OR an empty list all trigger injection — authored non-empty ``roles``
# always wins (each value translated to its afm agent name via ``translate_role``).
# ``auto`` is a sentinel string emitted verbatim; goga does NOT interpret it (afm
# resolves the agent). Authored ``supervisor``/``supervisor_prompt`` are NOT
# injected — they are authored-only and pass through the canonical slot when the
# source body carries them.
_DEFAULT_AGENTS: tuple[str, ...] = ("auto",)

# Single source of truth for the bijection between an authoring-side role and its
# afm-side agent name / prompt-file stem. The three known role aliases
# (``planner``/``executor``/``reviewer``) map to their afm stems
# (``planning``/``implementation``/``review``); every other value is passed
# through verbatim by ``translate_role`` — the afm agent namespace is open, so
# already-afm names, ``summary``, ``auto``, and arbitrary names need no
# translation and no validation. Declared exactly once here; consumers
# (``compile_flow`` stage translation, ``run_pipeline`` prompt materialization)
# import ``translate_role`` rather than re-declaring this mapping.
_ROLE_ALIASES: dict[str, str] = {
    "planner": "planning",
    "executor": "implementation",
    "reviewer": "review",
}

# The generated profile-id prefix — every flow-referenced assistant binds to
# a ``goga-<name>`` profile that the engine configuration materializes for
# the flow (the single binding site; ``afm_config`` derives its profile ids
# from the emitted surface, never from a second composition).
_PROFILE_PREFIX = "goga-"

# The attachment ``gate`` → afm ``mode`` vocabulary (step 4.10). Written
# explicitly on every attachment — the engine default is advisory and is
# never relied upon.
_GATE_MODE: dict[bool, str] = {True: "required", False: "advisory"}

# The attachment ``when`` → afm ``trigger`` vocabulary (step 4.10). Written
# explicitly on every attachment — the engine default is ``one_shot`` and is
# never relied upon (``checkpoints`` is written out even though it is the
# authoring default). ``message`` maps to the resting engagement: the engine
# sends no initial request, the helper waits for messages (one turn each) and
# stays attached afterwards. A GATED ``finish`` overrides its row through
# ``_attachment_trigger`` — the gate needs the pre-completion review, not the
# post-result final turn.
_WHEN_TRIGGER: dict[str, str] = {
    "start": "one_shot",
    "checkpoints": "checkpoints",
    "finish": "on_completion",
    "message": "on_message",
}


def _attachment_trigger(gate: bool, when: str) -> str:
    """Map an attachment's ``gate``/``when`` pair to its afm ``trigger`` — the single engagement-translation site.

    Args:
        gate: The attachment's effective gate flag.
        when: The attachment's authored engagement value.

    Returns:
        ``"pre_completion"`` for a gated ``finish`` — the pre-completion
        review round runs after the stage agent's turn and BEFORE the stage
        completes, so a required verdict can block the stage from finishing;
        otherwise the ``_WHEN_TRIGGER`` row (an ungated ``finish`` keeps
        ``on_completion``, the final turn after the result is ready).
    """
    if gate and when == "finish":
        return "pre_completion"

    return _WHEN_TRIGGER[when]


def translate_role(role: str) -> str:
    """Map an authoring-side ``role`` to its afm-side agent name / prompt-file stem — the single translation site.

    Args:
        role: The authoring-side role value (an alias or an already-afm name).

    Returns:
        The afm-side agent name / prompt-file stem for a known alias, or
        ``role`` unchanged for any other value — values are NOT validated (the
        afm agent namespace is open; already-afm names, ``summary``, ``auto``,
        and arbitrary names all return unchanged).
    """
    return _ROLE_ALIASES.get(role, role)


def _has_usable_roles(body: dict[str, Any]) -> bool:
    """Return ``True`` when ``body`` carries a non-empty ``roles`` list.

    Args:
        body: The step body dict produced by ``parse_dsl``.

    Returns:
        ``True`` when ``roles`` is a non-empty list; ``False`` for a missing
        key, an explicit ``None``, or an empty list — the default-injection
        triggers.
    """
    roles = body.get("roles")
    return isinstance(roles, list) and len(roles) > 0


def _inject_defaults(body: dict[str, Any], suppress_agents: bool = False) -> dict[str, Any]:
    """Return a body dict with ``roles`` translated to ``agents`` (or the default injected).

    Args:
        body: The step body dict produced by ``parse_dsl``.
        suppress_agents: When ``True``, assemble no ``agents`` key at all —
            neither the single ``["auto"]`` default nor the translated
            ``roles`` value (a body carrying ``script``; afm rejects the
            combination).

    Returns:
        A new dict without the ``roles`` key (always dropped), carrying either
        the translated ``agents`` list or the injected single ``["auto"]``
        default — or no ``agents`` key at all when ``suppress_agents`` is
        ``True``; no ``supervisor``/``supervisor_prompt`` key is added. The
        input is never mutated.

    Raises:
        StructuralError: When a ``roles`` element is not a ``str`` (the body is
            parsed verbatim, so the unvalidated list may carry any type).
    """
    out = {key: value for key, value in body.items() if key != "roles"}

    if _has_usable_roles(body):
        # The pipeline-file body is parsed verbatim (``parse_dsl`` performs no
        # field-content validation by design), so an authored ``roles`` list may
        # carry unhashable (dict/list) or non-str elements. ``translate_role`` is
        # contractually required NOT to validate (open afm namespace): an unhashable
        # element would raise a raw ``TypeError`` from its dict lookup, and a hashable
        # non-str (e.g. an int) would pollute the ``list[str]`` output unchanged.
        # Reject non-str elements here with a clean ``StructuralError`` instead —
        # mirroring the header ``roles`` validation in ``parse_dsl._extract_roles``.
        # The validation runs under ``suppress_agents`` too, so authoring defects
        # surface identically whether or not the value is emitted.
        for role in body["roles"]:
            if not isinstance(role, str):
                raise StructuralError(f"non-str value in stage roles list: {role!r}")

        if not suppress_agents:
            out["agents"] = [translate_role(role) for role in body["roles"]]
    elif not suppress_agents:
        out["agents"] = list(_DEFAULT_AGENTS)

    return out


def _reject_authoring_output_keys(body: dict[str, Any]) -> None:  # noqa: C901 — one flat guard per compiled-only key
    """Reject authoring-side stage-body keys that duplicate output-only afm fields.

    Args:
        body: The step body dict produced by ``parse_dsl`` (or an embedded
            extend body).

    Raises:
        StructuralError: When ``body`` carries any output-only key — ``agents``
            (author ``roles``), ``interactive`` (author ``communication``),
            ``auto_run`` (author ``trigger``), ``buttons`` (author the workflow
            ``notes`` instruction), ``reflect``/``memory_use`` (author the
            workflow memory instructions), ``assistants`` (author the workflow
            stage attachments), ``pre_completion`` (never authored — the
            correction budget is computed from the stage's gate assistants),
            a raw ``gates`` key (pipeline stage gates are extracted by the
            parser, and extend-stage gates belong in ``workflow.stages``),
            or ``verify`` (compiled from pipeline and workflow gates).
    """
    if "agents" in body:
        raise StructuralError("agents key is forbidden in stage body; use roles")

    if "interactive" in body:
        raise StructuralError("interactive key is forbidden in stage body; use communication")

    if "auto_run" in body:
        raise StructuralError("auto_run key is forbidden in stage body; use trigger: manual")

    if "buttons" in body:
        raise StructuralError("buttons key is forbidden in stage body; use notes in workflow.stages")

    if "reflect" in body:
        raise StructuralError("reflect key is forbidden in stage body; use reflect in workflow.stages")

    if "memory_use" in body:
        raise StructuralError("memory_use key is forbidden in stage body; use memory in workflow.stages")

    if "assistants" in body:
        raise StructuralError("assistants key is forbidden in stage body; use assistants in workflow.stages")

    if "pre_completion" in body:
        raise StructuralError(
            "pre_completion key is forbidden in stage body; it is compiled from the stage's gate assistants",
        )

    if "gates" in body:
        raise StructuralError("gates key is forbidden in stage body; use gates in workflow.stages")

    if "verify" in body:
        raise StructuralError("verify key is forbidden in stage body; use gates in workflow.stages or a pipeline stage")


def _validate_trigger(body: dict[str, Any]) -> str | None:
    """Return the effective ``trigger`` of ``body``, validating the closed value set.

    Args:
        body: The step body dict produced by ``parse_dsl`` (workflow path: a
            reconstructed deep copy, possibly already rewritten by the manual
            override pass).

    Returns:
        The effective trigger (``"on_success"``, ``"manual"``), or ``None``
        when the key is absent or carries a null value — validation gates on
        the VALUE, not key presence.

    Raises:
        StructuralError: When ``body`` carries a non-null ``trigger`` value
            outside ``on_success``/``manual`` (non-str values included).
    """
    effective_trigger = body.get("trigger")

    if effective_trigger is not None and effective_trigger not in ("on_success", "manual"):
        raise StructuralError("trigger must be one of: on_success, manual")
    return effective_trigger


def _apply_timeout_directive(body: dict[str, Any], stage_name: str, timeout_value: Any) -> None:
    """Validate the captured ``timeout`` directive and assign it verbatim to ``script_timeout``.

    Args:
        body: The REBUILT body dict (authoring keys already translated) —
            mutated in place by the assignment; the value overwrites a
            directly authored ``script_timeout`` (the translated value wins).
        stage_name: The stage id (used in the structural error messages — for
            loop-expanded copies this is ``NAME-i``).
        timeout_value: The captured ``timeout`` value from the original body;
            presence gates, so ``timeout: null`` counts as PRESENT (unlike
            ``trigger``). Passes verbatim — the Go duration grammar is NOT
            validated here (afm fails on a malformed string at runtime).

    Raises:
        StructuralError: When the value is not a string, or when the body
            carries no ``script`` key (``before_script``/``after_script`` do
            not open the directive).
    """
    if not isinstance(timeout_value, str):
        raise StructuralError(f"timeout must be a string in stage {stage_name}")

    if "script" not in body:
        raise StructuralError(f"timeout requires script in stage {stage_name}")
    body["script_timeout"] = timeout_value


def _assemble_buttons(source: dict[str, Any], notes: dict[str, str] | None) -> None:
    """Deep-copy the effective workflow notes into the output ``buttons`` field.

    Args:
        source: The REBUILT body dict (authoring keys already translated) —
            mutated in place by the assignment (the caller's fresh dict, never
            the caller's original parsed body).
        notes: The effective workflow notes instruction for the stage, or
            ``None`` when the workflow carries none. Deep-copied verbatim into
            ``buttons`` so ``FlowStage.fields`` never aliases
            ``WorkflowStage.notes``; ``None`` assembles no key at all.
    """
    if notes is not None:
        source["buttons"] = copy.deepcopy(notes)


def _assemble_memory_keys(source: dict[str, Any], memory_fields: dict[str, Any] | None) -> None:
    """Assign the stage's computed memory keys into the output fields dict.

    Args:
        source: The REBUILT body dict (authoring keys already translated) —
            mutated in place by the assignment (the caller's fresh dict, never
            the caller's original parsed body).
        memory_fields: The computed memory keys for this stage (a
            ``{"reflect": {...}}`` or ``{"memory_use": bool}`` map from
            ``_memory_emission``), or ``None``/empty when the stage carries
            none; the values are fresh per call, so a plain assignment needs
            no deep copy. ``None`` or empty assembles no key at all.
    """
    if memory_fields:
        source.update(memory_fields)


def _assemble_pre_completion(source: dict[str, Any], assistants: list[FlowAssistant] | None) -> None:
    """Assign the stage's computed pre-completion correction budget into the output fields dict.

    Args:
        source: The REBUILT body dict (authoring keys already translated) —
            mutated in place by the assignment (the caller's fresh dict, never
            the caller's original parsed body).
        assistants: The stage's resolved attachment entries (already built by
            ``_collaboration_emission`` — the same list for every
            loop-expanded copy of one base stage), or ``None``/empty when the
            stage carries none. The gate assistants — the entries engaging as
            the engine's pre-completion review (``trigger ==
            "pre_completion"``, exactly the gated ``finish`` attachments) —
            decide the block: ``max_failures`` materializes their count times
            the fixed per-assistant limit. ``None``, an empty list, or a list
            with no gate assistant assembles no key at all — without the
            block the engine default applies and no stage of a
            gate-assistant-free workflow is affected.
    """
    gate_assistants = sum(1 for entry in assistants or [] if entry.trigger == "pre_completion")

    if gate_assistants:
        source["pre_completion"] = FlowPreCompletion(max_failures=gate_assistants * _PRE_COMPLETION_FAILURES_PER_GATE)


def _assemble_assistants(source: dict[str, Any], assistants: list[FlowAssistant] | None) -> None:
    """Assign the stage's resolved attachment entries into the output fields dict.

    Args:
        source: The REBUILT body dict (authoring keys already translated) —
            mutated in place by the assignment (the caller's fresh dict, never
            the caller's original parsed body).
        assistants: The stage's resolved attachment entries (already built by
            ``_collaboration_emission`` — one list per base stage, shared by
            every loop-expanded copy), or ``None``/empty when the stage
            carries none. Assigned as-is BEFORE the canonical-order loop, which
            deep-copies the value like every other field (so ``FlowStage.fields``
            never aliases the emission's list); ``None`` or empty assembles no
            key at all.
    """
    if assistants:
        source["assistants"] = assistants


def _assemble_verify(source: dict[str, Any], verify: FlowVerify | None) -> None:
    """Assign the stage's compiled gate into the output fields dict.

    Args:
        source: The REBUILT body dict (authoring keys already translated) —
            mutated in place by the assignment (the caller's fresh dict, never
            the caller's original parsed body).
        verify: The stage's compiled gate (already built by
            ``_gates_emission`` — the same ``FlowVerify`` for every
            loop-expanded copy of one base stage), or ``None`` when the stage
            carries none. Assigned as-is BEFORE the canonical-order loop, which
            deep-copies the value like every other field (so
            ``FlowStage.fields`` never aliases the emission's gate); ``None``
            assembles no key at all.
    """
    if verify is not None:
        source["verify"] = verify


def _reject_conflicting_stage_action(body: dict[str, Any], stage_name: str) -> None:
    """Reject a stage body whose script action conflicts with another action slot.

    Args:
        body: The translated step body (the ``script_before``/``script``/
            ``script_after`` output keys; ``prompt``/``skills``/``command`` as
            carried).
        stage_name: The stage id (used in the error messages — for
            loop-expanded copies this is ``NAME-i``).

    Raises:
        StructuralError: When the body carries ``script`` together with
            ``prompt``/``skills`` (the script action has no prompt surface),
            or together with ``command`` — the stage action is one, the agent
            exec target or the script. A ``command`` key authored verbatim in
            a stage body rides the unknown-key passthrough (it is not
            pipeline vocabulary); the workflow agent-instruction path is
            rejected at the 4a override pass with its own message.
    """
    if "script" in body and ("prompt" in body or "skills" in body):
        raise StructuralError(f"script is mutually exclusive with prompt/skills in stage {stage_name}")

    if "script" in body and "command" in body:
        raise StructuralError(f"script is mutually exclusive with command in stage {stage_name}")


# The authored name of each translated script-directive output key — the
# structural error names what the author wrote, not the translation target.
_SCRIPT_DIRECTIVE_AUTHORED_KEYS = {
    "script_before": "before_script",
    "script": "script",
    "script_after": "after_script",
}


def _normalize_script_directives(body: dict[str, Any], stage_name: str) -> None:
    """Validate the translated script directive values and join list payloads in place.

    Args:
        body: The REBUILT body dict (authoring keys already translated to
            ``script_before``/``script``/``script_after``) — mutated in place
            by the assignment; a list payload is replaced with its
            newline-joined string.
        stage_name: The stage id (used in the structural error message — for
            loop-expanded copies this is ``NAME-i``).

    Raises:
        StructuralError: When a script directive value is neither a ``str``
            (carried verbatim) nor a non-empty list of non-empty strings
            (joined with newlines — shell-identical to authoring the same
            text as a block scalar). The message names the AUTHORED key.
    """
    for output_key, authored_key in _SCRIPT_DIRECTIVE_AUTHORED_KEYS.items():
        if output_key not in body:
            continue

        value = body[output_key]

        if isinstance(value, list):
            if not value or not all(isinstance(line, str) and line for line in value):
                raise StructuralError(
                    f"{authored_key} must be a string or a non-empty list of non-empty strings in stage {stage_name}",
                )

            body[output_key] = "\n".join(value)
        elif not isinstance(value, str):
            raise StructuralError(
                f"{authored_key} must be a string or a non-empty list of non-empty strings in stage {stage_name}",
            )


def _canonical_fields(  # noqa: PLR0913, PLR0917 — the six companion parameters are the step-5 assembly contract
    body: dict[str, Any],
    stage_name: str,
    notes: dict[str, str] | None = None,
    memory_fields: dict[str, Any] | None = None,
    assistants_fields: list[FlowAssistant] | None = None,
    verify_fields: FlowVerify | None = None,
) -> dict[str, Any]:
    """Reorder ``body`` into canonical key order, deep-copying each value; never mutates ``body``.

    Args:
        body: The step body dict produced by ``parse_dsl`` (workflow path: a
            reconstructed deep copy carrying the ``_APPROVE_SENTINEL``).
            Authoring keys are translated or consumed — ``roles`` → ``agents``
            (or the single ``["auto"]`` default), ``communication`` →
            ``interactive``, ``trigger: manual`` → ``auto_run: false``,
            ``timeout`` → ``script_timeout``, ``before_script``/``script``/
            ``after_script`` → ``script_before``/``script``/``script_after``
            (a list payload joined with newlines into one multi-line
            string) —
            and never reach the output as unknown keys; the sentinel is read
            (not popped) and dropped. In a body carrying ``script`` no
            ``agents`` key is assembled at all (afm rejects the combination).
        stage_name: The stage id (used in the mutual-exclusion error message —
            for loop-expanded copies this is ``NAME-i``).
        notes: The effective workflow notes instruction for this stage (a map
            of note name → prompt text, already resolved by base name so
            loop-expanded copies share it), or ``None`` when the workflow
            carries none. Read-only input — deep-copied into the assembled
            ``buttons`` field, never threaded into ``body``.
        memory_fields: The computed memory keys for this stage (a
            ``{"reflect": {"file": ..., "mode": ...}}`` map under the reflect
            method, or a ``{"memory_use": bool}`` map under alignment, already
            resolved by final id so loop-expanded copies share them), or
            ``None``/empty when the stage carries none. Read-only input —
            assigned into the assembled fields by ``_assemble_memory_keys``,
            never threaded into ``body``.
        assistants_fields: The resolved attachment entries for this stage
            (already built by ``_collaboration_emission`` — the same list for
            every loop-expanded copy of one base stage), or ``None``/empty
            when the stage carries none. Read-only input — assigned into the
            assembled fields by ``_assemble_assistants`` before the
            canonical-order loop (the loop deep-copies it like every other
            field), never threaded into ``body``. The same list also drives
            ``_assemble_pre_completion``: the gate assistants (the entries
            with ``trigger == "pre_completion"``) set the stage's computed
            pre-completion correction budget.
        verify_fields: The compiled stage gate for this stage (already built
            by ``_gates_emission`` — the same ``FlowVerify`` for every
            loop-expanded copy of one base stage), or ``None`` when the stage
            carries none. Read-only input — assigned into the assembled
            fields by ``_assemble_verify`` before the canonical-order loop
            (the loop deep-copies it like every other field), never threaded
            into ``body``.

    Returns:
        A new dict in canonical key order with deep-copied values — known keys
        in ``_CANONICAL_KEY_ORDER`` order, remaining keys appended
        alphabetically. ``auto_approve`` is emitted only under a roles-effect
        approve directive (``auto``/``dialog``) with ``planner`` in the raw
        roles; ``auto_run`` (always ``False``) only for an effective
        ``trigger: manual``; ``buttons``/memory keys only from their function
        arguments; ``pre_completion`` only from the ``assistants_fields``
        argument (computed by ``_assemble_pre_completion`` — present only
        when the stage carries at least one gate assistant); ``assistants``
        only from the ``assistants_fields``
        argument; ``verify`` only from the ``verify_fields`` argument (the
        canonical LAST slot).

    Raises:
        StructuralError: If ``body`` carries the legacy ``agents`` key — the
            authoring-side field is ``roles``; ``agents`` is output-only. Or if
            ``body`` carries an authoring ``interactive`` key — the authoring-side
            field is ``communication``; ``interactive`` is output-only. Or if
            ``body`` carries an authoring ``auto_run`` key — the authoring-side
            field for the launch mode is ``trigger``; ``auto_run`` is
            output-only. Or if ``body`` carries an authoring ``buttons`` key —
            buttons are authored ONLY through the workflow ``notes``
            instruction; ``buttons`` is output-only. Or if ``body`` carries an
            authoring ``reflect``/``memory_use`` key — the memory stage keys are
            authored ONLY through the workflow memory instructions;
            both are output-only. Or if ``body`` carries an authoring
            ``assistants`` key — attachments are authored ONLY through the
            workflow stage attachments; ``assistants`` is output-only. Or if
            ``body`` carries an authoring ``pre_completion`` key — the
            correction budget is computed from the stage's gate assistants,
            never authored. Or if an extend body carries ``gates`` or any
            body carries the compiled-only ``verify`` key. Or if ``body`` carries a
            ``trigger`` value outside the
            closed set ``on_success``/``manual`` (a ``None`` value counts as
            absent). Or if
            ``body`` carries ``script`` together with ``prompt`` and/or ``skills``
            — they are mutually exclusive. Or if a script directive value
            (``before_script``/``script``/``after_script``) is neither a
            ``str`` nor a non-empty list of non-empty strings. Or if ``body``
            carries a present
            non-string ``timeout`` value, or a ``timeout`` without ``script``
            in the same body (``script_timeout`` scopes to the script action).
    """
    _reject_authoring_output_keys(body)

    # Read the approve sentinel (output-only plumbing) WITHOUT mutating ``body``
    # — reading (not popping) keeps this function non-mutating on every path.
    # The sentinel is threaded in by ``_apply_per_stage_overrides`` on the
    # workflow path (where ``body`` is a deep copy); it is dropped from the fresh
    # dict built below so it never reaches the output. Absent ⇒ ``None`` (the
    # non-workflow path carries no sentinel).
    effective_approve = body.get(_APPROVE_SENTINEL)

    # Read and validate the stage trigger directive WITHOUT mutating ``body``
    # (see ``_validate_trigger`` — a null value counts as absent).
    effective_trigger = _validate_trigger(body)

    # Capture the raw roles list BEFORE translation — the auto_approve effect
    # matches the authored role "planner", not its translated stem "planning".
    raw_roles = body.get("roles")

    # Capture the timeout directive BEFORE the rebuild — the authoring key is
    # consumed by its translation below, so its presence/value must be read
    # from the ORIGINAL body. Presence gates (``has_timeout``), not truthiness:
    # ``timeout: null`` is a PRESENT non-string and raises (unlike ``trigger``,
    # whose null counts as absent), and ``timeout: ""`` is a valid present string.
    has_timeout = "timeout" in body
    timeout_value = body.get("timeout")

    # Translate the authoring script directives into their output keys (the
    # authoring keys are consumed, never passed through as unknown keys) and drop
    # the approve sentinel and the authoring ``trigger``/``timeout`` keys — all
    # consumed by their translations, so none ever reaches the output. A fresh
    # dict is built rather than mutating ``body`` in place.
    body = {
        ("script_before" if key == "before_script" else "script_after" if key == "after_script" else key): value
        for key, value in body.items()
        if key not in (_APPROVE_SENTINEL, "trigger", "timeout")
    }

    # ``script`` is mutually exclusive with ``prompt``/``skills`` and with
    # ``command`` — the stage action is one. ``before_script``/
    # ``after_script`` are compatible with everything (checked against the
    # translated ``script`` key, so it fires whether ``script`` was authored
    # directly or — it cannot be — derived).
    _reject_conflicting_stage_action(body, stage_name)

    # The script directive payloads — a list value is the script's lines,
    # joined with newlines into one multi-line string; any other non-str
    # value is a structural error naming the authored key (see
    # ``_normalize_script_directives``).
    _normalize_script_directives(body, stage_name)

    # The stage timeout directive — validated and translated by the same pass
    # as script exclusivity (non-string → requires-script → assign; see
    # ``_apply_timeout_directive``). ``script_timeout`` scopes to the script
    # action: only ``script`` opens the directive. The value passes verbatim
    # (the Go duration grammar belongs to afm at runtime) and the assignment
    # overwrites a directly authored ``script_timeout`` (translated wins).
    if has_timeout:
        _apply_timeout_directive(body, stage_name, timeout_value)

    if "communication" in body:
        # Translate the authoring ``communication`` key into the output
        # ``interactive`` slot BEFORE ``_inject_defaults`` / reordering, so the
        # canonical slot is ``interactive`` (afm-stable). Under an approve
        # directive that drives the communication effect (``auto``/``plan``) +
        # ``communication: true`` the key is SUPPRESSED (omitted) instead —
        # suppress means omission, NOT ``interactive: false``. A fresh dict is
        # built rather than mutating ``body`` in place.
        suppress = effective_approve in _APPROVE_SUPPRESS_INTERACTIVE and body["communication"] is True
        if suppress:
            body = {key: value for key, value in body.items() if key != "communication"}
        else:
            body = {("interactive" if key == "communication" else key): value for key, value in body.items()}

    # A body carrying ``script`` assembles NO ``agents`` key — afm rejects the
    # combination. The suppression covers BOTH the default ``["auto"]``
    # injection AND the translated ``roles`` value (authored ``roles`` with
    # ``script`` is legal; the agents slot is simply not emitted).
    source = _inject_defaults(body, suppress_agents="script" in body)

    # Workflow notes instruction → the output ``buttons`` field (single
    # authoring source). The notes map arrives as a function argument — never
    # threaded through the body (the authoring-buttons prohibition above would
    # trip on a body ``buttons`` key) — and is deep-copied into the assembled
    # fields by ``_assemble_buttons`` (see its docstring for the no-aliasing
    # rationale). The ``notes`` argument itself is read-only input; this
    # function stays non-mutating.
    _assemble_buttons(source, notes)

    # Computed stage memory keys (step 4.9). The memory value travels as a
    # function argument — never threaded through the body (the authoring
    # prohibition above would trip on a body ``reflect``/``memory_use`` key) —
    # and is assigned by ``_assemble_memory_keys`` BEFORE the canonical-order
    # loop so both keys land in their canonical slots after ``script_timeout``.
    _assemble_memory_keys(source, memory_fields)

    # Computed pre-completion correction budget (the step-4.10 companion).
    # The block derives from the attachment list itself — no separate
    # argument — and is assigned by ``_assemble_pre_completion`` BEFORE the
    # canonical-order loop so it lands in its canonical slot after
    # ``memory_use``. The canonical-order loop below deep-copies the value
    # like every other field.
    _assemble_pre_completion(source, assistants_fields)

    # Resolved attachment entries (step 4.10). The attachment list travels as
    # a function argument — never threaded through the body (the authoring
    # prohibition above would trip on a body ``assistants`` key) — and is
    # assigned by ``_assemble_assistants`` BEFORE the canonical-order loop so
    # it lands in its canonical slot after ``pre_completion``. The
    # canonical-order loop below deep-copies the value like every other field.
    _assemble_assistants(source, assistants_fields)

    # Compiled stage gate (step 4.11). The gate travels as a function
    # argument — never threaded through the body (the authoring prohibition
    # above would trip on a body ``gates``/``verify`` key) — and is assigned
    # by ``_assemble_verify`` BEFORE the canonical-order loop so it lands in
    # its canonical LAST slot after ``assistants``. The canonical-order loop
    # below deep-copies the value like every other field.
    _assemble_verify(source, verify_fields)

    # An approve directive that drives the roles effect (``auto``/``dialog``) +
    # ``planner`` in the raw roles ⇒ emit ``auto_approve: true`` (canonical slot
    # right after ``interactive``). The two approve effects are independent:
    # each fires on its own trigger and its own directive subset.
    has_planner = isinstance(raw_roles, list) and "planner" in raw_roles
    if effective_approve in _APPROVE_EMIT_AUTO_APPROVE and has_planner:
        source["auto_approve"] = True

    # A body whose effective trigger is ``manual`` assembles ``auto_run: false``
    # — the canonical loop slots it immediately after ``auto_approve``. A body
    # with ``trigger: on_success`` (or no trigger) assembles NO ``auto_run`` key;
    # ``auto_run: true`` is never emitted on any path.
    if effective_trigger == "manual":
        source["auto_run"] = False

    ordered: dict[str, Any] = {}
    for key in _CANONICAL_KEY_ORDER:
        if key in source:
            ordered[key] = copy.deepcopy(source[key])
    extras = sorted(k for k in source if k not in _CANONICAL_KEY_ORDER)
    for key in extras:
        ordered[key] = copy.deepcopy(source[key])
    return ordered


def _effective_overrides(workflow: WorkflowDocument) -> dict[str, WorkflowStage]:
    """Resolve the per-stage effective override map (inline extend → stages overlay).

    Args:
        workflow: The declarative workflow instructions.

    Returns:
        The effective per-stage override map keyed by stage name. Extend-seeded
        entries carry only ``agent``/``loop``/``approve`` (``manual``,
        ``notes``, ``reflect``, ``memory``, ``assistants``, and ``gates`` stay
        ``None``); stages-block entries carry their full ``WorkflowStage``;
        merged entries combine them per-field (a stages-block value wins
        whenever its field is not ``None``), always carrying the stages-block
        ``manual``, ``notes``, ``reflect``, ``memory``, ``assistants``, and
        ``gates`` — without the explicit ``assistants``/``gates`` pass a stage
        with BOTH an extend-entry and a stages-block entry would silently lose
        its attachments or its gate.
    """
    effective: dict[str, WorkflowStage] = {}

    for name, ext in workflow.extend.items():
        # Extend-seeded default: only the inline fields an extend-entry can
        # carry. ``manual``/``notes``/``reflect``/``memory``/``assistants``/
        # ``gates`` stay ``None`` (the constructor defaults) — all six are
        # stages-block-only (``parse_workflow`` rejects them in an
        # extend-entry).
        effective[name] = WorkflowStage(agent=ext.agent, loop=ext.loop, approve=ext.approve)

    for name, stg in workflow.stages.items():
        base = effective.get(name)
        if base is None:
            # Explicit stages-block with no inline fallback — use it verbatim.
            effective[name] = stg
            continue
        # Per-field overlay: stages-block wins whenever its field is not None.
        # ``manual``, ``notes``, ``reflect``, ``memory``, ``assistants``, and
        # ``gates`` are passed explicitly — the extend seed carries none of
        # them, and the constructor default (None) would silently drop the
        # instruction, the attachments, or the gate.
        effective[name] = WorkflowStage(
            agent=stg.agent if stg.agent is not None else base.agent,
            prompt=stg.prompt,
            loop=stg.loop if stg.loop is not None else base.loop,
            skills=stg.skills,
            approve=stg.approve if stg.approve is not None else base.approve,
            manual=stg.manual,
            notes=stg.notes,
            reflect=stg.reflect,
            memory=stg.memory,
            assistants=stg.assistants,
            gates=stg.gates,
        )

    return effective


def _effective_notes_by_id(
    effective: dict[str, WorkflowStage],
    expanded_ids: dict[str, list[str]],
) -> dict[str, dict[str, str] | None]:
    """Resolve the effective notes for every FINAL step id (base name → copies).

    Args:
        effective: The resolved per-stage override map (from
            ``_effective_overrides``), keyed by stage name.
        expanded_ids: The base-name → produced-ids map from ``_expand_loops``
            (every final id appears in exactly one produced-ids list).

    Returns:
        The final-id → effective-notes map — each base name's effective notes
        copied onto every id it produced, so loop-expanded copies stay uniform.
        A name absent from ``effective`` (or carrying ``notes=None``) maps to
        ``None`` — no buttons key.
    """
    notes_by_id: dict[str, dict[str, str] | None] = {}

    for base_name, produced_ids in expanded_ids.items():
        stage = effective.get(base_name)
        notes = stage.notes if stage is not None else None

        for produced_id in produced_ids:
            notes_by_id[produced_id] = notes

    return notes_by_id


@dataclass(kw_only=True)
class _MemoryEmission:
    """The step-4.9 result — the memory block plus the per-stage memory keys.

    Args:
        block: The compiled memory block, or ``None`` when memory does not
            participate (the block is emitted if and only if participation
            exists).
        keys_by_id: The final-id → memory-keys map consumed per step by
            ``_canonical_fields`` — ``{"reflect": {"file": ..., "mode": ...}}``
            on participating ids under the reflect method,
            ``{"memory_use": bool}`` on every id under alignment.
    """

    block: FlowMemory | None
    keys_by_id: dict[str, dict[str, Any]]


def _memory_emission(
    workflow: WorkflowDocument | None,
    effective: dict[str, WorkflowStage],
    expanded_ids: dict[str, list[str]],
) -> _MemoryEmission:
    """Step 4.9 — compute the memory block and the per-stage memory keys.

    Args:
        workflow: The declarative workflow instructions, or ``None`` when no
            workflow is applied (no block, no keys — byte-identical output).
            The effective memory configuration is the workflow's ``memory``
            block, else a default-constructed ``WorkflowMemory()`` whose
            field defaults are the materialized authoring defaults.
        effective: The resolved per-stage override map (from
            ``_effective_overrides``), keyed by stage name. Read-only input.
        expanded_ids: The base-name → produced-ids map from ``_expand_loops``
            over the working body (every final id appears in exactly one
            produced-ids list). Read-only input.

    Returns:
        The ``_MemoryEmission`` — the block (or ``None``) and the final-id →
        memory-keys map. The block is emitted if and only if at least one
        stage participates (a ``reflect`` instruction under the reflect
        method, a true ``memory`` instruction under alignment, counted over
        the working body); otherwise the emission is a silent no-op. The
        block composes ``_MEMORY_ROOT`` with the authored suffix (``mode``
        fixed ``"r"`` under reflect, the materialized authored value under
        alignment; ``memory_use`` always ``False``). Keys: reflect —
        ``{"reflect": {file, mode}}`` on participating ids; alignment —
        ``{"memory_use": bool}`` on every id (an explicit ``False`` on
        non-participants). The goga-side method selector never reaches any
        output.
    """
    if workflow is None:
        return _MemoryEmission(block=None, keys_by_id={})

    config = workflow.memory if workflow.memory is not None else WorkflowMemory()
    method = config.method

    participating_ids: set[str] = set()

    for base_name, produced_ids in expanded_ids.items():
        stage = effective.get(base_name)
        instr_reflect = stage.reflect if stage is not None else None
        instr_memory = (stage.memory is True) if stage is not None else False
        participates = (instr_reflect is not None) if method == "reflect" else instr_memory

        if participates:
            participating_ids.update(produced_ids)

    if not participating_ids:
        return _MemoryEmission(block=None, keys_by_id={})

    path = _MEMORY_ROOT if config.path is None else f"{_MEMORY_ROOT}/{config.path}"
    block = FlowMemory(
        path=path,
        mode=("r" if method == "reflect" else config.mode),
        memory_use=False,
        max_rules=config.max_rules,
        commit=config.commit,
    )

    keys_by_id: dict[str, dict[str, Any]] = {}

    for base_name, produced_ids in expanded_ids.items():
        for produced_id in produced_ids:
            if method == "alignment":
                keys_by_id[produced_id] = {"memory_use": produced_id in participating_ids}
            elif produced_id in participating_ids:
                reflect = effective[base_name].reflect
                keys_by_id[produced_id] = {"reflect": {"file": reflect.file, "mode": reflect.mode}}

    return _MemoryEmission(block=block, keys_by_id=keys_by_id)


def _check_repeat_correspondence(header: PipelineHeader, workflow: WorkflowDocument | None) -> None:
    """Step 4.0 — cross-check the workflow repeat block against the header capability flag.

    Args:
        header: The parsed pipeline header (source of the ``repeatable``
            capability flag).
        workflow: The declarative workflow instructions, or ``None`` when no
            workflow is applied (never an error — no block, no conflict).

    Raises:
        StructuralError: When the workflow document carries a repeat block
            and the parsed header's ``repeatable`` flag is ``False``. The
            workflow parser never sees the pipeline; this cell owns the
            cross-reference check, and it fires BEFORE every reconstruction
            error (extend refs, stage names, skip guards) so the conflict
            surfaces first.
    """
    if workflow is not None and workflow.repeat is not None and not header.repeatable:
        raise StructuralError(
            "workflow repeat block requires a repeatable pipeline; author repeatable: true in the pipeline header"
        )


def _repeat_emission(header: PipelineHeader, workflow: WorkflowDocument | None) -> FlowRepeat | None:
    """Step 6 — build the compiled repeat directive from the capability flag and the workflow block.

    Args:
        header: The parsed pipeline header (source of the ``repeatable``
            capability flag).
        workflow: The declarative workflow instructions, or ``None`` when no
            workflow is applied.

    Returns:
        ``None`` when the header's ``repeatable`` flag is ``False`` (the key
        is omitted from the output entirely — byte-identical compilation);
        otherwise ALWAYS a ``FlowRepeat`` — built from the authored keys of
        the workflow's ``WorkflowRepeat`` block when the workflow carries
        one (authored keys only, no materialized defaults; an authored
        ``0`` compiles as ``0``), else an instance carrying no key (the
        scalar form — an absent workflow document and a workflow-free
        compilation both land here).
    """
    if not header.repeatable:
        return None

    if workflow is not None and workflow.repeat is not None:
        authored: WorkflowRepeat = workflow.repeat

        return FlowRepeat(max_cycles=authored.max_cycles, keep_runs=authored.keep_runs)

    return FlowRepeat()


def _is_assistant_declaration(entry: WorkflowAssistant) -> bool:
    """Return ``True`` when ``entry`` is a declaration (any of the five authoring fields is present).

    Args:
        entry: One attachment entry (or catalog entry) of the workflow. The
            discriminator is PRESENCE, not truthiness — ``prompt: ""``,
            ``skills: []``, and ``env: {}`` are authored values that make
            the entry a declaration; a reference carries none of the five
            fields (``gate``/``when`` are attachment parameters, never
            content).

    Returns:
        ``True`` when any of ``prompt``, ``skills``, ``agent``, ``delegate``,
        ``env`` is not ``None`` — the five-field declaration rule shared by
        every consuming cell.
    """
    return (
        entry.prompt is not None
        or entry.skills is not None
        or entry.agent is not None
        or entry.delegate is not None
        or entry.env is not None
    )


def _assistant_collision(name: str, first_site: str, second_site: str) -> StructuralError:
    """Build the both-sites collision error of the one global assistant namespace.

    Args:
        name: The colliding assistant name.
        first_site: The authoring site of the earlier declaration.
        second_site: The authoring site of the later declaration.

    Returns:
        The ``StructuralError`` naming the name and both sites — the single
        collision message shape shared by every pair of authoring surfaces
        (catalog, inline, pipeline).
    """
    return StructuralError(f"duplicate assistant name: {name} ({first_site}, {second_site})")


def _pipeline_declaration_index(
    expanded: list[PhaseStep | StageStep],
    expanded_ids: dict[str, list[str]],
) -> tuple[dict[str, dict[str, PipelineAssistant]], dict[str, str]]:
    """Build the pipeline declaration index and its name-site map (step 4.10, input B).

    Args:
        expanded: The loop-expanded working step sequence — the source of each
            produced id's declarations (every copy of one base carries the
            same deep-copied map by construction).
        expanded_ids: The base-name → produced-ids map (every final id appears
            in exactly one produced-ids list). Read-only input — the walk
            order (working-body order) fixes the collision-error site order.

    Returns:
        The ``(index, name_sites)`` pair — the base-stage → declarations map
        (base stages carrying a non-empty ``assistants`` field only) and the
        name → ``pipeline.<base>.assistants.<name>`` site map in the same
        order.

    Raises:
        StructuralError: When a pipeline name repeats across two base stages
            — the both-sites collision error (the pipeline-vs-pipeline case
            of the one global uniqueness domain).
    """
    steps_by_id = {step.name: step for step in expanded}
    index: dict[str, dict[str, PipelineAssistant]] = {}
    name_sites: dict[str, str] = {}

    for base_name, produced_ids in expanded_ids.items():
        decls = steps_by_id[produced_ids[0]].assistants or {}

        if not decls:
            continue

        index[base_name] = decls

        for name in decls:
            site = f"pipeline.{base_name}.assistants.{name}"

            if name in name_sites:
                raise _assistant_collision(name, name_sites[name], site)
            name_sites[name] = site

    return index, name_sites


def _assistant_namespace(
    workflow: WorkflowDocument,
    pipeline_decls: dict[str, dict[str, PipelineAssistant]],
) -> dict[str, tuple[WorkflowAssistant, str]]:
    """Build the assistant namespace with each declaration's authoring site.

    Args:
        workflow: The declarative workflow instructions. The catalog comes
            first (authored order), then every inline stage declaration in
            authored stage order. A declaration-shaped entry whose name the
            SAME stage's pipeline body declares is NOT a member — it is an
            extension of that declaration (the veto/extension merge consumes
            it in ``_assemble_stage_attachments``).
        pipeline_decls: The base-stage → declarations index (from
            ``_pipeline_declaration_index``) — the origin knowledge that
            separates an extension entry from a full inline declaration.

    Returns:
        The name → (declaration, site) map every attachment reference
        resolves against — the site is ``workflow.assistants.<name>`` for a
        catalog entry and ``workflow.stages.<stage>.assistants.<name>`` for
        an inline declaration (the content check names it). Pipeline
        declarations are NOT members — they join the one global uniqueness
        domain through the caller's index check, never here.

    Raises:
        StructuralError: When a declaration name repeats across two DIFFERENT
            workflow sites — an inline declaration colliding with a catalog
            entry or with an inline declaration of another stage — the
            both-sites collision error (the parse-time duplicate-name
            guarantee is gone; compilation owns the workflow-side
            uniqueness). A same-site repeat (two map keys of one stage
            sharing a name) raises nothing here — the per-stage duplicate
            guard of ``_assemble_stage_attachments`` owns that text.
    """
    namespace: dict[str, tuple[WorkflowAssistant, str]] = {}

    for name, entry in workflow.assistants.items():
        site = f"workflow.assistants.{name}"

        if name in namespace:
            raise _assistant_collision(name, namespace[name][1], site)
        namespace[name] = (entry, site)

    for stage_name, stage in workflow.stages.items():
        stage_decls = pipeline_decls.get(stage_name) or {}

        for entry in (stage.assistants or {}).values():
            if not _is_assistant_declaration(entry):
                continue
            if entry.name in stage_decls:
                # An extension of the stage's own pipeline declaration — the
                # merge consumes it; it is never a namespace member.
                continue

            site = f"workflow.stages.{stage_name}.assistants.{entry.name}"

            if entry.name in namespace:
                if namespace[entry.name][1] != site:
                    raise _assistant_collision(entry.name, namespace[entry.name][1], site)
                # A same-site repeat — two map keys of one stage sharing a
                # name, reachable only programmatically — is the duplicate the
                # per-stage guard of ``_assemble_stage_attachments`` rejects
                # with its own text; the namespace keeps the first.
                continue

            namespace[entry.name] = (entry, site)

    return namespace


def _join_prompt(pipeline_prompt: str | None, workflow_prompt: str | None) -> str | None:
    """Join a pipeline declaration's prompt with its workflow extension text.

    Args:
        pipeline_prompt: The pipeline declaration's authored prompt, or
            ``None``.
        workflow_prompt: The extension entry's authored prompt, or ``None``.

    Returns:
        The joined text — both sides authored → the pipeline text, one blank
        line, then the workflow text; a single authored side → that text
        alone; neither → ``None``. The join is by PRESENCE, not truthiness:
        an authored empty string participates (an empty pipeline prompt
        yields the two-segment text with a leading blank line), so ``None``
        stays the only non-joining side.
    """
    if pipeline_prompt is None:
        return workflow_prompt

    if workflow_prompt is None:
        return pipeline_prompt

    return f"{pipeline_prompt}\n\n{workflow_prompt}"


def _expand_skills(pipeline_skills: list[str] | None, workflow_skills: list[str] | None) -> list[str] | None:
    """Expand a pipeline declaration's skills with its workflow extension list.

    Args:
        pipeline_skills: The pipeline declaration's authored skills, or
            ``None``.
        workflow_skills: The extension entry's authored skills, or ``None``.

    Returns:
        The expanded list — declaration entries first, then the extension's,
        deduplicated by value preserving the first occurrence; a single
        authored side → that list alone (an authored empty list is a value
        that survives); neither → ``None``.
    """
    if pipeline_skills is None:
        return workflow_skills

    if workflow_skills is None:
        return pipeline_skills

    merged: list[str] = []
    seen: set[str] = set()

    for skill in pipeline_skills + workflow_skills:
        if skill not in seen:
            seen.add(skill)
            merged.append(skill)

    return merged


def _team_members(workflow: WorkflowDocument) -> list[FlowTeamMember]:
    """Build the team list — one member per catalog entry in authored order.

    Args:
        workflow: The declarative workflow instructions (source of the
            catalog). Only catalog entries become team members — an inline
            stage declaration attaches to its stage(s) without joining the
            run-level team.

    Returns:
        The ``FlowTeamMember`` list in catalog order — ``instruction`` is the
        authored prompt (the empty string when none), ``skills`` the authored
        list (empty when none); an empty catalog yields an empty list.
    """
    return [
        FlowTeamMember(
            id=name,
            title=name,
            profile=f"{_PROFILE_PREFIX}{name}",
            instruction=(entry.prompt if entry.prompt is not None else ""),
            skills=(entry.skills if entry.skills is not None else []),
        )
        for name, entry in workflow.assistants.items()
    ]


def _translate_body_agents(body: dict[str, Any]) -> list[str]:
    """Return the translated agents of ``body`` — authored roles, else the default.

    Args:
        body: One working step body (the same body ``_canonical_fields``
            translates later). Raw ``roles`` — not yet translated.

    Returns:
        ``[translate_role(role) for role in roles]`` when the body carries a
        usable ``roles`` list, else ``list(_DEFAULT_AGENTS)`` — the same value
        the stage assembly emits as ``agents``.

    Raises:
        StructuralError: When the verbatim ``roles`` list carries a non-``str``
            element — the same guard ``_inject_defaults`` applies, mirrored
            here because the attachment checks run BEFORE that translation
            pass (a raw ``TypeError`` from the alias lookup must never escape
            ``compile_flow``).
    """
    if _has_usable_roles(body):
        for role in body["roles"]:
            if not isinstance(role, str):
                raise StructuralError(f"non-str value in stage roles list: {role!r}")

        return [translate_role(role) for role in body["roles"]]

    return list(_DEFAULT_AGENTS)


def _reject_attachment_body(site: str, assistant_name: str, body: dict[str, Any]) -> None:
    """Reject an attachment on a body that cannot host one (checks 3 and 4 of step 4.10).

    Args:
        site: The attachment's authoring-site prefix —
            ``workflow.stages.<base>`` for a workflow entry, ``pipeline.<base>``
            for a pipeline declaration (the D2 site) — used in the error
            messages.
        assistant_name: The attached assistant's name, used in the error
            messages.
        body: One produced copy's working body (each loop-expanded copy is
            checked).

    Raises:
        StructuralError: When ``body`` carries ``script`` (a script stage has
            no prompt surface to attach to), or when the body's translated
            agents are exactly ``["planning"]`` — a planning-only stage
            delegates its thinking and accepts no assistants. The comparison
            is TRANSLATED, so an authored ``roles: [planning]`` equals
            ``roles: [planner]``.
    """
    if "script" in body:
        raise StructuralError(f"assistant is forbidden on a script stage in {site}: {assistant_name}")

    if _translate_body_agents(body) == ["planning"]:
        raise StructuralError(f"assistant is forbidden on a planning-only stage in {site}: {assistant_name}")


def _assemble_stage_attachments(  # noqa: C901, PLR0913, PLR0917 — the assembly threads every resolution source of the two surfaces
    base_name: str,
    produced_ids: list[str],
    effective: dict[str, WorkflowStage],
    pipeline_decls: dict[str, dict[str, PipelineAssistant]],
    bodies: dict[str, dict[str, Any]],
    namespace: dict[str, WorkflowAssistant],
    catalog: dict[str, WorkflowAssistant],
    skills_warned: set[str],
) -> tuple[list[FlowAssistant], list[tuple[str, str | None, list[str] | None]]]:
    """Assemble one base stage's effective attachments over the two authoring surfaces.

    Args:
        base_name: The base stage id (the authoring site of every error).
        produced_ids: The ids this base produced — one attachment list is
            shared by every copy.
        effective: The resolved per-stage override map (from
            ``_effective_overrides``), keyed by stage name — the source of
            the stage's workflow entries (``{}`` without a workflow).
        pipeline_decls: The base-stage → declarations index (from
            ``_pipeline_declaration_index``).
        bodies: The produced-id → working-body map (the script/planning
            checks run per copy).
        namespace: The assistant namespace (from ``_assistant_namespace``,
            unwrapped to its entries at this boundary) — the resolution
            source of every reference. Pipeline declarations are NOT members
            — a name pipeline-declared by another stage is invisible here
            (the visibility rule).
        catalog: The workflow's assistant catalog (``workflow.assistants``) —
            the no-warning set of the inline-skills WARNING.
        skills_warned: The once-per-name WARNING guard, threaded across
            stages by the caller.

    Returns:
        The ``(assembled, attached_pipeline)`` pair — the stage's
        ``FlowAssistant`` list (pipeline declarations first in authored
        order, then workflow entries in authored order) and the
        ``(name, effective_prompt, effective_skills)`` records feeding the
        team emission (vetoed declarations never collect).

    Raises:
        StructuralError: On the assembly checks, in contract order: a skip
            entry targeting no pipeline declaration of the stage; an unknown
            reference; a when-less entry naming no pipeline declaration of
            the stage (the origin-aware check — an extension inherits its
            declaration's ``when``); the same name twice in one stage's
            effective entry map (a programmatic contribution — an authored
            map cannot repeat a key); an attachment on a script or
            planning-only body (each copy checked, with the attachment's own
            site prefix — ``pipeline.<base>`` or ``workflow.stages.<base>``).
    """
    stage = effective.get(base_name)
    wf_entries = (stage.assistants if stage is not None else None) or {}
    decls = pipeline_decls.get(base_name) or {}

    assembled: list[FlowAssistant] = []
    attached_pipeline: list[tuple[str, str | None, list[str] | None]] = []
    seen: set[str] = set()

    # Pipeline declarations first (authored order) — the veto or the
    # extension merge; a workflow entry of the same name is consumed here.
    for name, decl in decls.items():
        entry = wf_entries.get(name)

        if entry is not None and entry.skip is True:
            continue

        eff_when = entry.when if entry is not None and entry.when is not None else decl.when
        eff_gate = entry.gate if entry is not None and entry.gate is not None else decl.gate
        eff_prompt = _join_prompt(decl.prompt, entry.prompt if entry is not None else None)
        eff_skills = _expand_skills(decl.skills, entry.skills if entry is not None else None)

        for produced_id in produced_ids:
            _reject_attachment_body(f"pipeline.{base_name}", name, bodies[produced_id])

        assembled.append(
            FlowAssistant(
                profile=f"{_PROFILE_PREFIX}{name}",
                title=name,
                instruction=(eff_prompt if eff_prompt is not None else ""),
                mode=_GATE_MODE[eff_gate],
                trigger=_attachment_trigger(eff_gate, eff_when),
            )
        )
        attached_pipeline.append((name, eff_prompt, eff_skills))

    # Workflow entries second (authored order) — the origin-aware reference
    # and inline resolution.
    for name, entry in wf_entries.items():
        if name in decls:
            continue

        if entry.skip is True:
            raise StructuralError(
                f"skip targets a pipeline-declared assistant in workflow.stages.{base_name}.assistants.{entry.name}"
            )

        # Check 1 — a reference must name a namespace member; a declaration
        # is its own source.
        source = entry if _is_assistant_declaration(entry) else namespace.get(entry.name)

        if source is None:
            raise StructuralError(f"unknown assistant reference in workflow.stages.{base_name}: {entry.name}")

        # Check 2 — the origin-aware ``when`` check: an entry naming no
        # pipeline declaration of the stage authors its engagement timing.
        if entry.when is None:
            raise StructuralError(f"when is required in workflow.stages.{base_name}.assistants.{entry.name}")

        # Check 3 — the same name twice in one stage's effective attachment
        # map (a programmatic contribution — an authored map cannot repeat a
        # key; the guard stays as defense).
        if entry.name in seen:
            raise StructuralError(f"duplicate assistant in workflow.stages.{base_name}: {entry.name}")
        seen.add(entry.name)

        # Checks 4+5 — every produced copy's body must accept the attachment.
        for produced_id in produced_ids:
            _reject_attachment_body(f"workflow.stages.{base_name}", entry.name, bodies[produced_id])

        # A reference takes the declaration's ``prompt`` while keeping its
        # OWN ``gate``/``when``; a declaration is its own source for every
        # field. A CATALOG declaration's ``skills`` reach the engine through
        # its ``team`` member entry (the engine strict-parses stage entries
        # and rejects a ``skills`` key there); an inline declaration has no
        # team member, so its authored ``skills`` have no channel — warn
        # instead of dropping them silently.
        if source.skills is not None and entry.name not in catalog and entry.name not in skills_warned:
            skills_warned.add(entry.name)
            logger.warning(
                "compile_flow: skills of an inline assistant declaration cannot "
                "reach the engine; declare the assistant in the catalog to deliver them",
                extra={"stage": base_name, "assistant": entry.name},
            )

        # The entry's ``gate`` is absence-preserving — an un-authored gate
        # (a programmatic or overlay-merged entry) materializes ``False``
        # here; an authored ``False`` stays an authored value.
        gate = entry.gate if entry.gate is not None else False

        assembled.append(
            FlowAssistant(
                profile=f"{_PROFILE_PREFIX}{entry.name}",
                title=entry.name,
                instruction=(source.prompt if source.prompt is not None else ""),
                mode=_GATE_MODE[gate],
                trigger=_attachment_trigger(gate, entry.when),
            )
        )

    return assembled, attached_pipeline


@dataclass(kw_only=True)
class _CollaborationEmission:
    """The step-4.10 result — the collaboration block, the team list, and the per-id attachments.

    Args:
        block: The compiled collaboration block — constructed on EVERY
            compilation (``mode: assistants`` always; ``max_depth`` the
            authored delegation depth or ``None``).
        team: The compiled team list — one ``FlowTeamMember`` per catalog
            entry in authored order; empty when the workflow carries no
            catalog (the serializer then omits the key).
        assistants_by_id: The final-id → attachment-entries map consumed per
            step by ``_canonical_fields`` — the same list for every
            loop-expanded copy of one base stage.
    """

    block: FlowCollaboration
    team: list[FlowTeamMember]
    assistants_by_id: dict[str, list[FlowAssistant]]


def _collaboration_emission(
    workflow: WorkflowDocument | None,
    effective: dict[str, WorkflowStage],
    expanded: list[PhaseStep | StageStep],
    expanded_ids: dict[str, list[str]],
) -> _CollaborationEmission:
    """Step 4.10 — the single place both authoring documents meet: assemble every stage's attachments.

    Computes the collaboration block, the team list, and the per-id
    attachment entries over the two authoring surfaces — the workflow's
    collaboration instructions and the pipeline stage-body declarations.

    Args:
        workflow: The declarative workflow instructions, or ``None`` when no
            workflow is applied — the namespace and the workflow entries are
            empty, so the pipeline declarations still assemble (attachments
            on every run, SC1), the team draws from the pipeline
            declarations alone, and the block emits with no ``max_depth``.
        effective: The resolved per-stage override map (from
            ``_effective_overrides``), keyed by stage name. Read-only input —
            the source of each stage's workflow entries.
        expanded: The loop-expanded working step sequence. Read-only input —
            the source of each produced id's declarations and body.
        expanded_ids: The base-name → produced-ids map (from ``_expand_loops``
            on the workflow path, the identity map on the workflow-less
            path). Read-only input — the assembly walk order (working-body
            order) fixes the team's pipeline-member order.

    Returns:
        The ``_CollaborationEmission``. The block is unconditional (every
        compiled flow carries it); the team lists the catalog members in
        authored order, then one member per attached pipeline declaration in
        working-body order (loop copies collapse to their base stage's first
        occurrence; vetoed and stage-skipped declarations never join); the
        attachment entries derive from the per-stage assembly — pipeline
        declarations first, workflow entries second — the same list mapped
        onto every produced id of the base stage. The emission is
        byte-stable — the only diagnostic is the WARNING logged for an
        emitted inline declaration whose authored ``skills`` have no engine
        channel (never an output-side key).

    Raises:
        StructuralError: On the step-4.10 checks, in contract order: a name
            collision across the one global namespace (catalog, inline,
            pipeline declarations — both authoring sites named); a namespace
            member resolving neither ``prompt`` nor ``skills`` (the content
            check); then the per-stage assembly checks (see
            ``_assemble_stage_attachments``).
    """
    pipeline_decls, pipeline_name_sites = _pipeline_declaration_index(expanded, expanded_ids)

    if workflow is None:
        namespace: dict[str, tuple[WorkflowAssistant, str]] = {}
        catalog: dict[str, WorkflowAssistant] = {}
    else:
        namespace = _assistant_namespace(workflow, pipeline_decls)
        catalog = workflow.assistants

        # The pipeline side of the one global uniqueness domain — every
        # pipeline name is checked against the workflow namespace (an
        # extension entry of the same stage never joined it).
        for name, site in pipeline_name_sites.items():
            if name in namespace:
                raise _assistant_collision(name, namespace[name][1], site)

    # The content check — every namespace member must resolve a prompt or a
    # skills list after the overlay merge; an override-style entry naming an
    # assistant no tool delivered stops compilation with a readable error
    # naming it and its authoring site. A reference (``gate``/``when`` only)
    # is never a namespace member; a pipeline declaration is not a member
    # either (the parse-time content rule covers it).
    for name, (entry, site) in namespace.items():
        if entry.prompt is None and entry.skills is None:
            raise StructuralError(f"assistant {name} at {site} resolves neither prompt nor skills")

    declarations = {name: entry for name, (entry, _site) in namespace.items()}
    bodies = {step.name: step.body for step in expanded}

    assistants_by_id: dict[str, list[FlowAssistant]] = {}
    attached_pipeline: list[tuple[str, str | None, list[str] | None]] = []
    skills_warned: set[str] = set()

    for base_name, produced_ids in expanded_ids.items():
        assembled, records = _assemble_stage_attachments(
            base_name,
            produced_ids,
            effective,
            pipeline_decls,
            bodies,
            declarations,
            catalog,
            skills_warned,
        )
        attached_pipeline.extend(records)

        if assembled:
            for produced_id in produced_ids:
                assistants_by_id[produced_id] = assembled

    team = _team_members(workflow) if workflow is not None else []

    # The pipeline-declared members — one per attached record in collection
    # order (pipeline body stage order; authored order within a stage); a
    # name joins exactly once (the namespace uniqueness guarantees it).
    team.extend(
        FlowTeamMember(
            id=name,
            title=name,
            profile=f"{_PROFILE_PREFIX}{name}",
            instruction=(eff_prompt if eff_prompt is not None else ""),
            skills=(eff_skills if eff_skills is not None else []),
        )
        for name, eff_prompt, eff_skills in attached_pipeline
    )

    max_depth = workflow.delegation.depth if workflow is not None and workflow.delegation is not None else None

    return _CollaborationEmission(
        block=FlowCollaboration(mode="assistants", max_depth=max_depth),
        team=team,
        assistants_by_id=assistants_by_id,
    )


def _reject_gate_body(stage_name: str, body: dict[str, Any]) -> None:
    """Reject a gate on a body that cannot host one (the step-4.11 body checks).

    Args:
        stage_name: The BASE stage id, used in the error messages —
            SOURCE-NEUTRAL (no authoring-site prefix): the combined gate list
            may carry pipeline-only checks, so a pipeline gate on a script
            stage must fail with ``workflow=None`` too.
        body: The ORIGINAL produced copy's working body (the copies share
            shape, so the first produced id's body decides for all of them).

    Raises:
        StructuralError: When ``body`` carries ``script`` (a script stage
            has no prompt surface to gate), or when the body's translated
            agents are exactly ``["planning"]`` — a planning-only stage
            delegates its thinking and cannot host a completion gate. The
            comparison is TRANSLATED, so an authored ``roles: [planning]``
            equals ``roles: [planner]``.
    """
    if "script" in body:
        raise StructuralError(f"gates are forbidden on a script stage in {stage_name}")

    if _translate_body_agents(body) == ["planning"]:
        raise StructuralError(f"gates are forbidden on a planning-only stage in {stage_name}")


def _verify_step_from_authored(stage_name: str, index: int, step: WorkflowGateStep) -> FlowVerifyStep:
    """Build one emitted verify step from an authored check step (step 4.11).

    Args:
        stage_name: The BASE stage id (the authoring site —
            ``workflow.stages.NAME``), used in the error message.
        index: The step's position in the stage's effective gates list,
            used in the error message.
        step: One authored ``WorkflowGateStep`` of a stage's effective gates
            list. Exactly one of ``script``/``agent`` is not ``None`` and
            ``prompt`` is ``None`` on a shell step (both parse guarantees,
            re-checked here).

    Returns:
        The ``FlowVerifyStep`` mirror: a shell step carries ``run`` with the
        timeout materialized to ``"1h"`` when not authored (a goga-side
        product default, not an engine contract); an AI step carries
        ``command`` composed agent-aware — the ``claude`` agent composes the
        bare alias ``claude`` (the engine's credential exception for AI
        verifiers applies only to a command that is exactly ``claude``), every
        other agent composes the in-container wrapper path — directly, no
        host-side resolution, no agent-name existence check — and materializes
        NO timeout default. ``name`` and ``prompt`` carry verbatim; an
        authored ``timeout`` carries verbatim either way.

    Raises:
        StructuralError: When ``step`` carries both or neither of
            ``script``/``agent``, or carries ``prompt`` alongside ``script``
            (the engine accepts ``prompt`` on AI steps only). Authored files
            hit the parser's own checks first; a programmatic workflow (a
            tool contribution rides the overlay merge without a parse) can
            reach the compiler with a degenerate step, and the guard names
            the authoring site with the parser's message instead of
            composing a wrapper path over a ``None`` agent or emitting a
            ``run``+``prompt`` step the engine rejects at load.
    """
    if (step.script is None) == (step.agent is None):
        raise StructuralError(
            f"gates step must carry exactly one of script/agent in workflow.stages.{stage_name}.gates[{index}]",
        )

    if step.prompt is not None and step.script is not None:
        # The engine accepts ``prompt`` on AI steps only — the parser binds
        # it to an agent step at authoring time; the guard mirrors that
        # binding for a programmatic workflow (same defensive surface).
        raise StructuralError(
            f"prompt is forbidden on a script gate step in workflow.stages.{stage_name}.gates[{index}]",
        )

    if step.script is not None:
        return FlowVerifyStep(
            name=step.name,
            run=step.script,
            timeout=(step.timeout if step.timeout is not None else "1h"),
            prompt=step.prompt,
        )

    return FlowVerifyStep(
        name=step.name,
        command=(
            _BARE_VERIFY_AGENT if step.agent == _BARE_VERIFY_AGENT else _WRAPPER_PATH_TEMPLATE.format(agent=step.agent)
        ),
        timeout=step.timeout,
        prompt=step.prompt,
    )


def _verify_step_from_pipeline(
    stage_name: str,
    index: int,
    step: PipelineGateStep,
    stage_agent: str | None,
    global_agent: str | None,
) -> FlowVerifyStep:
    """Build one emitted verify step from one typed pipeline gate step (step 4.11).

    Args:
        stage_name: The BASE stage id, used in the error message.
        index: The step's position in the stage's pipeline gates list, used
            in the error message.
        step: One typed ``PipelineGateStep`` of the stage's own ``gates``
            list — exactly one of ``script``/``prompt`` is not ``None`` and
            the payload is a non-empty string on every parsed instance
            (parse-time guarantees, re-checked here for a programmatic
            instance constructed directly).
        stage_agent: The effective stage agent — the workflow stage override
            (including the extend-entry agent where that authoring origin
            applies), or ``None`` when the stage carries none. The FIRST
            tier of the resolution chain.
        global_agent: The caller-resolved effective global agent — the
            SECOND tier, consumed only by this converter (a workflow AI step
            never reads it).

    Returns:
        The ``FlowVerifyStep`` mirror of the pipeline step: a script step
        carries ``run`` with the timeout materialized to the fixed
        pipeline-script default ``"1h"`` (a goga-side product default, not an
        engine contract); a prompt step carries ``command`` composed
        agent-aware along the chain ``stage_agent → global_agent →
        ``"claude"`` — the resolved ``claude`` composes the bare alias (the
        engine's credential exception for AI verifiers applies only to a
        command that is exactly ``claude``), every other value (including an
        accepted empty string) composes the in-container wrapper path — and
        NO timeout at all (the prompt form is timeout-free).

    Raises:
        StructuralError: When ``step`` carries both or neither of
            ``script``/``prompt`` (a degenerate programmatic instance — the
            parser enforces the exclusivity on authored files), or when the
            selected payload is not a non-empty string (the degenerate-payload
            arm) — both name the same site and message, so a degenerate model
            never composes a wrapper path over a non-string payload.
    """
    if (step.script is None) == (step.prompt is None):
        raise StructuralError(
            f"pipeline gate step must carry exactly one of script/prompt in stage {stage_name}.gates[{index}]",
        )

    payload = step.script if step.script is not None else step.prompt

    if not isinstance(payload, str) or not payload.strip():
        raise StructuralError(
            f"pipeline gate step must carry exactly one of script/prompt in stage {stage_name}.gates[{index}]",
        )

    if step.script is not None:
        return FlowVerifyStep(name=step.name, run=step.script, timeout="1h")

    agent = next((value for value in (stage_agent, global_agent) if value is not None), _BARE_VERIFY_AGENT)

    return FlowVerifyStep(
        name=step.name,
        command=(_BARE_VERIFY_AGENT if agent == _BARE_VERIFY_AGENT else _WRAPPER_PATH_TEMPLATE.format(agent=agent)),
        prompt=step.prompt,
        timeout=None,
    )


def _verify_from_steps(
    steps: list[FlowVerifyStep],
    settings: WorkflowGates | None,
    pipeline_step_count: int = 0,
    workflow_stage_name: str | None = None,
) -> FlowVerify:
    """Build the stage gate from its compiled steps, the settings block, and the source boundary.

    Args:
        steps: The compiled verify steps of one gated stage, in authored
            order — the pipeline prefix first, then the workflow suffix.
        settings: The workflow-level gates settings block, or ``None`` when
            the workflow authored none (``gates is not None`` ⇔ at least one
            authored key — the parser normalizes emptiness to ``None``).
        pipeline_step_count: The number of leading steps compiled from the
            pipeline stage's own ``gates`` — the source boundary prefix.
        workflow_stage_name: The base stage id whose effective workflow
            gates contribute the trailing steps, or ``None`` when no
            workflow stage contributes.

    Returns:
        The ``FlowVerify``: with settings authored, the container form — the
        authored keys only, translated into the engine vocabulary
        (``patience`` → ``review_patience``, ``max_iterations`` →
        ``max_failures``, ``fresh_correction`` unchanged); without settings,
        an instance carrying no setting IS the list emission form. Either
        way the source boundary rides on the instance — in-memory only,
        never serialized.
    """
    if settings is None:
        return FlowVerify(
            steps=steps,
            pipeline_step_count=pipeline_step_count,
            workflow_stage_name=workflow_stage_name,
        )

    return FlowVerify(
        steps=steps,
        max_failures=settings.max_iterations,
        review_patience=settings.patience,
        fresh_correction=settings.fresh_correction,
        pipeline_step_count=pipeline_step_count,
        workflow_stage_name=workflow_stage_name,
    )


def _gates_emission(
    workflow: WorkflowDocument | None,
    effective: dict[str, WorkflowStage],
    expanded: list[PhaseStep | StageStep],
    expanded_ids: dict[str, list[str]],
    global_agent: str | None,
) -> dict[str, FlowVerify]:
    """Step 4.11 — translate every gated stage's COMBINED check list into per-id stage gates.

    Args:
        workflow: The declarative workflow instructions, or ``None`` for a
            workflow-less compile (settings ``None``). The settings source is
            ``workflow.gates``.
        effective: The resolved per-stage override map (from
            ``_effective_overrides``), keyed by stage name — empty on the
            workflow-less path. Read-only input — the source of each stage's
            effective workflow gates list (the extension suffix) and of the
            effective stage agent feeding the pipeline prompt chain.
        expanded: The loop-expanded working step sequence — the source of each
            produced id's body for the script/planning checks and of the
            pipeline gates list (the baseline prefix; loop copies carry a
            deep copy of the base gates, so the first produced id decides for
            the group). Skipped stages are already removed, so their gates
            are never checked.
        expanded_ids: The base-name → produced-ids map from ``_expand_loops``
            or the identity map for a workflow-less compile. Read-only input.
        global_agent: The caller-resolved effective global agent — the
            middle tier of the pipeline prompt step's agent chain. Consumed
            ONLY by the pipeline prompt converter; a workflow AI step never
            reads it (its explicit-agent requirement stays).

    Returns:
        The final-id → gate map. One ``FlowVerify`` is built per gated base
        stage — the pipeline checks in authored order first, then the
        effective workflow checks in authored order (concatenated, never
        merged by name; duplicate labels stay independent) — and mapped onto
        every produced id of that base name (the same object shared across
        its loop-expanded copies — ``_canonical_fields`` deep-copies it per
        stage at assembly); ungated stages map to nothing. The settings ride
        on every gated stage iff the workflow-level block authored any key.
        The gate records the source boundary: ``pipeline_step_count`` equals
        the pipeline prefix length (the workflow check at authored index
        ``i`` occupies compiled index ``pipeline_step_count + i``) and
        ``workflow_stage_name`` is the base stage id exactly when a workflow
        stage contributed steps.

    Raises:
        StructuralError: When distinct source stages in a flow with gates share a final id,
        when a gated stage's body carries ``script``, when
        its translated agents are exactly ``["planning"]``, when a pipeline
        check step is degenerate (see ``_verify_step_from_pipeline``), or
        when a workflow check step carries both or neither of
        ``script``/``agent`` (see ``_verify_step_from_authored``) — each
        check runs once per stage name on the first produced copy's body
        (the copies share shape), after skip removal and loop expansion.
    """
    settings = workflow.gates if workflow is not None else None
    steps_by_id = {step.name: step for step in expanded}
    # The base-name map already collapses repeated phase names.
    if len(steps_by_id) < len(expanded) and (
        any(step.gates for step in expanded) or any(effective[name].gates for name in expanded_ids if name in effective)
    ):
        counts = Counter(step.name for step in expanded)
        duplicate_id = next(stage_id for stage_id, count in counts.items() if count > 1)
        sources = ", ".join(repr(base_name) for base_name, ids in expanded_ids.items() if duplicate_id in ids)
        raise StructuralError(f"duplicate stage id {duplicate_id!r} from {sources}")

    verify_by_id: dict[str, FlowVerify] = {}

    for base_name, produced_ids in expanded_ids.items():
        wf = effective.get(base_name)
        first_step = steps_by_id[produced_ids[0]]
        pipeline_gates = first_step.gates or []
        wf_gates = (wf.gates or []) if wf is not None else []
        combined = pipeline_gates + wf_gates
        if not combined:
            continue

        # The first produced copy's body decides for the whole group — the
        # copies share shape (deep copies of one override-applied body).
        _reject_gate_body(base_name, first_step.body)

        stage_agent = wf.agent if wf is not None else None
        pipeline_steps = [
            _verify_step_from_pipeline(base_name, index, gate, stage_agent, global_agent)
            for index, gate in enumerate(pipeline_gates)
        ]
        wf_steps = [_verify_step_from_authored(base_name, index, authored) for index, authored in enumerate(wf_gates)]
        verify = _verify_from_steps(
            pipeline_steps + wf_steps,
            settings,
            pipeline_step_count=len(pipeline_steps),
            workflow_stage_name=base_name if wf_steps else None,
        )

        for produced_id in produced_ids:
            verify_by_id[produced_id] = verify

    return verify_by_id


def _merge_skills(
    pipeline_skills: list[str] | None,
    workflow_skills: list[str] | None,
) -> list[str] | None:
    """Merge pipeline-file and workflow-stage skills, deduplicating by value.

    Args:
        pipeline_skills: The stage's pipeline-file ``skills`` value, or
            ``None``; a non-list value (the verbatim-parsed body may carry any
            type) is treated as empty.
        workflow_skills: The workflow-stage ``skills`` override (always a
            ``list[str]`` or ``None``), or ``None``.

    Returns:
        The merged deduplicated list — pipeline-file skills first (source
        order), then workflow skills, first occurrence kept — or ``None``
        when both inputs are empty (the absence marker that keeps an absent
        ``skills`` key absent).
    """
    pipeline_list = pipeline_skills if isinstance(pipeline_skills, list) else []
    merged: list[str] = []
    seen: set[str] = set()

    for skill in pipeline_list + (workflow_skills or []):
        # Only ``str`` skills are kept; a verbatim pipeline-file ``skills`` list may
        # otherwise carry unhashable (dict/list) or non-str elements, which would
        # raise ``TypeError`` on ``skill not in seen`` or pollute the ``list[str]``
        # result. ``workflow_skills`` is always ``list[str]`` (validated upstream).
        if isinstance(skill, str) and skill not in seen:
            seen.add(skill)
            merged.append(skill)

    return merged if merged else None


def _compose_agent_command(body: dict[str, Any], name: str, agent: str) -> None:
    """Compose one stage's agent override into the working body's ``command`` slot.

    Args:
        body: The working step body (mutated in place on success).
        name: The stage name — the authoring site, used in the error message.
        agent: The effective agent id.

    Raises:
        StructuralError: When the body authors ``script`` — the stage's
            action is the script, and the composed ``command`` would ride the
            flow-file beside it with no defined engine precedence (same
            exclusivity family as ``_reject_conflicting_stage_action``).
    """
    if "script" in body:
        raise StructuralError(f"agent is forbidden on a script stage in workflow.{name}: {agent}")

    body["command"] = _WRAPPER_PATH_TEMPLATE.format(agent=agent)


def _apply_per_stage_overrides(
    steps: list[PhaseStep | StageStep],
    effective: dict[str, WorkflowStage],
) -> None:
    """Inject per-stage agent/prompt/skills/approve overrides into the matching step bodies.

    Args:
        steps: The working (deep-copied) step sequence to mutate in place.
        effective: The resolved per-stage override map (from
            ``_effective_overrides``), keyed by stage name; a not-found name
            is a silent skip (a stage removed at 4skip — 4pre already
            rejected unknown names). The ``approve`` directive is threaded
            under ``_APPROVE_SENTINEL`` (read and dropped in
            ``_canonical_fields``; a ``None`` sentinel means no directive),
            and the tri-state ``manual`` rewrites the working ``trigger`` —
            ``True`` forces manual, ``False`` cancels it, ``None`` leaves it.

    Raises:
        StructuralError: When an ``agent`` instruction targets a stage whose
            body authors ``script`` (the stage's action is the script — the
            composed ``command`` would ride the flow-file beside it with no
            defined engine precedence), or when a ``manual: false`` entry
            targets a stage whose working body carries no ``trigger: manual``
            (nothing to cancel).
    """
    steps_by_name = {step.name: step for step in steps}

    for name, stage in effective.items():
        step = steps_by_name.get(name)
        if step is None:
            # A not-found can only be a stage removed at 4skip (4pre already
            # rejected unknown ``workflow.stages`` names before this pass) — a
            # silent, intentional skip. No warning.
            continue
        if stage.agent is not None:
            # An agent instruction composes the body's exec target; a script
            # body's action IS its script — the two are mutually exclusive
            # (see ``_compose_agent_command``).
            _compose_agent_command(step.body, name, stage.agent)
        if stage.prompt is not None:
            step.body["description"] = stage.prompt

        if stage.skills is not None:
            merged = _merge_skills(step.body.get("skills"), stage.skills)
            if merged is not None:
                step.body["skills"] = merged

        # Thread the effective approve directive into the step body under the
        # sentinel key. Writing ``None`` is harmless and keeps the contract
        # simple (the sentinel always reflects the resolved directive). It never
        # reaches the output — read and dropped in ``_canonical_fields``.
        step.body[_APPROVE_SENTINEL] = stage.approve

        # Tri-state manual-launch instruction (4a manual). The rewrite targets
        # this WORKING body copy only — the original parsed body and the
        # ``PipelineDocument`` mirror stay untouched. ``True`` forces the manual
        # state over any authored trigger (idempotent on an already-manual
        # stage); ``False`` cancels a manual state from either body source
        # (pipeline-file OR extend body) or is an error when there is nothing to
        # cancel; ``None`` (no instruction) leaves the authored trigger alone.
        if stage.manual is True:
            step.body["trigger"] = "manual"
        elif stage.manual is False:
            if step.body.get("trigger") == "manual":
                step.body["trigger"] = "on_success"
            else:
                raise StructuralError(f"manual: false on non-manual stage {name}")


def _make_expanded_copy(
    step: PhaseStep | StageStep,
    new_id: str,
    index: int,
    fmt: BodyFormat,
) -> PhaseStep | StageStep:
    """Build one loop-expanded copy of ``step`` carrying the id ``new_id``.

    Args:
        step: The (override-applied) base step being expanded.
        new_id: The id for this copy (``NAME-<index>``).
        index: 1-based position within the expanded group.
        fmt: The body format — selects ``PhaseStep`` vs ``StageStep``.

    Returns:
        A new step instance for the expanded copy (body, assistant
        declarations, and typed gates deep-copied, so copies never alias one
        another or the base step — every copy carries the base stage's
        combined gate list). PHASES copies carry no ``depends_on`` (position
        derives it later); STAGES copies carry the original external
        ``depends_on`` on the first copy and a chain reference to the
        previous copy (``NAME-(index-1)``) on every subsequent copy.

    Raises:
        TypeError: When a STAGES expansion receives a non-``StageStep`` (an
            internal invariant breach, not a recoverable state).
    """
    body = copy.deepcopy(step.body)
    assistants = copy.deepcopy(step.assistants)
    gates = copy.deepcopy(step.gates)

    if fmt is BodyFormat.PHASES:
        return PhaseStep(name=new_id, title=step.title, body=body, assistants=assistants, gates=gates)

    # STAGES: first copy inherits the original external depends_on (rewritten in
    # 5c); later copies chain to the previous copy by id.
    if index == 1:
        # A real guard, not an ``assert``: the type must hold in optimized runs
        # (``python -O``) too — a non-StageStep here is an internal invariant
        # breach, not a recoverable state.
        if not isinstance(step, StageStep):
            raise TypeError(f"expected StageStep in STAGES expansion, got {type(step).__name__}")
        depends_on = copy.deepcopy(step.depends_on)
    else:
        depends_on = [f"{step.name}-{index - 1}"]

    return StageStep(
        name=new_id,
        title=step.title,
        depends_on=depends_on,
        body=body,
        assistants=assistants,
        gates=gates,
    )


def _expand_loops(
    steps: list[PhaseStep | StageStep],
    fmt: BodyFormat,
    effective: dict[str, WorkflowStage],
) -> tuple[list[PhaseStep | StageStep], dict[str, list[str]]]:
    """Expand looped stages into N chained copies, preserving source order.

    Args:
        steps: The override-applied working step sequence.
        fmt: The body format — selects the expanded step type.
        effective: The resolved per-stage override map (from
            ``_effective_overrides``), source of loop counts (an unset
            override means a count of ``1``).

    Returns:
        The new ordered step list and the base-name → produced-ids map. A step
        with a count of ``1`` passes through unchanged and maps to
        ``[base-name]``; a count ``>= 2`` expands into ``NAME-1``..``NAME-N``
        copies (built via ``_make_expanded_copy``) mapping to those ids.
    """
    expanded: list[PhaseStep | StageStep] = []
    expanded_ids: dict[str, list[str]] = {}

    for step in steps:
        loop_count = 1
        eff = effective.get(step.name)

        if eff is not None and eff.loop is not None:
            loop_count = eff.loop
        if loop_count < _LOOP_EXPANSION_THRESHOLD:
            expanded.append(step)
            expanded_ids[step.name] = [step.name]
            continue

        ids = [f"{step.name}-{i}" for i in range(1, loop_count + 1)]

        for index, new_id in enumerate(ids, start=1):
            expanded.append(_make_expanded_copy(step, new_id, index, fmt))

        expanded_ids[step.name] = ids

    return expanded, expanded_ids


def _rewrite_external_depends_on(
    steps: list[StageStep],
    expanded_ids: dict[str, list[str]],
) -> None:
    """Rewrite external depends_on refs to the LAST expanded id (STAGES only).

    Args:
        steps: The loop-expanded STAGES sequence to rewrite in place.
        expanded_ids: The base-name → produced-ids map from ``_expand_loops``;
            a ref to a base with multiple produced ids is replaced with its
            LAST id, every other ref is kept as-is (unmatched refs surface in
            afm as dangling).
    """
    for step in steps:
        if step.depends_on is None:
            continue

        rewritten: list[str] = []

        for ref in step.depends_on:
            produced = expanded_ids.get(ref)

            if produced is not None and len(produced) >= _LOOP_EXPANSION_THRESHOLD:
                rewritten.append(produced[-1])
            else:
                rewritten.append(ref)

        step.depends_on = rewritten


# Extend-step keys carried as a separate field or dropped, never inside the
# verbatim body handed to ``FlowStage.fields``. ``title`` becomes the step's
# display label (falling back to the extend name); ``name`` and ``id`` are
# serializer-reserved identity keys — the id derives from the extend map key and
# the display name from the resolved title. An authored ``name``/``id`` would
# otherwise survive into ``FlowStage.fields`` and clobber the serializer's seeded
# ``name``/``id`` (``_build_stage_repr`` sets them first, then iterates fields),
# silently corrupting the flow-file. Mirrors ``parse_dsl._STAGE_STEP_KEYS`` /
# ``_PHASE_STEP_KEYS`` for original stages.
_EXTEND_STEP_RESERVED_KEYS = frozenset({"title", "name", "id"})


def _extend_step_title_and_body(
    name: str,
    ext: WorkflowExtendStage,
) -> tuple[str, dict[str, Any]]:
    """Return the ``(title, body)`` for one extend-stage step.

    Args:
        name: The extend-stage name (map key in ``workflow.extend``).
        ext: The extend-stage declaration.

    Returns:
        The resolved display title (falling back to the extend-stage name) and
        a deep-copied body without the serializer-reserved identity keys
        ``title``/``name``/``id`` (see ``_EXTEND_STEP_RESERVED_KEYS``) — so
        the embedded step never aliases the workflow's declarative body and
        the serializer's seeded identity stays intact.
    """
    title = ext.body.get("title", name)
    body_for_step = {
        key: copy.deepcopy(value) for key, value in ext.body.items() if key not in _EXTEND_STEP_RESERVED_KEYS
    }
    return title, body_for_step


def _embed_extend_stages_stages(
    steps: list[StageStep],
    workflow: WorkflowDocument,
) -> None:
    """STAGES branch — embed extend-stages by deriving ``depends_on`` from ``after``/``before`` refs.

    Args:
        steps: The working (deep-copied) STAGES step sequence, mutated in place.
        workflow: The declarative workflow instructions (source of extend-entries).
    """
    for name, ext in workflow.extend.items():
        title, body_for_step = _extend_step_title_and_body(name, ext)
        depends_on = list(ext.after) if ext.after is not None else None
        steps.append(
            StageStep(name=name, title=title, depends_on=depends_on, body=body_for_step),
        )

    by_name = {step.name: step for step in steps}

    for name, ext in workflow.extend.items():
        for bname in ext.before or []:
            # 4a0-pre (``_strict_validate_extend_refs``) guarantees every
            # before-ref resolves to a step in ``by_name`` — a missing key here
            # would be an internal invariant breach, not a recoverable state.
            target = by_name[bname]

            if target.depends_on is None:
                target.depends_on = []
            if name not in target.depends_on:
                target.depends_on.append(name)


def _resolve_phases_insert_index(
    name: str,
    after_positions: list[int],
    before_positions: list[int],
    len_steps: int,
) -> tuple[int, bool]:
    """Resolve the PHASES insertion index for one extend-stage.

    Args:
        name: The extend-stage name (used in WARNING messages).
        after_positions: Sorted positions of resolvable ``after``-targets.
        before_positions: Sorted positions of resolvable ``before``-targets.
        len_steps: Current ``len(steps)`` — the append index when nothing
            resolves.

    Returns:
        The insertion index and whether the position is before-anchored.
        ``idx`` sits immediately after the LAST resolvable ``after``-target
        (preferred when both resolve consistently), or immediately before the
        FIRST resolvable ``before``-target, or at ``len_steps`` (append) when
        none resolve; ``before_anchored`` is ``True`` only for a sole
        ``before`` (no ``after``). A WARNING is logged on the inconsistent and
        unresolvable fall-backs.
    """
    after_index = (max(after_positions) + 1) if after_positions else None
    before_index = min(before_positions) if before_positions else None

    if after_index is not None and before_index is not None:
        if after_index > before_index:
            logger.warning(
                "compile_flow: extend after/before inconsistent; using after",
                extra={"extend_stage": name},
            )
        return after_index, False
    if after_index is not None:
        return after_index, False
    if before_index is not None:
        return before_index, True

    logger.warning(
        "compile_flow: extend has no resolvable position; appending at end",
        extra={"extend_stage": name},
    )
    return len_steps, False


def _embed_extend_stages_phases(
    steps: list[PhaseStep],
    workflow: WorkflowDocument,
    known_names: set[str],
) -> None:
    """PHASES branch — embed extend-stages by positional insertion (siblings sharing an anchor stack in authored order).

    Args:
        steps: The working (deep-copied) PHASES step sequence, mutated in place.
        workflow: The declarative workflow instructions (source of extend-entries).
        known_names: Union of original step names and extend-stage names; targets
            outside this set are treated as dangling.
    """
    pending: list[tuple[str, WorkflowExtendStage]] = list(workflow.extend.items())

    while pending:
        placed_names = {step.name for step in steps}
        next_pending: list[tuple[str, WorkflowExtendStage]] = []
        progress = False
        # Two after-anchored stages sharing a target both compute the same
        # ``after_index`` (the target's index never moves, even as siblings
        # insert after it), so the second ``steps.insert(idx, ...)`` would shift
        # the first sibling right and reverse authored order. Offset each
        # after-anchored insertion by how many already landed at that index this
        # iteration so they stack in author order. ``before``-anchored insertions
        # are exempt — their target shifts forward on each insert, advancing the
        # index naturally (see ``test_compile_flow_phases_extend_same_anchor_preserves_author_order``).
        after_inserts_at_index: dict[int, int] = {}

        for name, ext in pending:
            after_targets = ext.after or []
            before_targets = ext.before or []
            # Defer when any target is an extend-stage that is not yet placed.
            if any(t in known_names and t not in placed_names for t in after_targets + before_targets):
                next_pending.append((name, ext))
                continue
            after_positions = [
                i for i, step in enumerate(steps) if step.name in after_targets and step.name in known_names
            ]
            before_positions = [
                i for i, step in enumerate(steps) if step.name in before_targets and step.name in known_names
            ]
            idx, before_anchored = _resolve_phases_insert_index(name, after_positions, before_positions, len(steps))
            if not before_anchored:
                # Offset by prior same-iteration insertions at this computed
                # index (keyed by the pre-offset index) before recording this one.
                offset = after_inserts_at_index.get(idx, 0)
                after_inserts_at_index[idx] = offset + 1
                idx += offset
            title, body_for_step = _extend_step_title_and_body(name, ext)
            steps.insert(idx, PhaseStep(name=name, title=title, body=body_for_step))
            progress = True

        pending = next_pending

        if not progress:
            for name, ext in pending:
                logger.warning(
                    "compile_flow: extend unresolved cycle; appending at end",
                    extra={"extend_stage": name},
                )
                title, body_for_step = _extend_step_title_and_body(name, ext)
                steps.append(PhaseStep(name=name, title=title, body=body_for_step))
            break


def _embed_extend_stages(
    steps: list[PhaseStep | StageStep],
    workflow: WorkflowDocument,
    fmt: BodyFormat,
) -> None:
    """Step 4a0 — embed ``workflow.extend`` stages into the working step sequence.

    Args:
        steps: The working (deep-copied) step sequence, mutated in place. Called
            after the deep-copy in ``_reconstruct_body`` and before the 4a
            override pass — so extend-stages receive overrides, loops, and
            external-ref rewrites too.
        workflow: The declarative workflow instructions (source of extend-entries).
        fmt: The body format — selects the STAGES vs PHASES embedding branch.
    """
    if not workflow.extend:
        return

    known_names = {step.name for step in steps} | set(workflow.extend)

    if fmt is BodyFormat.STAGES:
        _embed_extend_stages_stages(steps, workflow)
    else:
        _embed_extend_stages_phases(steps, workflow, known_names)


def _strict_validate_extend_refs(
    steps: list[PhaseStep | StageStep],
    workflow: WorkflowDocument,
) -> None:
    """Step 4a0-pre — strictly validate every ``workflow.extend.<name>.before/.after`` ref.

    Args:
        steps: The working step sequence BEFORE the 4a0 embed (deep-copied
            ORIGINAL body only); a ref to a stage later removed at 4skip is
            NOT flagged here (it still exists in the original body).
        workflow: The declarative workflow instructions (source of the extend
            names and their ``before``/``after`` refs).

    Raises:
        StructuralError: When a ``workflow.extend.<name>.before`` or ``.after``
            ref names no ORIGINAL step and no extend-stage. Existence only —
            cycles, self-references, and duplicate refs remain afm's
            responsibility.
    """
    valid_names = {step.name for step in steps} | set(workflow.extend)
    for name, ext in workflow.extend.items():
        for ref in ext.before or []:
            if ref not in valid_names:
                raise StructuralError(f"unknown stage name in workflow.extend.{name}.before: {ref}")
        for ref in ext.after or []:
            if ref not in valid_names:
                raise StructuralError(f"unknown stage name in workflow.extend.{name}.after: {ref}")


def _strict_validate_stage_names(
    steps: list[PhaseStep | StageStep],
    workflow: WorkflowDocument,
) -> None:
    """Step 4pre — strictly validate every ``workflow.stages`` name against the body.

    Args:
        steps: The working step sequence after 4a0 (deep-copied ORIGINAL +
            embedded extend-stages); a genuinely-existing stage that is also
            skipped is NOT flagged here (removed later at 4skip).
        workflow: The declarative workflow instructions (source of the
            ``workflow.stages`` names to validate).

    Raises:
        StructuralError: When a ``workflow.stages`` name matches no step name in
            ``steps``.
    """
    valid_names = {step.name for step in steps}
    for name in workflow.stages:
        if name not in valid_names:
            raise StructuralError(f"unknown stage name in workflow.stages: {name}")


def _resolve_skip(
    name: str,
    steps_by_name: dict[str, StageStep],
    skipped_names: set[str],
    _seen: set[str] | None = None,
) -> list[str]:
    """Resolve a skipped stage name to its transitive non-skipped predecessors.

    Args:
        name: The skipped stage name to resolve.
        steps_by_name: Name → step index over the working STAGES sequence
            (includes skipped steps, used as the source of ``depends_on``).
        skipped_names: The set of skipped names to recurse through.
        _seen: The visited set for cycle termination, threaded across the
            recursion. Callers omit it; it defaults to a fresh set on the first
            frame.

    Returns:
        The list of non-skipped predecessors in source order (NOT deduplicated —
        the caller dedups preserving first-occurrence order; a skipped stage
        with no ``depends_on`` or a missing step resolves to ``[]``).
    """
    if _seen is None:
        _seen = set()

    if name in _seen:
        return []
    _seen.add(name)

    step = steps_by_name.get(name)
    if step is None:
        return []

    result: list[str] = []
    for ref in step.depends_on or []:
        if ref in skipped_names:
            result.extend(_resolve_skip(ref, steps_by_name, skipped_names, _seen))
        else:
            result.append(ref)
    return result


def _reconnect_stages_depends_on(
    steps: list[StageStep],
    steps_by_name: dict[str, StageStep],
    skipped_names: set[str],
) -> None:
    """STAGES sub-trace of 4skip — reconnect dependents of skipped stages.

    Args:
        steps: The working STAGES step sequence, mutated in place; a
            fully-collapsed ``depends_on`` is written as an explicit ``[]``.
            Skipped steps are still present here — they are only read (as the
            source of ``depends_on``), never rewritten.
        steps_by_name: Name → step index over ``steps`` (includes skipped steps).
        skipped_names: The set of names to remove and reconnect around.
    """
    for step in steps:
        if step.name in skipped_names or step.depends_on is None:
            continue

        rewritten: list[str] = []
        seen: set[str] = set()
        for ref in step.depends_on:
            resolved = _resolve_skip(ref, steps_by_name, skipped_names) if ref in skipped_names else [ref]
            for resolved_ref in resolved:
                if resolved_ref != step.name and resolved_ref not in seen:
                    seen.add(resolved_ref)
                    rewritten.append(resolved_ref)
        step.depends_on = rewritten


def _remove_skipped_stages(
    steps: list[PhaseStep | StageStep],
    workflow: WorkflowDocument,
    fmt: BodyFormat,
) -> None:
    """Step 4skip — remove skipped stages and transparently reconnect dependents.

    Args:
        steps: The working step sequence after the 4a0 embed and 4pre validation,
            mutated in place. Runs BEFORE the 4a override pass, so skip wins
            over every override; the empty-body case (every stage skipped) is
            the caller's guard.
        workflow: The declarative workflow instructions (source of skip flags).
        fmt: The body format — selects the STAGES reconnect branch vs the PHASES
            positional drop.
    """
    skipped_names = {name for name, stage in workflow.stages.items() if stage.skip}
    if not skipped_names:
        return

    if fmt is BodyFormat.STAGES:
        steps_by_name = {step.name: step for step in steps}
        _reconnect_stages_depends_on(steps, steps_by_name, skipped_names)

    steps[:] = [step for step in steps if step.name not in skipped_names]


def _reconstruct_body(
    fmt: BodyFormat,
    body: PhasesBody | StagesBody,
    workflow: WorkflowDocument,
) -> tuple[
    list[PhaseStep | StageStep],
    dict[str, dict[str, str] | None],
    _MemoryEmission,
    _CollaborationEmission,
    dict[str, WorkflowStage],
    dict[str, list[str]],
]:
    """Apply the workflow reconstruction branch, returning a NEW step sequence.

    Args:
        fmt: The body format — PHASES or STAGES.
        body: The ORIGINAL parsed body (never mutated here — the sequence is
            deep-copied first).
        workflow: The declarative workflow instructions.

    Returns:
        The reconstructed step sequence (PHASES or STAGES steps), the
        final-id → effective-notes map, the ``_MemoryEmission`` (the compiled
        memory block plus the final-id → memory-keys map), the
        ``_CollaborationEmission`` (the compiled collaboration block, the team
        list, and the final-id → attachment-entries map), the resolved
        per-stage override map (from ``_effective_overrides`` — the source of
        each stage's effective workflow gates), and the base-name →
        produced-ids map (from ``_expand_loops``). The five companion values
        travel as separate return values — never threaded into the step
        bodies — and are consumed per step by ``_canonical_fields`` (loop-
        expanded copies resolve through their base name, keeping the keys
        uniform across copies). The gates emission of step 4.11 is NOT part
        of this return — the caller runs it ONCE after the branch (in both
        the workflow and the workflow-less path), so attachment errors of
        4.10 still fire before gates errors of 4.11.

    Raises:
        StructuralError: When a ``workflow.extend.<name>.before/.after`` ref
            matches no step name (4a1), when a ``workflow.stages`` name matches
            no step name (4pre), when every step is skipped (post-4skip
            empty-body guard), or on any check of the step-4.10 two-surface
            assembly (a namespace collision naming both sites, an unresolved
            namespace member, a skip entry targeting no pipeline declaration
            of the stage, an unknown reference, a when-less entry naming no
            pipeline declaration of the stage, a duplicate name in one stage
            list, an attachment on a script or planning-only stage — with
            the attachment's own site prefix).
    """
    steps: list[PhaseStep | StageStep] = [copy.deepcopy(step) for step in body.steps]
    _strict_validate_extend_refs(steps, workflow)
    _embed_extend_stages(steps, workflow, fmt)
    _strict_validate_stage_names(steps, workflow)
    _remove_skipped_stages(steps, workflow, fmt)
    if not steps:
        raise StructuralError("empty body")
    effective = _effective_overrides(workflow)
    _apply_per_stage_overrides(steps, effective)
    expanded, expanded_ids = _expand_loops(steps, fmt, effective)

    if fmt is BodyFormat.STAGES:
        _rewrite_external_depends_on(expanded, expanded_ids)

    return (
        expanded,
        _effective_notes_by_id(effective, expanded_ids),
        _memory_emission(workflow, effective, expanded_ids),
        _collaboration_emission(workflow, effective, expanded, expanded_ids),
        effective,
        expanded_ids,
    )


def compile_flow(  # noqa: PLR0913, PLR0917 — the six public parameters are the step-4.11 contract
    pipeline_path: Path,
    flow_path: Path,
    workflow: WorkflowDocument | None = None,
    root_dir: str | None = None,
    project_name: str | None = None,
    global_agent: str | None = None,
) -> tuple[PipelineDocument, FlowDocument]:
    """Compile a goga DSL pipeline-file into an afm flow-file, write it to ``flow_path``, and return both documents.

    Args:
        pipeline_path: Absolute path to the input goga DSL pipeline-file. The file
            must be readable and contain a ``---`` separator line.
        flow_path: Absolute path to the output afm flow-file. The parent directory
            must already exist; it is not created here.
        workflow: Optional ``WorkflowDocument`` carrying declarative instructions
            for extending the pipeline (top-level prompt, per-stage
            agent/prompt/loop overrides). When ``None`` no workflow is applied;
            otherwise the parsed body is reconstructed on a deep copy before
            the ``FlowStage`` assembly.
        root_dir: Optional top-level afm ``root_dir`` directive emitted after
            ``prompt`` (when present) and before ``name``. When ``None`` the key
            is omitted entirely (back-compat). The caller computes the value
            (typically the in-container project root via ``Path.cwd()``); the
            compiler itself performs no environment-variable reads.
        project_name: Optional project name that prefixes the output
            ``FlowDocument.description`` as ``f"[{project_name}] {header.description}"``
            when not ``None``. The ``PipelineDocument`` mirror keeps the
            unprefixed header description (OUTPUT-only, like ``root_dir``). When
            ``None`` the description is unchanged (back-compat). The caller
            derives the value in-container via ``resolve_project_name``; the
            compiler performs no environment/subprocess reads.
        global_agent: The caller-resolved effective global agent (the
            workflow's global agent when present, otherwise the configured
            pipeline agent), or ``None``. Caller-resolved — the compiler
            performs no configuration reads and does not resolve the tier
            again — and consumed ONLY by the pipeline prompt converter (the
            middle tier of the chain ``effective stage agent →
            ``global_agent`` → ``"claude"``); a workflow AI step keeps its
            explicit-agent requirement and never reads this value. When
            ``None`` a pipeline prompt step with no effective stage agent
            falls to AFM's default ``claude``.

    Returns:
        A ``(PipelineDocument, FlowDocument)`` documents tuple. The
        ``PipelineDocument`` carries the parsed header (with ``header.roles``
        and ``header.repeatable``), format, and the ORIGINAL body (always
        unprefixed, never the reconstructed one); the ``FlowDocument``
        carries the name, the optionally project-name-prefixed description,
        optional top-level prompt, optional top-level ``root_dir``, the
        optional compiled ``repeat`` directive (``None`` when the pipeline is
        not repeatable — the key is omitted entirely; a repeatable pipeline
        ALWAYS compiles one — the authored keys of the workflow's repeat
        block, else the scalar form; emitted between ``description`` and
        ``memory``), the optional compiled
        ``memory`` block (``None`` when memory does not participate; emitted
        between ``repeat`` and the collaboration block), the compiled
        ``collaboration`` block (constructed on EVERY compilation — ``mode:
        assistants`` always, ``max_depth`` from the workflow's delegation
        block), the compiled ``team`` list (the workflow catalog in authored
        order, then one member per attached pipeline declaration in pipeline
        body stage order — loop copies collapse; empty when both sources are
        empty), and
        compiled stages (the input ``roles`` field translated to the output
        ``agents`` field; ``depends_on`` position-derived for PHASES,
        pass-through for STAGES; attachments assembled into the canonical
        ``assistants`` slot after ``memory_use``; the stage's COMBINED check
        list compiled into the ``FlowVerify`` gate and assembled into the
        canonical ``verify`` slot after ``assistants`` — the pipeline stage's
        own typed ``gates`` first in authored order, then the effective
        workflow gates in authored order, concatenated never merged; a stage
        without a gate carries no ``verify`` key, so gate-free pipelines
        compile byte-identically).

    Raises:
        StructuralError: On a structural defect in the DSL (propagated from
            ``parse_dsl``), on an empty body, on a workflow repeat block over
            a non-repeatable pipeline header (the step-4.0 cross-check —
            fired BEFORE every reconstruction error), on a legacy ``agents``
            key in a stage body, on a script directive value
            (``before_script``/``script``/``after_script``) that is neither a
            ``str`` nor a non-empty list of non-empty strings, on an
            authoring ``interactive``/``auto_run``
            key in a stage body (the authoring-side fields are
            ``communication``/``trigger``), on an authoring
            ``reflect``/``memory_use`` key in a stage body (the memory stage
            keys are authored through the workflow memory instructions), on
            a raw ``assistants`` key surviving into a reconstructed body (the
            pipeline-file declarations are extracted at parse time and the
            embedded extend bodies may not author the key), on ``gates``
            in an extend body or the compiled-only ``verify`` key in any
            stage body, on a
            ``trigger`` value outside ``on_success``/``manual``, on any
            attachment check of step 4.10 (a duplicate assistant name in the
            one global namespace — the catalog, the inline declarations, and
            the pipeline declarations; a ``skip`` entry that does not target
            a pipeline-declared assistant of that stage; a workflow
            attachment reference without ``when``; an unknown assistant
            reference; the same assistant name twice in one stage's
            effective attachment map; an attachment on a script or
            planning-only stage — the workflow sites read
            ``workflow.<site>`` and the pipeline declaration sites read
            ``pipeline.<stage>``), or on any gates check of
            step 4.11 (distinct source stages sharing a final id in a flow with gates;
            a gate on a script or planning-only stage — the
            message names the bare stage id; a degenerate programmatic
            pipeline gate step; a workflow gate step carrying both or
            neither of ``script``/``agent``).
        FileNotFoundError: If ``pipeline_path`` does not exist or ``flow_path``'s
            parent is missing (propagated).
        PermissionError: If ``pipeline_path`` is unreadable (propagated).
    """
    logger.info("compile_flow: %s → %s", pipeline_path, flow_path)

    text = pipeline_path.read_text()
    header, fmt, body = parse_dsl(text)

    if len(body.steps) == 0:
        raise StructuralError("empty body")

    # Step 4.0 — the repeat correspondence check. Runs immediately after the
    # empty-body guard and BEFORE the ``workflow is not None`` reconstruction
    # branch, so the cross-check error precedes every reconstruction error
    # (extend refs, stage names, skip guards) when both would fire.
    _check_repeat_correspondence(header, workflow)

    # The step sequence consumed for FlowStage assembly. When a workflow is
    # applied, this is a reconstructed (deep-copied + overridden + expanded)
    # sequence plus the companion maps: the per-final-id effective-notes
    # map (the source of each stage's ``buttons`` field), the memory emission
    # of step 4.9 (the compiled memory block plus the per-final-id memory
    # keys), the collaboration emission of step 4.10 (the compiled
    # collaboration block, the team list, and the per-final-id attachment
    # entries), plus the effective override map and the base-name → produced
    # ids map — the gates emission inputs; the ORIGINAL `body` is preserved
    # for PipelineDocument below. Workflow-less compiles carry an empty notes
    # map, an empty memory emission, an EMPTY effective map, and the identity
    # id map — every step produces exactly itself, so the collaboration
    # assembly walks the original sequence and the stage-body declarations
    # attach without a workflow (SC1). The gates emission of step 4.11 runs
    # ONCE after the branch — in BOTH paths — so a pipeline's own typed
    # ``gates`` compile with or without a workflow (the pipeline checks are
    # the baseline prefix; the effective workflow checks the extension
    # suffix), and attachment errors of 4.10 still fire before gates errors.
    if workflow is not None:
        (
            reconstructed,
            notes_by_id,
            memory_emission,
            collaboration_emission,
            effective,
            expanded_ids,
        ) = _reconstruct_body(fmt, body, workflow)
    else:
        reconstructed, notes_by_id = list(body.steps), {}
        memory_emission = _MemoryEmission(block=None, keys_by_id={})
        effective: dict[str, WorkflowStage] = {}
        expanded_ids = {step.name: [step.name] for step in reconstructed}
        collaboration_emission = _collaboration_emission(None, {}, reconstructed, expanded_ids)

    verify_by_id = _gates_emission(workflow, effective, reconstructed, expanded_ids, global_agent)

    stages: list[FlowStage] = []

    if fmt is BodyFormat.PHASES:
        for i, step in enumerate(reconstructed):
            depends_on = [reconstructed[i - 1].name] if i > 0 else None
            fields = _canonical_fields(
                step.body,
                step.name,
                notes=notes_by_id.get(step.name),
                memory_fields=memory_emission.keys_by_id.get(step.name),
                assistants_fields=collaboration_emission.assistants_by_id.get(step.name),
                verify_fields=verify_by_id.get(step.name),
            )
            stages.append(
                FlowStage(
                    id=step.name,
                    name=step.title,
                    depends_on=depends_on,
                    fields=fields,
                ),
            )
    elif fmt is BodyFormat.STAGES:
        for step in reconstructed:
            fields = _canonical_fields(
                step.body,
                step.name,
                notes=notes_by_id.get(step.name),
                memory_fields=memory_emission.keys_by_id.get(step.name),
                assistants_fields=collaboration_emission.assistants_by_id.get(step.name),
                verify_fields=verify_by_id.get(step.name),
            )
            stages.append(
                FlowStage(
                    id=step.name,
                    name=step.title,
                    depends_on=step.depends_on,
                    fields=fields,
                ),
            )

    flow_prompt = workflow.prompt if workflow is not None else None

    # The project-name prefix is OUTPUT-only: when ``project_name`` is not ``None``,
    # ``FlowDocument.description`` carries ``[{project_name}] {header.description}``
    # while the ``PipelineDocument`` mirror below keeps the unprefixed header
    # description (the same OUTPUT-only posture as ``root_dir``). When
    # ``project_name is None`` the description is unchanged (back-compat). The
    # compiler performs no environment/subprocess reads to derive the name — the
    # caller supplies it.
    description = f"[{project_name}] {header.description}" if project_name is not None else header.description

    doc = FlowDocument(
        prompt=flow_prompt,
        root_dir=root_dir,
        name=header.name,
        description=description,
        repeat=_repeat_emission(header, workflow),
        memory=memory_emission.block,
        collaboration=collaboration_emission.block,
        team=collaboration_emission.team,
        stages=stages,
    )
    pipeline_doc = PipelineDocument(header=header, format=fmt, body=body)
    text_out = serialize_flow(doc)
    flow_path.write_text(text_out)

    return (pipeline_doc, doc)
