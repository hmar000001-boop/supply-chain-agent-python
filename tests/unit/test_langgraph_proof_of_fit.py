"""Framework-level proof tests; these are not application-domain implementations."""

from __future__ import annotations

from typing import NotRequired, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt


class B2ChildState(TypedDict):
    """Deliberately restricted child scope: references and findings, not parent authority."""

    request_id: str
    execution_id: str
    memory_scope_id: str
    working_memory_id: str
    parent_working_memory_version: int
    intention_id: str
    intention_version: int
    impasse_reason: str
    case_id: NotRequired[str]
    investigation_reference: NotRequired[str]
    investigation_status: NotRequired[str]


class ParentState(TypedDict):
    """Parent retains the objective and capability context outside the child schema."""

    request_id: str
    execution_id: str
    memory_scope_id: str
    working_memory_id: str
    working_memory_version_at_impasse: int
    working_memory_version_at_return: int
    intention_id: str
    intention_version: int
    impasse_reason: str
    objective_fingerprint: str
    capability_scope_reference: str
    case_id: NotRequired[str]
    investigation_reference: NotRequired[str]
    disposition: NotRequired[str]


class ApprovalState(TypedDict, total=False):
    request_id: str
    candidate_reference: str
    approval: dict[str, object]
    effect_count: int
    status: str


def build_b2_child_graph():
    """Build a bounded child graph using a separate state schema and no mutation capability."""

    def open_case(state: B2ChildState) -> dict[str, object]:
        return {"case_id": f"b2:{state['execution_id']}:{state['request_id']}"}

    def investigate(state: B2ChildState) -> dict[str, object]:
        return {
            "investigation_reference": (
                f"investigation:{state['case_id']}:{state['memory_scope_id']}"
            )
        }

    def finish_investigation(state: B2ChildState) -> dict[str, object]:
        # The child reports its findings only. It cannot authorize a return to the parent.
        return {"investigation_status": "COMPLETE"}

    builder = StateGraph(B2ChildState)
    builder.add_node("open-child", open_case)
    builder.add_node("investigate-child", investigate)
    builder.add_node("finish-investigation", finish_investigation)
    builder.add_edge(START, "open-child")
    builder.add_edge("open-child", "investigate-child")
    builder.add_edge("investigate-child", "finish-investigation")
    builder.add_edge("finish-investigation", END)
    return builder.compile()


def build_b2_parent_graph():
    """Map only approved scalar references into the child, then merge its typed result."""
    child_graph = build_b2_child_graph()

    def run_child(state: ParentState) -> dict[str, object]:
        child_input: B2ChildState = {
            "request_id": state["request_id"],
            "execution_id": state["execution_id"],
            "memory_scope_id": state["memory_scope_id"],
            "working_memory_id": state["working_memory_id"],
            "parent_working_memory_version": state["working_memory_version_at_impasse"],
            "intention_id": state["intention_id"],
            "intention_version": state["intention_version"],
            "impasse_reason": state["impasse_reason"],
        }
        child_result = child_graph.invoke(child_input)
        # Reject the child result if the authoritative parent memory advanced during investigation.
        parent_is_current = (
            state["working_memory_version_at_impasse"]
            == state["working_memory_version_at_return"]
        )
        disposition = (
            "RETURNABLE"
            if parent_is_current and child_result["investigation_status"] == "COMPLETE"
            else "STALE_PARENT"
        )
        return {
            "case_id": child_result["case_id"],
            "investigation_reference": child_result["investigation_reference"],
            "disposition": disposition,
        }

    builder = StateGraph(ParentState)
    builder.add_node("resolve-impasse", run_child)
    builder.add_edge(START, "resolve-impasse")
    builder.add_edge("resolve-impasse", END)
    return builder.compile()


