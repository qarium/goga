"""The ``PipelineGateStep`` dataclass — one pipeline-file stage completion check."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(kw_only=True)
class PipelineGateStep:
    """One pipeline-file stage completion check — the restricted authored-gate vocabulary.

    Declared inside the stage body's ``gates`` list (both body formats);
    constructed by :func:`parse_dsl` (pass 4b); carried in the ``gates``
    field of :class:`PhaseStep` and :class:`StageStep`. Separate from
    :class:`~goga.pipeline.compiler.WorkflowGateStep` — no shared base, no
    workflow-file delivery vocabulary: no ``agent``, ``env``, ``timeout``,
    ``retry`` fields, and no command composition or timeout materialization
    (the parser owns the grammar; :func:`compile_flow` composes the engine
    step). A list-form ``script`` payload arrives already joined with
    newlines into one multi-line string.

    Exactly one of ``script``/``prompt`` is not ``None`` on every parsed
    instance — a parse-time guarantee enforced by :func:`parse_dsl` before
    construction, NOT by this model: the model is pure data with no
    validation, so a degenerate programmatic instance (both payloads, or
    neither) constructs fine and is rejected defensively by
    :func:`compile_flow`'s pipeline-step conversion.

    Args:
        name: The check's label — required, no default; :func:`parse_dsl`
            owns the vocabulary checks (non-empty, non-whitespace).
        script: The shell command of a shell check step, or ``None`` when
            not authored — carried verbatim.
        prompt: The review instruction of an AI-review check step, or
            ``None`` when not authored — carried verbatim.
    """

    name: str
    script: str | None = None
    prompt: str | None = None
