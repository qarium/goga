"""The ``FlowVerify`` dataclass — the emitted stage completion gate of a flow-file."""

from __future__ import annotations

from dataclasses import dataclass

from .flow_verify_step import FlowVerifyStep


@dataclass(kw_only=True)
class FlowVerify:
    """The emitted stage completion gate — a stage's compiled check steps plus retry settings.

    Built by :func:`compile_flow` from a stage's authored check steps and,
    when the workflow-level settings block authored any key, the authored
    retry settings under the engine vocabulary; carried in the stage fields;
    consumed by :func:`serialize_flow`. An instance carrying no authored
    setting IS the list emission form — the serialization writes the steps
    alone; any authored setting switches to the container form. This cell
    materializes no settings defaults.

    The two trailing fields are the in-memory source boundary — where the
    check steps came from. They are NEVER serialized
    (:func:`serialize_flow` picks the engine fields explicitly). A
    pipeline-only gate records ``pipeline_step_count == len(steps)`` and
    ``workflow_stage_name is None``; a workflow-only gate records
    ``pipeline_step_count == 0`` and the base stage id as
    ``workflow_stage_name``. The mixed-suffix law: the workflow check at
    authored index ``i`` occupies compiled index
    ``pipeline_step_count + i``. Direct construction without the metadata
    (the ``0``/``None`` defaults) retains the legacy delivery lookup path;
    the boundary is preserved on the rebuild after env delivery.

    Args:
        steps: The compiled check steps in authored order.
        max_failures: The authored iteration bound (from
            ``max_iterations``), or ``None`` when not authored. An authored
            ``0`` is a VALUE, never an omission.
        review_patience: The authored stalemate tolerance (from
            ``patience``), or ``None`` when not authored. An authored ``0``
            is a VALUE, never an omission.
        fresh_correction: The authored correction-session mode, or ``None``
            when not authored. An authored ``False`` is a VALUE, never an
            omission.
        pipeline_step_count: The number of leading steps compiled from the
            pipeline stage's own ``gates`` — ``0`` on direct construction
            and on workflow-only gates.
        workflow_stage_name: The base stage id whose effective workflow
            gates contribute the trailing steps, or ``None`` when no
            workflow stage contributes (pipeline-only gates and direct
            construction).
    """

    steps: list[FlowVerifyStep]
    max_failures: int | None = None
    review_patience: int | None = None
    fresh_correction: bool | None = None
    pipeline_step_count: int = 0
    workflow_stage_name: str | None = None
