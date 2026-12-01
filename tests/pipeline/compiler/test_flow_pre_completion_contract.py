"""Contract tests for the ``FlowPreCompletion`` dataclass.

Verifies the public API declared by the compiler-cell CODEMANIFEST:
importability from the facade (including the ``__all__`` obligation), the
single declared property (``max_failures`` — required, never defaulted: the
budget is always computed, never authored), and kw_only construction. These
tests pin the contract surface — behavior lives in the compile/serialize
test modules.
"""

from __future__ import annotations

import inspect
from dataclasses import fields

import pytest
from goga.pipeline.compiler import FlowPreCompletion

from tests.conftest import is_kw_only_dataclass


class TestFlowPreCompletionContract:
    """Contract tests — the public API declared by the compiler-cell CODEMANIFEST."""

    def test_flow_pre_completion_importable_from_facade(self) -> None:
        """FlowPreCompletion is importable from the facade and listed in ``__all__``."""
        import goga.pipeline.compiler as facade

        assert facade.FlowPreCompletion is FlowPreCompletion
        assert "FlowPreCompletion" in facade.__all__

    def test_flow_pre_completion_is_kw_only_dataclass(self) -> None:
        """Every field of FlowPreCompletion is keyword-only."""
        assert is_kw_only_dataclass(FlowPreCompletion)

    def test_flow_pre_completion_signature_matches_contract(self) -> None:
        """The signature matches the contract exactly — one required ``max_failures: int``.

        No default exists: the block is emitted only when a stage carries
        gate assistants, and the value is always computed (the gate-assistant
        count times the fixed per-assistant limit), never authored.
        """
        parameters = list(inspect.signature(FlowPreCompletion).parameters.values())

        assert [parameter.name for parameter in parameters] == ["max_failures"]
        assert [parameter.default for parameter in parameters] == [inspect.Parameter.empty]
        assert [parameter.annotation for parameter in parameters] == ["int"]

    def test_flow_pre_completion_field_order_fixed(self) -> None:
        """Field order is fixed: max_failures — the emission order of the block keys."""
        names = [field.name for field in fields(FlowPreCompletion)]

        assert names == ["max_failures"]

    def test_flow_pre_completion_constructible_kw_only(self) -> None:
        """FlowPreCompletion is keyword-only — positional construction raises TypeError."""
        with pytest.raises(TypeError):
            FlowPreCompletion(10)  # type: ignore[misc]
