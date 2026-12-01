"""The ``serialize_flow`` pure serializer — ``FlowDocument`` to canonical afm YAML."""

from __future__ import annotations

import logging

import yaml

from .flow_assistant import FlowAssistant
from .flow_document import FlowDocument
from .flow_pre_completion import FlowPreCompletion
from .flow_repeat import FlowRepeat
from .flow_stage import FlowStage
from .flow_team_member import FlowTeamMember
from .flow_verify import FlowVerify
from .flow_verify_step import FlowVerifyStep

logger = logging.getLogger(__name__)


class _FlowAgents(list):
    """Marker class — list that must serialize in flow-style."""

    pass


def _represent_flow_agents(dumper: yaml.Dumper, data: _FlowAgents) -> yaml.Node:
    """Force flow-style sequence output for an ``agents`` value.

    Args:
        dumper: The YAML dumper requesting the representation.
        data: The ``_FlowAgents`` list being represented.

    Returns:
        The sequence node rendered in flow-style.
    """
    return dumper.represent_sequence("tag:yaml.org,2002:seq", data, flow_style=True)


class _BlockLiteralPrompt(str):
    """Marker class — string that must serialize in block-literal scalar style."""

    pass


def _represent_block_literal_prompt(dumper: yaml.Dumper, data: _BlockLiteralPrompt) -> yaml.Node:
    """Force block-literal scalar output for the top-level ``prompt`` value.

    Args:
        dumper: The YAML dumper requesting the representation.
        data: The ``_BlockLiteralPrompt`` string being represented.

    Returns:
        The scalar node rendered in block-literal style.
    """
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style="|")


class _BlockLiteralScript(str):
    """Marker class — string that must serialize in block-literal scalar style."""

    pass


def _represent_block_literal_script(dumper: yaml.Dumper, data: _BlockLiteralScript) -> yaml.Node:
    """Force block-literal scalar output for a multi-line ``script_*`` value.

    Args:
        dumper: The YAML dumper requesting the representation.
        data: The ``_BlockLiteralScript`` string being represented.

    Returns:
        The scalar node rendered in block-literal style.
    """
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style="|")


class _CanonicalDumper(yaml.SafeDumper):
    """``SafeDumper`` subclass carrying the marker-class representers."""

    pass


_CanonicalDumper.add_representer(_FlowAgents, _represent_flow_agents)
_CanonicalDumper.add_representer(_BlockLiteralPrompt, _represent_block_literal_prompt)
_CanonicalDumper.add_representer(_BlockLiteralScript, _represent_block_literal_script)


def _member_repr(member: FlowTeamMember) -> dict[str, object]:
    """Build one team-member mapping in fixed key order (id, title, profile, instruction, skills).

    Args:
        member: One ``FlowTeamMember`` of the document's team list.

    Returns:
        The ordered mapping to feed to ``yaml.dump``: ``id``, ``title``,
        ``profile``, ``instruction`` (wrapped in ``_BlockLiteralScript`` iff
        it contains a newline), ``skills`` verbatim.
    """
    return {
        "id": member.id,
        "title": member.title,
        "profile": member.profile,
        "instruction": (_BlockLiteralScript(member.instruction) if "\n" in member.instruction else member.instruction),
        "skills": member.skills,
    }


def _assistant_repr(entry: FlowAssistant) -> dict[str, object]:
    """Build one stage-attachment mapping in fixed key order (profile, title, instruction, mode, trigger).

    Args:
        entry: One ``FlowAssistant`` of a stage's ``assistants`` list.

    Returns:
        The ordered mapping to feed to ``yaml.dump``: ``profile``, ``title``,
        ``instruction`` (wrapped in ``_BlockLiteralScript`` iff it contains a
        newline), ``mode``, ``trigger``. No ``skills`` key — the engine
        strict-parses stage entries and rejects unknown fields; an
        assistant's skills travel on its ``team`` member entry.
    """
    return {
        "profile": entry.profile,
        "title": entry.title,
        "instruction": (_BlockLiteralScript(entry.instruction) if "\n" in entry.instruction else entry.instruction),
        "mode": entry.mode,
        "trigger": entry.trigger,
    }


