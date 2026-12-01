"""The ``FlowPreCompletion`` dataclass — the emitted pre-completion correction budget of a stage."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(kw_only=True)
class FlowPreCompletion:
    """The emitted pre-completion correction budget — a stage's ``pre_completion`` block.

    Built by :func:`compile_flow` from the stage's gate assistants (the
    gated ``finish`` attachments, compiled to ``trigger: pre_completion``);
    carried in the stage fields; consumed by :func:`serialize_flow`. The
    value is always computed — the gate-assistant count times the fixed
    per-assistant limit — never authored: without the block the engine
    allows one correction round per attempt, so the gate assistants could
    process only one round's worth of findings. The engine owns every
    round semantic.

    Args:
        max_failures: The correction budget — the maximum number of failed
            correction attempts the engine allows before the stage fails.
            Always the stage's gate-assistant count multiplied by the fixed
            limit; a strictly positive int.
    """

    max_failures: int
