"""Contract and logic tests for the twelve compiler-cell dataclass models.

Covers ``PipelineHeader``, ``PipelineAssistant``, ``PipelineGateStep``,
``PhaseStep``, ``StageStep``, ``PhasesBody``, ``StagesBody``,
``FlowStage``, ``FlowDocument``, ``FlowCollaboration``,
``FlowTeamMember`` and ``FlowAssistant`` — every data model that is not
the ``BodyFormat`` enum.
"""

from __future__ import annotations

import dataclasses
import inspect

import pytest
from goga.pipeline.compiler import (
    FlowAssistant,
    FlowCollaboration,
    FlowDocument,
    FlowStage,
    FlowTeamMember,
    PhasesBody,
    PhaseStep,
    PipelineAssistant,
    PipelineGateStep,
    PipelineHeader,
    StagesBody,
    StageStep,
)

from tests.conftest import is_kw_only_dataclass


class TestDataModelsContract:
    """Contract tests — the public API declared by the compiler-cell CODEMANIFEST."""

    def test_all_models_importable_from_facade(self) -> None:
        """Every data model must be importable from the compiler facade."""
        assert PipelineHeader is not None
        assert PipelineAssistant is not None
        assert PhaseStep is not None
        assert StageStep is not None
        assert PhasesBody is not None
        assert StagesBody is not None
        assert FlowStage is not None
        assert FlowDocument is not None
        assert FlowCollaboration is not None
        assert FlowTeamMember is not None
        assert FlowAssistant is not None

    def test_pipeline_header_constructible_kw_only(self) -> None:
        """PipelineHeader accepts its two required keyword-only fields."""
        header = PipelineHeader(name="Goga feature", description="Feature implementation")

        assert header.name == "Goga feature"
        assert header.description == "Feature implementation"

    def test_facade_exports_pipeline_gate_step(self) -> None:
        """PipelineGateStep is importable from the facade, listed in ``__all__`` and the model's own class."""
        import goga.pipeline.compiler as facade
        from goga.pipeline.compiler import pipeline_gate_step

        assert facade.PipelineGateStep is PipelineGateStep
        assert PipelineGateStep is pipeline_gate_step.PipelineGateStep
        assert "PipelineGateStep" in facade.__all__
        assert facade.__all__.index("PipelineGateStep") == facade.__all__.index("PipelineDocument") + 1
        assert facade.__all__.index("PipelineHeader") == facade.__all__.index("PipelineGateStep") + 1

    def test_pipeline_gate_step_module_defines_only_the_model(self) -> None:
        """The defining module keeps every helper private — the class is its only public one."""
        from goga.pipeline.compiler import pipeline_gate_step

        public_classes = [
            name
            for name, value in vars(pipeline_gate_step).items()
            if not name.startswith("_") and inspect.isclass(value)
        ]

        assert public_classes == ["PipelineGateStep"]

    def test_pipeline_gate_step_is_kw_only_dataclass(self) -> None:
        """Every field of PipelineGateStep is keyword-only."""
        assert is_kw_only_dataclass(PipelineGateStep)

    def test_pipeline_gate_step_signature_matches_contract(self) -> None:
        """The signature matches the contract — three fields, ``name`` required, payloads defaulting to ``None``.

        name, script, prompt in the declared order; ``name`` carries no
        default, ``script``/``prompt`` default to ``None`` (absence stays
        distinguishable from every authored value). No delivery fields —
        ``agent``, ``env``, ``timeout`` and ``retry`` are workflow-file
        territory; no command composition or timeout materialization.
        """
        parameters = list(inspect.signature(PipelineGateStep).parameters.values())
        empty = inspect.Parameter.empty

        assert [parameter.name for parameter in parameters] == ["name", "script", "prompt"]
        assert [parameter.default for parameter in parameters] == [empty, None, None]
        assert [parameter.annotation for parameter in parameters] == ["str", "str | None", "str | None"]

    def test_pipeline_assistant_importable_from_facade(self) -> None:
        """PipelineAssistant is importable from the facade and listed in ``__all__``."""
        import goga.pipeline.compiler as facade

        assert facade.PipelineAssistant is PipelineAssistant
        assert "PipelineAssistant" in facade.__all__

    def test_pipeline_assistant_is_kw_only_dataclass(self) -> None:
        """Every field of PipelineAssistant is keyword-only."""
        assert is_kw_only_dataclass(PipelineAssistant)

    def test_pipeline_assistant_signature_matches_contract(self) -> None:
        """The signature matches the contract — five fields, ``when`` required, ``gate`` advisory.

        name, prompt, skills, when, gate in the declared order; ``name`` and
        ``when`` carry no default (no compiler-side engagement default
        exists), ``prompt``/``skills`` default to ``None`` (absence stays
        distinguishable from every authored value), and ``gate`` materializes
        the advisory ``False``. No delivery fields — ``agent``, ``env`` and
        ``delegate`` are workflow-file territory.
        """
        parameters = list(inspect.signature(PipelineAssistant).parameters.values())
        empty = inspect.Parameter.empty

        assert [parameter.name for parameter in parameters] == ["name", "prompt", "skills", "when", "gate"]
        assert [parameter.default for parameter in parameters] == [empty, None, None, empty, False]
        assert [parameter.annotation for parameter in parameters] == [
            "str",
            "str | None",
            "list[str] | None",
            "str",
            "bool",
        ]

    def test_phase_step_signature_matches_contract(self) -> None:
        """PhaseStep carries the trailing ``assistants`` and ``gates`` fields defaulting to ``None``.

        The assistants annotation pins the typed map of pipeline
        declarations; the gates annotation pins the typed list of stage
        completion checks; the verbatim ``body`` excludes both extracted
        keys.
        """
        parameters = list(inspect.signature(PhaseStep).parameters.values())

        assert [parameter.name for parameter in parameters] == ["name", "title", "body", "assistants", "gates"]
        assert parameters[-1].default is None
        assert parameters[-1].annotation == "list[PipelineGateStep] | None"
        assert parameters[-2].default is None
        assert parameters[-2].annotation == "dict[str, PipelineAssistant] | None"

    def test_stage_step_signature_matches_contract(self) -> None:
        """StageStep carries the trailing ``assistants`` and ``gates`` fields defaulting to ``None``.

        The assistants annotation pins the typed map of pipeline
        declarations; the gates annotation pins the typed list of stage
        completion checks; the verbatim ``body`` excludes both extracted
        keys.
        """
        parameters = list(inspect.signature(StageStep).parameters.values())

        assert [parameter.name for parameter in parameters] == [
            "name",
            "title",
            "depends_on",
            "body",
            "assistants",
            "gates",
        ]
        assert parameters[-1].default is None
        assert parameters[-1].annotation == "list[PipelineGateStep] | None"
        assert parameters[-2].default is None
        assert parameters[-2].annotation == "dict[str, PipelineAssistant] | None"

    def test_step_models_field_order_gates_last(self) -> None:
        """dataclasses.fields order ends with gates on both step models."""
        assert [field.name for field in dataclasses.fields(PhaseStep)] == [
            "name",
            "title",
            "body",
            "assistants",
            "gates",
        ]
        assert [field.name for field in dataclasses.fields(StageStep)] == [
            "name",
            "title",
            "depends_on",
            "body",
            "assistants",
            "gates",
        ]

    def test_phase_step_constructible_kw_only(self) -> None:
        """PhaseStep accepts name, title, the verbatim body dict and typed gates."""
        step = PhaseStep(
            name="propose",
            title="Propose a design",
            body={"prompt": "draft"},
            gates=[PipelineGateStep(name="g", script="true")],
        )

        assert step.name == "propose"
        assert step.title == "Propose a design"
        assert step.body == {"prompt": "draft"}
        assert step.gates == [PipelineGateStep(name="g", script="true")]

    def test_stage_step_constructible_kw_only(self) -> None:
        """StageStep accepts name, title, depends_on, the verbatim body dict and typed gates."""
        step = StageStep(
            name="propose",
            title="Propose",
            depends_on=None,
            body={"prompt": "draft"},
            gates=[PipelineGateStep(name="g", script="true")],
        )

        assert step.name == "propose"
        assert step.title == "Propose"
        assert step.depends_on is None
        assert step.body == {"prompt": "draft"}
        assert step.gates == [PipelineGateStep(name="g", script="true")]

    def test_phases_body_constructible_kw_only(self) -> None:
        """PhasesBody wraps the ordered list of PhaseStep items."""
        body = PhasesBody(steps=[])

        assert body.steps == []

    def test_stages_body_constructible_kw_only(self) -> None:
        """StagesBody wraps the ordered list of StageStep items."""
        body = StagesBody(steps=[])

        assert body.steps == []

    def test_flow_stage_constructible_kw_only(self) -> None:
        """FlowStage accepts id, name, depends_on and the canonical-order fields dict."""
        stage = FlowStage(id="propose", name="Propose", depends_on=None, fields={"interactive": True})

        assert stage.id == "propose"
        assert stage.name == "Propose"
        assert stage.depends_on is None
        assert stage.fields == {"interactive": True}

    def test_flow_document_constructible_kw_only(self) -> None:
        """FlowDocument accepts the carried name, description and the stages list."""
        doc = FlowDocument(name="Goga feature", description="Feature implementation", stages=[])

        assert doc.name == "Goga feature"
        assert doc.description == "Feature implementation"
        assert doc.stages == []

    def test_flow_collaboration_constructible_kw_only(self) -> None:
        """FlowCollaboration accepts the emission mode and the delegation depth."""
        block = FlowCollaboration(mode="assistants", max_depth=2)

        assert block.mode == "assistants"
        assert block.max_depth == 2

    def test_flow_team_member_constructible_kw_only(self) -> None:
        """FlowTeamMember accepts the five materialized member fields."""
        member = FlowTeamMember(
            id="reviewer",
            title="reviewer",
            profile="goga-reviewer",
            instruction="Review.",
            skills=["code-audit"],
        )

        assert member.id == "reviewer"
        assert member.title == "reviewer"
        assert member.profile == "goga-reviewer"
        assert member.instruction == "Review."
        assert member.skills == ["code-audit"]

    def test_flow_assistant_constructible_kw_only(self) -> None:
        """FlowAssistant accepts the five materialized attachment fields."""
        entry = FlowAssistant(
            profile="goga-reviewer",
            title="reviewer",
            instruction="Review.",
            mode="required",
            trigger="pre_completion",
        )

        assert entry.profile == "goga-reviewer"
        assert entry.title == "reviewer"
        assert entry.instruction == "Review."
        assert entry.mode == "required"
        assert entry.trigger == "pre_completion"
        assert not hasattr(entry, "skills")

    @pytest.mark.parametrize(
        "model",
        [
            PipelineHeader,
            PipelineAssistant,
            PipelineGateStep,
            PhaseStep,
            StageStep,
            PhasesBody,
            StagesBody,
            FlowStage,
            FlowDocument,
            FlowCollaboration,
            FlowTeamMember,
            FlowAssistant,
        ],
    )
    def test_keyword_only_enforcement(self, model: type) -> None:
        """Every dataclass field is keyword-only — positional args are rejected."""
        with pytest.raises(TypeError):
            model("x", "y")

    def test_field_types_are_correct(self) -> None:
        """Construct each model and confirm field attribute types."""
        header = PipelineHeader(name="x", description="y")
        assert isinstance(header.name, str)
        assert isinstance(header.description, str)

        phase = PhaseStep(name="a", title="b", body={})
        assert isinstance(phase.name, str)
        assert isinstance(phase.title, str)
        assert isinstance(phase.body, dict)

        stage_step = StageStep(name="a", title="b", depends_on=[], body={})
        assert isinstance(stage_step.depends_on, list)

        phases_body = PhasesBody(steps=[phase])
        assert isinstance(phases_body.steps, list)

        flow_stage = FlowStage(id="a", name="b", depends_on=None, fields={})
        assert isinstance(flow_stage.id, str)
        assert isinstance(flow_stage.name, str)
        assert isinstance(flow_stage.fields, dict)

        doc = FlowDocument(name="a", description="b", stages=[flow_stage])
        assert isinstance(doc.stages, list)

        block = FlowCollaboration(mode="assistants", max_depth=None)
        assert isinstance(block.mode, str)
        assert block.max_depth is None

        member = FlowTeamMember(id="r", title="r", profile="goga-r", instruction="", skills=[])
        assert isinstance(member.id, str)
        assert isinstance(member.instruction, str)
        assert isinstance(member.skills, list)

        entry = FlowAssistant(profile="goga-r", title="r", instruction="", mode="advisory", trigger="checkpoints")
        assert isinstance(entry.mode, str)
        assert isinstance(entry.trigger, str)