def _repeat_repr(directive: FlowRepeat) -> bool | dict[str, int]:
    """Build the top-level repeat value — the scalar ``True`` or the ordered block map.

    Args:
        directive: The compiled repeat directive (an instance carrying no
            authored key IS the scalar form).

    Returns:
        ``True`` when the directive carries no authored key (serialized as
        the plain scalar ``repeat: true``); otherwise an insertion-ordered
        dict of the present keys in the fixed order ``max_cycles``,
        ``keep_runs`` (plain int scalars — no representer needed, the dict
        rides the SafeDumper defaults exactly as the memory block does).
    """
    if directive.max_cycles is None and directive.keep_runs is None:
        return True

    block: dict[str, int] = {}

    if directive.max_cycles is not None:
        block["max_cycles"] = directive.max_cycles
    if directive.keep_runs is not None:
        block["keep_runs"] = directive.keep_runs

    return block


def _verify_step_repr(step: FlowVerifyStep) -> dict[str, object]:
    """Build one verify-step mapping in fixed key order (name, run/command, timeout, prompt).

    Args:
        step: One ``FlowVerifyStep`` of a stage's ``verify`` gate.

    Returns:
        The ordered mapping to feed to ``yaml.dump``: ``name``, then
        ``run`` or ``command`` — whichever is not ``None``; the step form
        mirrors the authored exclusivity, exactly one is present — then
        ``timeout`` and ``prompt`` when not ``None``. Each of
        ``run``/``command``/``timeout``/``prompt`` wraps in
        ``_BlockLiteralScript`` iff it is a string containing a newline.
    """
    step_repr: dict[str, object] = {"name": step.name}

    for key, value in (
        ("run", step.run),
        ("command", step.command),
        ("timeout", step.timeout),
        ("prompt", step.prompt),
    ):
        if value is not None:
            step_repr[key] = _BlockLiteralScript(value) if "\n" in value else value

    return step_repr


def _pre_completion_repr(budget: FlowPreCompletion) -> dict[str, object]:
    """Build a stage's ``pre_completion`` value — the ordered budget map.

    Args:
        budget: The compiled pre-completion correction budget of the stage.

    Returns:
        The ordered mapping to feed to ``yaml.dump``: ``max_failures`` as a
        plain int scalar (no representer needed — the block rides the
        SafeDumper defaults exactly as the memory block does).
    """
    return {"max_failures": budget.max_failures}


def _verify_repr(gate: FlowVerify) -> list[dict[str, object]] | dict[str, object]:
    """Build a stage's ``verify`` value — the steps list or the ordered container map.

    Args:
        gate: The compiled stage gate (an instance carrying no authored
            setting IS the list emission form).

    Returns:
        The list of per-step mappings when no setting is authored (the
        engine list form, written directly under ``verify:``); otherwise an
        insertion-ordered dict — ``steps`` first, then the present settings
        in the fixed order ``max_failures``, ``review_patience``,
        ``fresh_correction`` (plain scalars — no representer needed, the
        container rides the SafeDumper defaults exactly as the memory block
        does; step fields never appear at the container top level).
    """
    steps = [_verify_step_repr(step) for step in gate.steps]

    if gate.max_failures is None and gate.review_patience is None and gate.fresh_correction is None:
        return steps

    container: dict[str, object] = {"steps": steps}

    if gate.max_failures is not None:
        container["max_failures"] = gate.max_failures
    if gate.review_patience is not None:
        container["review_patience"] = gate.review_patience
    if gate.fresh_correction is not None:
        container["fresh_correction"] = gate.fresh_correction

    return container


def _build_stage_repr(stage: FlowStage) -> dict[str, object]:
    """Build the per-stage dict in fixed order (id, name, canonical fields, depends_on).

    Args:
        stage: One ``FlowStage`` of the document.

    Returns:
        The ordered mapping to feed to ``yaml.dump``: ``id``, ``name``,
        ``fields`` verbatim (``agents`` wrapped in ``_FlowAgents``; multi-line
        ``script_*`` strings and multi-line ``buttons`` values wrapped in
        ``_BlockLiteralScript``; the ``buttons`` map rebuilt preserving its
        insertion order; the ``pre_completion`` budget rebuilt as the ordered
        ``max_failures`` map; the ``assistants`` list rebuilt as ordered
        per-entry mappings; the ``verify`` gate rebuilt as the steps list
        or the ordered ``steps`` + settings container), then ``depends_on``
        only when not ``None``.
    """
    stage_repr: dict[str, object] = {"id": stage.id, "name": stage.name}

    for key, value in stage.fields.items():
        if key == "agents" and isinstance(value, list):
            stage_repr[key] = _FlowAgents(value)
        elif (
            key in ("script_before", "script", "script_after", "script_timeout")
            and isinstance(value, str)
            and "\n" in value
        ):
            stage_repr[key] = _BlockLiteralScript(value)
        elif key == "buttons" and isinstance(value, dict):
            stage_repr[key] = {
                note: (_BlockLiteralScript(text) if isinstance(text, str) and "\n" in text else text)
                for note, text in value.items()
            }
        elif key == "pre_completion" and isinstance(value, FlowPreCompletion):
            stage_repr[key] = _pre_completion_repr(value)
        elif key == "assistants" and isinstance(value, list):
            stage_repr[key] = [_assistant_repr(entry) for entry in value]
        elif key == "verify" and isinstance(value, FlowVerify):
            stage_repr[key] = _verify_repr(value)
        else:
            stage_repr[key] = value

    if stage.depends_on is not None:
        stage_repr["depends_on"] = stage.depends_on

    return stage_repr


