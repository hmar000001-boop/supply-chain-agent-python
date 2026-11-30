"""Restricted B2 impasse-resolution child graph.

The child receives versioned references and a bounded reason, not parent objective contents,
capability grants or authoritative memory payloads. The host operation that validates return
is responsible for checking the current parent working-memory and intention versions.
"""

from __future__ import annotations

from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from .contracts import (
    CognitiveCycleOperations,
    CycleContext,
)


class B2ChildState(TypedDict, total=False):
    request_id: str
    execution_id: str
    memory_scope_id: str
    working_memory_id: str
    parent_working_memory_version: int
    evidence_set_id: str
    evidence_request_count: int
    evidence_response_id: str
    workspace_snapshot_id: str
    intention_id: str
    intention_version: int
    planner_id: str
    planner_session_id: str
    candidate_set_id: str
    planning_round: int
    planner_candidate_count: int
    selected_candidate_id: str
    impasse_case_id: str
    impasse_reason: str
    investigation_reference: str
    uncertainty_assessment_id: str
    uncertainty_assessment_version: int
    disposition: str
    recovery_procedure_draft_id: str
    reason: str


def _child_context(state: B2ChildState) -> CycleContext:
    return CycleContext(
        request_id=state["request_id"],
        execution_id=state["execution_id"],
        memory_scope_id=state["memory_scope_id"],
        request="B2 child investigation",
        working_memory_id=state["working_memory_id"],
        working_memory_version=state["parent_working_memory_version"],
        evidence_set_id=state.get("evidence_set_id", ""),
        evidence_request_count=state.get("evidence_request_count", 0),
        evidence_response_id=state.get("evidence_response_id", ""),
        workspace_snapshot_id=state.get("workspace_snapshot_id", ""),
        intention_id=state["intention_id"],
        intention_version=state["intention_version"],
        planner_id=state.get("planner_id", ""),
        planner_session_id=state.get("planner_session_id", ""),
        candidate_set_id=state.get("candidate_set_id", ""),
        planning_round=state.get("planning_round", 0),
        planner_candidate_count=state.get("planner_candidate_count", 0),
        selected_candidate_id=state.get("selected_candidate_id", ""),
        impasse_case_id=state.get("impasse_case_id", ""),
        impasse_investigation_reference=state.get("investigation_reference", ""),
        uncertainty_assessment_id=state["uncertainty_assessment_id"],
        uncertainty_assessment_version=state["uncertainty_assessment_version"],
        last_reason=state.get("reason", state.get("impasse_reason", "")),
    )


def build_b2_resolution_graph(operations: CognitiveCycleOperations):
    """Compile the B2 child graph; it deliberately has a separate state schema."""

    def open_case(state: B2ChildState) -> dict[str, object]:
        opened = operations.open_impasse(_child_context(state))
        return {"impasse_case_id": opened.case_id, "reason": opened.reason}

    def investigate(state: B2ChildState) -> dict[str, object]:
        investigated = operations.investigate_impasse(_child_context(state))
        return {
            "investigation_reference": investigated.investigation_reference,
            "reason": investigated.summary,
        }

    def refresh_uncertainty(state: B2ChildState) -> dict[str, object]:
        context = _child_context(state)
        previous = context.require_uncertainty_reference()
        trigger = (
            f"post-b2-investigation:{state["impasse_case_id"]}:{state["investigation_reference"]}"
        )
        current = operations.assess_uncertainty(context, trigger)
        if (
            current.assessment_id != previous.assessment_id
            or current.version != previous.version + 1
            or current.execution_id != context.execution_id
            or current.memory_scope_id != context.memory_scope_id
        ):
            raise PermissionError(
                (
                    "B2 uncertainty refresh must advance exactly one revision in the same "
                    "execution and scope"
                )
            )
        return {
            "uncertainty_assessment_id": current.assessment_id,
            "uncertainty_assessment_version": current.version,
        }

    def validate_return(state: B2ChildState) -> dict[str, object]:
        resolved = operations.validate_impasse_return(_child_context(state))
        return {
            "disposition": resolved.disposition.value,
            "recovery_procedure_draft_id": resolved.recovery_procedure_draft_id,
            "reason": resolved.reason,
        }

    builder = StateGraph(B2ChildState)
    builder.add_node("open-child", open_case)
    builder.add_node("investigate-child", investigate)
    builder.add_node("refresh-uncertainty", refresh_uncertainty)
    builder.add_node("validate-parent-return", validate_return)
    builder.add_edge(START, "open-child")
    builder.add_edge("open-child", "investigate-child")
    builder.add_edge("investigate-child", "refresh-uncertainty")
    builder.add_edge("refresh-uncertainty", "validate-parent-return")
    builder.add_edge("validate-parent-return", END)
    return builder.compile()


def b2_child_input(context: CycleContext) -> B2ChildState:
    """Project parent state into the intentionally smaller B2 child contract."""
    context.require_uncertainty_reference()
    if not context.working_memory_id or not context.intention_id:
        raise RuntimeError("B2 resolution requires parent working-memory and intention references")
    return {
        "request_id": context.request_id,
        "execution_id": context.execution_id,
        "memory_scope_id": context.memory_scope_id,
        "working_memory_id": context.working_memory_id,
        "parent_working_memory_version": context.working_memory_version,
        "evidence_set_id": context.evidence_set_id,
        "evidence_request_count": context.evidence_request_count,
        "evidence_response_id": context.evidence_response_id,
        "workspace_snapshot_id": context.workspace_snapshot_id,
        "intention_id": context.intention_id,
        "intention_version": context.intention_version,
        "planner_id": context.planner_id,
        "planner_session_id": context.planner_session_id,
        "candidate_set_id": context.candidate_set_id,
        "planning_round": context.planning_round,
        "planner_candidate_count": context.planner_candidate_count,
        "selected_candidate_id": context.selected_candidate_id,
        "impasse_case_id": context.impasse_case_id,
        "impasse_reason": context.last_reason,
        "investigation_reference": context.impasse_investigation_reference,
        "uncertainty_assessment_id": context.uncertainty_assessment_id,
        "uncertainty_assessment_version": context.uncertainty_assessment_version,
    }
