"""Checkpoint-friendly LangGraph state for the CoALA cognitive cycle.

Only identifiers, versions, routing values and small bounded scalar collections belong here.
Full memory records, world snapshots, plans, approvals and action receipts remain in their
own services/repositories and are referenced by identifiers from this state.
"""

from __future__ import annotations

from typing import NotRequired, TypedDict


class CognitiveCycleState(TypedDict, total=False):
    request_id: str
    execution_id: str
    memory_scope_id: str
    request: str
    normalized_intent: str
    summary: str
    clarification_context: str
    clarification_response_id: str
    clarification_round: int
    working_memory_id: str
    working_memory_version: int
    evidence_set_id: str
    evidence_request_count: int
    evidence_response_id: str
    workspace_snapshot_id: str
    intention_id: str
    intention_version: int
    planning_method_id: str
    planning_candidate_plan_reference: str
    intention_objective_fingerprint: str
    planner_budget_scale_percent: int
    planner_budget_downshift_reason: str
    planner_id: str
    planner_session_id: str
    candidate_set_id: str
    planning_round: int
    planner_candidate_count: int
    planner_termination_reason: str
    reconsideration_count: int
    meta_control_round: int
    selected_candidate_id: str
    impasse_case_id: str
    impasse_investigation_reference: str
    recovery_procedure_draft_id: str
    approval_id: str
    approval_response_id: str
    approver_id: str
    approval_decision: str
    approval_evidence_reference: str
    human_control_response_id: str
    human_control_actor_id: str
    human_control_audit_reference: str
    human_control_actor_audit_id: str
    state_changing_candidate: bool
    uncertainty_assessment_id: str
    uncertainty_assessment_version: int
    evidence_maximum_uncertainty: float
    meta_control_maximum_uncertainty: float
    execution_operation_id: str
    execution_result_reference: str
    observation_id: str
    observation_disposition: str
    observation_memory_retry_count: int
    decision_status: str
    last_reason: str
    events: list[str]
    # A small marker used only by tests and debug views; never contains full planner records.
    schema_version: NotRequired[int]


_REQUIRED_INITIAL: dict[str, object] = {
    "normalized_intent": "",
    "summary": "",
    "clarification_context": "",
    "clarification_response_id": "",
    "clarification_round": 0,
    "working_memory_id": "",
    "working_memory_version": 0,
    "evidence_set_id": "",
    "evidence_request_count": 0,
    "evidence_response_id": "",
    "workspace_snapshot_id": "",
    "intention_id": "",
    "intention_version": 0,
    "planning_method_id": "",
    "planning_candidate_plan_reference": "",
    "intention_objective_fingerprint": "",
    "planner_budget_scale_percent": 100,
    "planner_budget_downshift_reason": "",
    "planner_id": "",
    "planner_session_id": "",
    "candidate_set_id": "",
    "planning_round": 0,
    "planner_candidate_count": 0,
    "planner_termination_reason": "",
    "reconsideration_count": 0,
    "meta_control_round": 0,
    "selected_candidate_id": "",
    "impasse_case_id": "",
    "impasse_investigation_reference": "",
    "recovery_procedure_draft_id": "",
    "approval_id": "",
    "approval_response_id": "",
    "approver_id": "",
    "approval_decision": "",
    "approval_evidence_reference": "",
    "human_control_response_id": "",
    "human_control_actor_id": "",
    "human_control_audit_reference": "",
    "human_control_actor_audit_id": "",
    "state_changing_candidate": False,
    "uncertainty_assessment_id": "",
    "uncertainty_assessment_version": 0,
    "evidence_maximum_uncertainty": 0.0,
    "meta_control_maximum_uncertainty": 0.0,
    "execution_operation_id": "",
    "execution_result_reference": "",
    "observation_id": "",
    "observation_disposition": "",
    "observation_memory_retry_count": 0,
    "decision_status": "CREATED",
    "last_reason": "",
    "events": [],
    "schema_version": 1,
}


def initial_cycle_state(
    *, request_id: str, execution_id: str, memory_scope_id: str, request: str
) -> CognitiveCycleState:
    """Create a complete, JSON/msgpack-friendly initial state for a new graph thread."""
    for name, value in (
        ("request_id", request_id),
        ("execution_id", execution_id),
        ("memory_scope_id", memory_scope_id),
        ("request", request),
    ):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{name} cannot be blank")
    return {
        **_REQUIRED_INITIAL,
        "request_id": request_id.strip(),
        "execution_id": execution_id.strip(),
        "memory_scope_id": memory_scope_id.strip(),
        "request": request.strip(),
    }  # type: ignore[return-value]