def serialize_flow(doc: FlowDocument) -> str:
    """Serialize a ``FlowDocument`` into canonical afm flow-file YAML.

    Args:
        doc: The document to serialize. Each ``FlowStage.fields`` must already be
            in canonical key order and ``depends_on`` must be ``None`` or a list
            of strings. ``prompt`` and ``root_dir`` must be ``None`` or a ``str``.
            Nothing is reordered or validated — out-of-order fields yield
            out-of-order output.

    Returns:
        The canonical afm flow-file content as a string ending with exactly
        one trailing newline. Top-level keys in fixed order: ``prompt``
        (block-literal; omitted when ``None``), ``root_dir`` (omitted when
        ``None``), ``name``, ``description``, ``repeat`` (omitted when
        ``None`` — byte-identical for non-repeatable pipelines; an instance
        carrying no authored key writes the scalar ``repeat: true``, otherwise
        a block-style mapping of the authored keys in the fixed order
        ``max_cycles, keep_runs`` with absent keys dropped), ``memory``
        (omitted when ``None``;
        fixed key order with ``None`` fields dropped), ``collaboration``
        (omitted when ``None``; fixed key order ``mode, max_depth`` with
        ``max_depth`` omitted when ``None`` — the omission rule is ``is None``,
        never truthiness), ``team`` (omitted when ``None`` or empty; each
        member ``id, title, profile, instruction, skills`` with a multi-line
        ``instruction`` block-literal), ``stages`` — each stage ``id``,
        ``name``, ``fields`` verbatim (the ``assistants`` list rebuilt as
        ordered per-entry mappings ``profile, title, instruction, mode,
        trigger`` — no ``skills`` key; the engine strict-parses stage entries
        and the skills travel on the ``team`` member; the ``pre_completion``
        budget rebuilt as the ordered ``max_failures`` map; the ``verify`` gate
        rebuilt as the steps list — an instance carrying no authored setting
        IS the list form — or as the ordered container ``steps`` plus the
        present settings in the fixed order ``max_failures, review_patience,
        fresh_correction``, step fields never at the container top level),
        then ``depends_on`` only when not ``None``.
        ``agents`` serializes flow-style; multi-line ``script_*`` and
        ``buttons`` values serialize block-literal.
    """
    top: dict[str, object] = {}

    if doc.prompt is not None:
        top["prompt"] = _BlockLiteralPrompt(doc.prompt)
    if doc.root_dir is not None:
        top["root_dir"] = doc.root_dir

    top["name"] = doc.name
    top["description"] = doc.description

    # The repeat directive — between ``description`` and the memory block.
    # ``None`` omits the key entirely (byte-identical output for
    # non-repeatable pipelines); see ``_repeat_repr`` for the scalar and
    # block forms.
    if doc.repeat is not None:
        top["repeat"] = _repeat_repr(doc.repeat)

    if doc.memory is not None:
        top["memory"] = {
            key: value
            for key, value in (
                ("path", doc.memory.path),
                ("mode", doc.memory.mode),
                ("memory_use", doc.memory.memory_use),
                ("max_rules", doc.memory.max_rules),
                ("commit", doc.memory.commit),
            )
            if value is not None
        }

    if doc.collaboration is not None:
        collaboration: dict[str, object] = {"mode": doc.collaboration.mode}
        if doc.collaboration.max_depth is not None:
            collaboration["max_depth"] = doc.collaboration.max_depth
        top["collaboration"] = collaboration

    if doc.team:
        top["team"] = [_member_repr(member) for member in doc.team]

    top["stages"] = [_build_stage_repr(stage) for stage in doc.stages]

    text = yaml.dump(
        top,
        Dumper=_CanonicalDumper,
        sort_keys=False,
        default_flow_style=False,
        allow_unicode=True,
        indent=2,
    )

    # Normalize to exactly one trailing newline.
    if not text.endswith("\n"):
        text += "\n"
    elif text.endswith("\n\n"):
        text = text.rstrip("\n") + "\n"

    return text