class TestDataModelsLogic:
    """Edge-case / behavior tests."""

    def test_pipeline_assistant_defaults_materialize_advisory_gate(self) -> None:
        """Constructing with name and when yields None prompt/skills and gate False."""
        helper = PipelineAssistant(name="x", when="start")

        assert helper.prompt is None
        assert helper.skills is None
        assert helper.gate is False

    def test_pipeline_assistant_empty_skills_round_trips_as_value(self) -> None:
        """An authored empty skills list stays a value — a declaration resolving content."""
        helper = PipelineAssistant(name="x", when="finish", skills=[])

        assert helper.skills == []

    def test_pipeline_assistant_when_is_required(self) -> None:
        """Constructing without when raises TypeError — no engagement default exists."""
        with pytest.raises(TypeError):
            PipelineAssistant(name="x")  # type: ignore[call-arg]

    def test_pipeline_assistant_positional_construction_rejected(self) -> None:
        """PipelineAssistant is keyword-only — positional construction raises TypeError."""
        with pytest.raises(TypeError):
            PipelineAssistant("x", None, None, "start")  # type: ignore[misc]

    def test_pipeline_gate_step_defaults_materialize_absence(self) -> None:
        """Constructing with name only yields None for both payload fields."""
        gate = PipelineGateStep(name="checks")

        assert gate.name == "checks"
        assert gate.script is None
        assert gate.prompt is None

    def test_pipeline_gate_step_name_is_required(self) -> None:
        """Constructing without name raises TypeError — no default label exists."""
        with pytest.raises(TypeError):
            PipelineGateStep()  # type: ignore[call-arg]

    def test_pipeline_gate_step_positional_construction_rejected(self) -> None:
        """PipelineGateStep is keyword-only — positional construction raises TypeError."""
        with pytest.raises(TypeError):
            PipelineGateStep("checks", "make check")  # type: ignore[misc]

    def test_pipeline_gate_step_carries_both_payload_forms(self) -> None:
        """Script and prompt instances carry their payloads verbatim."""
        shell = PipelineGateStep(name="checks", script="pytest -q")
        review = PipelineGateStep(name="review", prompt="Review the change.")

        assert shell == PipelineGateStep(name="checks", script="pytest -q")
        assert shell.prompt is None
        assert review == PipelineGateStep(name="review", prompt="Review the change.")
        assert review.script is None

    def test_pipeline_gate_step_performs_no_exclusivity_check(self) -> None:
        """The model accepts degenerate programmatic instances — compile_flow rejects them defensively."""
        neither = PipelineGateStep(name="g")
        both = PipelineGateStep(name="g", script="make check", prompt="Review the change.")

        assert neither.script is None
        assert neither.prompt is None
        assert both.script == "make check"
        assert both.prompt == "Review the change."

    def test_step_assistants_field_defaults_none_and_carries_authored_map(self) -> None:
        """The typed assistants field defaults to None and carries an authored map."""
        declaration = PipelineAssistant(name="watcher", prompt="Watch.", when="checkpoints")
        phase = PhaseStep(name="a", title="b", body={})
        stage = StageStep(name="a", title="b", depends_on=None, body={})

        assert phase.assistants is None
        assert stage.assistants is None

        carrying = StageStep(name="a", title="b", depends_on=None, body={}, assistants={"watcher": declaration})

        assert carrying.assistants == {"watcher": declaration}

    def test_step_gates_field_defaults_none_and_carries_authored_list(self) -> None:
        """The typed gates field defaults to None and carries an authored list in authored order.

        Default construction leaves ``gates is None`` on both models — every
        existing construction site (including the compiler's extend-step
        constructors and loop copies) stays valid without edits (additive
        law). An authored empty list is a value, distinct from absence.
        """
        gate = PipelineGateStep(name="g", script="true")
        phase = PhaseStep(name="a", title="b", body={})
        stage = StageStep(name="a", title="b", depends_on=None, body={})

        assert phase.gates is None
        assert stage.gates is None

        authored = [
            PipelineGateStep(name="first", script="make check"),
            PipelineGateStep(name="second", prompt="Review."),
        ]
        carrying_phase = PhaseStep(name="a", title="b", body={}, gates=authored)
        carrying_stage = StageStep(name="a", title="b", depends_on=None, body={}, gates=[gate])

        assert carrying_phase.gates == authored
        assert carrying_phase.gates is not None
        assert [g.name for g in carrying_phase.gates] == ["first", "second"]
        assert carrying_stage.gates == [gate]

        empty = PhaseStep(name="a", title="b", body={}, gates=[])

        assert empty.gates == []

    def test_stage_step_tristate_none_vs_empty_distinct(self) -> None:
        """depends_on None and [] are distinct explicit values, preserved on construction."""
        none_step = StageStep(name="a", title="b", depends_on=None, body={})
        empty_step = StageStep(name="a", title="b", depends_on=[], body={})

        assert none_step.depends_on is None
        assert empty_step.depends_on == []
        assert none_step != empty_step

    def test_flow_stage_tristate_none_vs_empty_distinct(self) -> None:
        """depends_on None and [] are distinct explicit values on FlowStage too."""
        none_stage = FlowStage(id="a", name="b", depends_on=None, fields={})
        empty_stage = FlowStage(id="a", name="b", depends_on=[], fields={})

        assert none_stage.depends_on is None
        assert empty_stage.depends_on == []
        assert none_stage != empty_stage

    def test_phase_step_body_retains_arbitrary_keys(self) -> None:
        """The body dict carries verbatim content with no normalization."""
        payload = {"foo": [1, 2, 3], "nested": {"k": "v"}, "roles": ["planner"]}
        step = PhaseStep(name="a", title="b", body=payload)

        assert step.body == payload
        assert step.body["foo"] == [1, 2, 3]

    def test_phases_body_preserves_insertion_order(self) -> None:
        """PhasesBody.steps keeps the order of the source list (3 elements)."""
        steps = [
            PhaseStep(name="a", title="A", body={}),
            PhaseStep(name="b", title="B", body={}),
            PhaseStep(name="c", title="C", body={}),
        ]
        body = PhasesBody(steps=steps)

        assert [s.name for s in body.steps] == ["a", "b", "c"]

    def test_stages_body_preserves_insertion_order(self) -> None:
        """StagesBody.steps keeps the order of the source list too."""
        steps = [
            StageStep(name="a", title="A", depends_on=None, body={}),
            StageStep(name="b", title="B", depends_on=["a"], body={}),
            StageStep(name="c", title="C", depends_on=["b"], body={}),
        ]
        body = StagesBody(steps=steps)

        assert [s.name for s in body.steps] == ["a", "b", "c"]

    def test_flow_stage_fields_retains_insertion_order(self) -> None:
        """FlowStage.fields keeps insertion order — the serializer iterates it as-is."""
        fields = {"interactive": True, "prompt": "x", "agents": ["a"]}
        stage = FlowStage(id="a", name="b", depends_on=None, fields=fields)

        assert list(stage.fields.keys()) == ["interactive", "prompt", "agents"]

    def test_dataclass_equality(self) -> None:
        """Two instances built with equal fields compare equal."""
        left = FlowStage(id="a", name="b", depends_on=None, fields={"x": 1})
        right = FlowStage(id="a", name="b", depends_on=None, fields={"x": 1})

        assert left == right

    def test_flow_collaboration_equality_and_default(self) -> None:
        """Identical FlowCollaboration constructions compare equal; the default block materializes."""
        assert FlowCollaboration(mode="assistants", max_depth=2) == FlowCollaboration(mode="assistants", max_depth=2)
        assert FlowCollaboration(max_depth=0) == FlowCollaboration(mode="assistants", max_depth=0)

        default = FlowCollaboration()

        assert default.mode == "assistants"
        assert default.max_depth is None

    def test_flow_team_member_equality(self) -> None:
        """Identical FlowTeamMember constructions compare equal."""
        left = FlowTeamMember(id="r", title="r", profile="goga-r", instruction="Review.\n", skills=["code-audit"])
        right = FlowTeamMember(id="r", title="r", profile="goga-r", instruction="Review.\n", skills=["code-audit"])

        assert left == right

    def test_flow_assistant_equality(self) -> None:
        """Identical FlowAssistant constructions compare equal."""
        left = FlowAssistant(
            profile="goga-r",
            title="r",
            instruction="",
            mode="advisory",
            trigger="checkpoints",
        )
        right = FlowAssistant(
            profile="goga-r",
            title="r",
            instruction="",
            mode="advisory",
            trigger="checkpoints",
        )

        assert left == right

    def test_flow_document_collaboration_slot_omission_semantics(self) -> None:
        """The collaboration/team defaults are None — the serializer omission keys on them."""
        doc = FlowDocument(name="N", description="D", stages=[])

        assert doc.collaboration is None
        assert doc.team is None

        carrying = FlowDocument(name="N", description="D", collaboration=FlowCollaboration(), stages=[])

        assert carrying.collaboration is not None