def build_approval_graph(*, checkpointer=None):
    """Build a minimal approval-before-effect graph used by the M0 framework tests."""

    def await_approval(state: ApprovalState) -> dict[str, object]:
        response = interrupt(
            {
                "kind": "candidate_approval",
                "request_id": state["request_id"],
                "candidate_reference": state["candidate_reference"],
            }
        )
        return {"approval": response}

    def dispatch_after_approval(state: ApprovalState) -> dict[str, object]:
        approved = state.get("approval", {}).get("approved") is True
        if not approved:
            return {"status": "REJECTED", "effect_count": state.get("effect_count", 0)}
        return {"status": "APPLIED", "effect_count": state.get("effect_count", 0) + 1}

    builder = StateGraph(ApprovalState)
    builder.add_node("await-approval", await_approval)
    builder.add_node("dispatch-after-approval", dispatch_after_approval)
    builder.add_edge(START, "await-approval")
    builder.add_edge("await-approval", "dispatch-after-approval")
    builder.add_edge("dispatch-after-approval", END)
    active_checkpointer = checkpointer if checkpointer is not None else InMemorySaver()
    return builder.compile(checkpointer=active_checkpointer)


def test_b2_child_receives_references_not_parent_objective_or_capabilities() -> None:
    graph = build_b2_parent_graph()
    parent_input: ParentState = {
        "request_id": "REQ-09",
        "execution_id": "exec-1",
        "memory_scope_id": "tenant-a",
        "working_memory_id": "wm-7",
        "working_memory_version_at_impasse": 12,
        "working_memory_version_at_return": 12,
        "intention_id": "int-3",
        "intention_version": 4,
        "impasse_reason": "NO_FEASIBLE_CANDIDATE",
        "objective_fingerprint": "objective-sha256:abc",
        "capability_scope_reference": "capability-set:dispatch-v2",
    }

    result = graph.invoke(parent_input)

    assert result["disposition"] == "RETURNABLE"
    assert result["case_id"] == "b2:exec-1:REQ-09"
    assert result["investigation_reference"].startswith("investigation:")
    assert result["objective_fingerprint"] == parent_input["objective_fingerprint"]
    capability_scope_reference = parent_input["capability_scope_reference"]
    assert result["capability_scope_reference"] == capability_scope_reference


def test_b2_child_result_is_rejected_when_parent_version_changes() -> None:
    graph = build_b2_parent_graph()
    parent_input: ParentState = {
        "request_id": "REQ-09",
        "execution_id": "exec-2",
        "memory_scope_id": "tenant-a",
        "working_memory_id": "wm-7",
        "working_memory_version_at_impasse": 12,
        "working_memory_version_at_return": 13,
        "intention_id": "int-3",
        "intention_version": 4,
        "impasse_reason": "NO_FEASIBLE_CANDIDATE",
        "objective_fingerprint": "objective-sha256:abc",
        "capability_scope_reference": "capability-set:dispatch-v2",
    }

    result = graph.invoke(parent_input)

    assert result["disposition"] == "STALE_PARENT"
    assert result["objective_fingerprint"] == parent_input["objective_fingerprint"]


def test_approval_interrupt_resumes_before_any_effect_is_applied() -> None:
    graph = build_approval_graph()
    config = {"configurable": {"thread_id": "m0-memory-approval"}}
    initial: ApprovalState = {
        "request_id": "REQ-09",
        "candidate_reference": "candidate-17",
        "effect_count": 0,
    }

    paused = graph.invoke(initial, config)

    assert "__interrupt__" in paused
    assert paused.get("effect_count", 0) == 0

    completed = graph.invoke(Command(resume={"approved": True}), config)

    assert completed["status"] == "APPLIED"
    assert completed["effect_count"] == 1


def test_approval_rejection_does_not_apply_effect() -> None:
    graph = build_approval_graph()
    config = {"configurable": {"thread_id": "m0-rejected-approval"}}
    initial: ApprovalState = {
        "request_id": "REQ-10",
        "candidate_reference": "candidate-18",
        "effect_count": 0,
    }

    paused = graph.invoke(initial, config)
    assert "__interrupt__" in paused

    completed = graph.invoke(Command(resume={"approved": False}), config)

    assert completed["status"] == "REJECTED"
    assert completed["effect_count"] == 0
