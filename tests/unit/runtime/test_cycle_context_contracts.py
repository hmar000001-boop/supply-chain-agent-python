"""Framework-neutral validation tests for the cognitive-cycle state contract."""

from __future__ import annotations

import pytest

from supply_chain_agent.runtime.contracts import (
    CycleContext,
    RequestInterpretationRequest,
    UncertaintyReference,
)
from supply_chain_agent.runtime.state import initial_cycle_state


def _initial_state() -> dict[str, object]:
    return initial_cycle_state(
        request_id="REQ-09",
        execution_id="exec-1",
        memory_scope_id="tenant-a",
        request="Resolve the delayed supply-chain order.",
    )


def test_initial_checkpoint_state_maps_to_framework_neutral_cycle_context() -> None:
    context = CycleContext.from_state(_initial_state())

    assert context.request_id == "REQ-09"
    assert context.execution_id == "exec-1"
    assert context.memory_scope_id == "tenant-a"
    assert context.planner_budget_scale_percent == 100
    assert context.uncertainty_assessment_id == ""


def test_b2_child_context_strips_request_objective_and_method_authority() -> None:
    state = _initial_state()
    state.update(
        {
            "working_memory_id": "wm-7",
            "working_memory_version": 12,
            "intention_id": "int-3",
            "intention_version": 4,
            "planning_method_id": "planner-cot",
            "planning_candidate_plan_reference": "plan-17",
            "intention_objective_fingerprint": "a" * 64,
            "uncertainty_assessment_id": "uncertainty-1",
            "uncertainty_assessment_version": 3,
        }
    )
    parent = CycleContext.from_state(state)

    child = parent.child_context(case_id="impasse-1", investigation_reference="investigation-1")

    assert child.request == "B2 child investigation"
    assert child.intention_id == "int-3"
    assert child.intention_version == 4
    assert child.planning_method_id == ""
    assert child.planning_candidate_plan_reference == ""
    assert child.intention_objective_fingerprint == ""
    assert child.impasse_case_id == "impasse-1"
    assert child.impasse_investigation_reference == "investigation-1"


def test_uncertainty_reference_is_bound_to_current_execution_and_scope() -> None:
    state = _initial_state()
    state.update(
        {
            "uncertainty_assessment_id": "uncertainty-1",
            "uncertainty_assessment_version": 2,
        }
    )

    reference = CycleContext.from_state(state).require_uncertainty_reference()

    assert reference == UncertaintyReference("uncertainty-1", 2, "exec-1", "tenant-a")


def test_cycle_context_rejects_incomplete_or_mismatched_method_binding() -> None:
    state = _initial_state()
    state["planning_method_id"] = "planner-cot"

    with pytest.raises(ValueError, match="supplied together"):
        CycleContext.from_state(state)


def test_request_interpretation_input_is_bounded_and_typed() -> None:
    request = RequestInterpretationRequest("Resolve order ORD-104", "Destination is North DC", 1)

    assert request.original_text == "Resolve order ORD-104"
    assert request.clarification_context == "Destination is North DC"
    assert request.clarification_round == 1

    with pytest.raises(ValueError, match="clarification_round"):
        RequestInterpretationRequest("Resolve order ORD-104", clarification_round=-1)

    with pytest.raises(ValueError, match="8000 characters"):
        RequestInterpretationRequest("x" * 8_001)
