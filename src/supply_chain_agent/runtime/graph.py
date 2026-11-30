"""LangGraph implementation of the supply-chain CoALA cognitive cycle.

LangGraph owns sequencing, bounded routing and interrupt/checkpoint behavior. All domain truth,
CoALA memory, Fan & Lan mechanisms, planning, authorization, action dispatch and persistence are
provided through CognitiveCycleOperations and remain outside graph state.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from .b2 import b2_child_input, build_b2_resolution_graph
from .contracts import (
    CognitiveCycleOperations,
    CycleContext,
    HumanControlAction,
    IntentionAction,
    MetaControlAction,
    UncertaintyReference,
    WorkingMemoryUpdateDisposition,
)
from .state import CognitiveCycleState

MAX_CLARIFICATION_ROUNDS = 2
MAX_EVIDENCE_REQUESTS = 3
MAX_PLANNING_ROUNDS = 4
MAX_RECONSIDERATIONS = 5
MAX_OBSERVATION_MEMORY_RETRIES = 3
DEFAULT_RECURSION_LIMIT = 256


class CycleStateError(RuntimeError):
    """Raised when checkpoint state is incomplete or contradicts an authority boundary."""


def _event(state: Mapping[str, object], event: str, **updates: object) -> dict[str, object]:
    events = list(state.get("events", []))
    events.append(event)
    return {"events": events, **updates}


def _text(state: Mapping[str, object], key: str) -> str:
    value = state.get(key, "")
    return value.strip() if isinstance(value, str) else ""


def _integer(state: Mapping[str, object], key: str) -> int:
    value = state.get(key, 0)
    if not isinstance(value, int) or isinstance(value, bool):
        raise CycleStateError(f"checkpoint field {key} must be an integer")
    return value


def _current_uncertainty(context: CycleContext) -> UncertaintyReference | None:
    if not context.uncertainty_assessment_id and context.uncertainty_assessment_version == 0:
        return None
    return context.require_uncertainty_reference()


def _assess_uncertainty(
    state: CognitiveCycleState,
    operations: CognitiveCycleOperations,
    trigger_id: str,
    event: str,
) -> dict[str, object]:
    context = CycleContext.from_state(state)
    previous = _current_uncertainty(context)
    current = operations.assess_uncertainty(context, trigger_id)
    if (
        current.execution_id != context.execution_id
        or current.memory_scope_id != context.memory_scope_id
    ):
        raise PermissionError("uncertainty assessment belongs to another execution or memory scope")
    if previous is None:
        if current.version != 1:
            raise CycleStateError("initial uncertainty assessment must be version 1")
    elif current.assessment_id != previous.assessment_id or current.version != previous.version + 1:
        raise PermissionError(
            "uncertainty refresh must advance exactly one revision in the same assessment series"
        )
    return _event(
        state,
        f"{event}:v{current.version}",
        uncertainty_assessment_id=current.assessment_id,
        uncertainty_assessment_version=current.version,
    )


def _reduce_budget(current_percent: int, reduction_percent: int) -> int:
    if not 1 <= current_percent <= 100 or not 1 <= reduction_percent <= 90:
        raise ValueError("invalid cumulative planner budget reduction")
    return max(1, current_percent * (100 - reduction_percent) // 100)


def _route_to_b2_or_escalate(state: CognitiveCycleState) -> str:
    return "b2" if not _text(state, "impasse_case_id") else "escalate"


def build_cognitive_cycle_graph(
    operations: CognitiveCycleOperations,
    *,
    checkpointer: Any | None = None,
):
    """Build and compile the full lifecycle graph.

    A checkpointer is mandatory for production interrupt/resume. An in-memory saver is supplied
    for deterministic tests and local demonstrations; M5 supplies durable PostgreSQL composition.
    """
    if operations is None:
        raise ValueError("operations adapter is required")

    b2_graph = build_b2_resolution_graph(operations)

    def initialize(state: CognitiveCycleState) -> dict[str, object]:
        context = CycleContext.from_state(state)
        return _event(
            state,
            f"request-accepted:{context.request_id}",
            decision_status="RUNNING",
        )

    def interpret(state: CognitiveCycleState) -> dict[str, object]:
        result = operations.interpret(CycleContext.from_state(state))
        return _event(
            state,
            f"request-interpreted:{result.outcome.value}",
            normalized_intent=result.normalized_intent,
            summary=result.summary,
            decision_status=result.outcome.value,
            last_reason=result.summary,
        )

    def await_clarification(state: CognitiveCycleState) -> dict[str, object]:
        response = interrupt(
            {
                "kind": "clarification",
                "request_id": _text(state, "request_id"),
                (
                    "prompt"
                ): "Please provide the missing information needed to interpret this request.",
                "round": _integer(state, "clarification_round") + 1,
            }
        )
        if not isinstance(response, dict):
            raise CycleStateError("clarification resume must be a host-supplied object")
        clarification = response.get("clarification_text")
        response_id = response.get("response_reference")
        if (
            not isinstance(clarification, str)
            or not clarification.strip()
            or not isinstance(response_id, str)
            or not response_id.strip()
        ):
            raise CycleStateError(
                "clarification resume requires text and a host-issued response reference"
            )
        next_round = _integer(state, "clarification_round") + 1
        if next_round > MAX_CLARIFICATION_ROUNDS:
            raise CycleStateError("clarification round limit exceeded")
        resumed = {
            **state,
            "clarification_context": clarification.strip(),
            "clarification_response_id": response_id.strip(),
            "clarification_round": next_round,
        }
        operations.record_clarification(CycleContext.from_state(resumed))
        return _event(
            state,
            f"user-clarification-recorded:{next_round}",
            clarification_context="",
            clarification_response_id="",
            clarification_round=next_round,
            decision_status="CLARIFICATION_RECORDED",
        )

    def load_context(state: CognitiveCycleState) -> dict[str, object]:
        context = CycleContext.from_state(state)
        loaded = operations.load_context(context)
        binding_changed = (
            loaded.intention_id != context.intention_id
            or loaded.intention_version != context.intention_version
            or loaded.planning_method_id != context.planning_method_id
            or loaded.planning_candidate_plan_reference != context.planning_candidate_plan_reference
            or loaded.intention_objective_fingerprint != context.intention_objective_fingerprint
        )
        return _event(
            state,
            f"working-context-loaded:{loaded.working_memory_id}:v{loaded.working_memory_version}",
            planner_session_id="" if binding_changed else context.planner_session_id,
            working_memory_id=loaded.working_memory_id,
            working_memory_version=loaded.working_memory_version,
            intention_id=loaded.intention_id,
            intention_version=loaded.intention_version,
            planning_method_id=loaded.planning_method_id,
            planning_candidate_plan_reference=loaded.planning_candidate_plan_reference,
            intention_objective_fingerprint=loaded.intention_objective_fingerprint,
            decision_status="CONTEXT_READY",
        )

    def assess_before_retrieval(state: CognitiveCycleState) -> dict[str, object]:
        predecessor = (
            (
                f"{_text(state, "uncertainty_assessment_id")}-"
                f"v{_integer(state, "uncertainty_assessment_version")}"
            )
            if _text(state, "uncertainty_assessment_id")
            else "initial"
        )
        trigger = (
            f"pre-retrieval:wm-{_text(state, "working_memory_id")}:"
            f"v{_integer(state, "working_memory_version")}"
            f":intention-{_text(state, "intention_id")}:iv{_integer(state, "intention_version")}"
            f":method-{_text(state, "planning_method_id")}:evidence-"
            f"{_integer(state, "evidence_request_count")}"
            f":planning-{_integer(state, "planning_round")}:clarification-"
            f"{_integer(state, "clarification_round")}"
            f":predecessor-{predecessor}"
        )
        return _assess_uncertainty(state, operations, trigger, "uncertainty-before-retrieval")

    def retrieve(state: CognitiveCycleState) -> dict[str, object]:
        context = CycleContext.from_state(state)
        context.require_uncertainty_reference()
        result = operations.retrieve_evidence(context)
        updates: dict[str, object] = {
            "evidence_set_id": result.evidence_set_id,
            "evidence_maximum_uncertainty": result.maximum_uncertainty,
            "decision_status": result.disposition.value,
            "last_reason": result.reason,
        }
        if result.working_memory_id:
            updates["working_memory_id"] = result.working_memory_id
            updates["working_memory_version"] = result.working_memory_version
        return _event(state, f"evidence-retrieval:{result.disposition.value}", **updates)

    def assess_after_retrieval(state: CognitiveCycleState) -> dict[str, object]:
        trigger = (
            f"post-retrieval:{_text(state, "evidence_set_id")}:request-"
            f"{_integer(state, "evidence_request_count")}"
        )
        return _assess_uncertainty(state, operations, trigger, "uncertainty-after-retrieval")

    def await_external_evidence(state: CognitiveCycleState) -> dict[str, object]:
        response = interrupt(
            {
                "kind": "external_evidence",
                "request_id": _text(state, "request_id"),
                "execution_id": _text(state, "execution_id"),
                "reason": _text(state, "last_reason"),
                "request_number": _integer(state, "evidence_request_count") + 1,
            }
        )
        if not isinstance(response, dict):
            raise CycleStateError("external-evidence resume must be a host-supplied object")
        response_id = response.get("response_reference")
        if not isinstance(response_id, str) or not response_id.strip():
            raise CycleStateError(
                "external-evidence resume requires a host-issued evidence response reference"
            )
        resumed = {**state, "evidence_response_id": response_id.strip()}
        accepted = operations.accept_external_evidence(CycleContext.from_state(resumed))
        request_count = _integer(state, "evidence_request_count") + 1
        return _event(
            state,
            f"external-evidence:{accepted.acceptance.value}:request-{request_count}",
            evidence_set_id=accepted.evidence_set_id,
            evidence_response_id="",
            evidence_request_count=request_count,
            decision_status=accepted.acceptance.value,
            last_reason=accepted.reason,
        )

    def prepare_workspace(state: CognitiveCycleState) -> dict[str, object]:
        result = operations.prepare_workspace(CycleContext.from_state(state))
        return _event(
            state,
            f"workspace:{result.disposition.value}",
            workspace_snapshot_id=result.workspace_snapshot_id,
            decision_status=result.disposition.value,
            last_reason=result.reason,
        )

    def propose(state: CognitiveCycleState) -> dict[str, object]:
        result = operations.propose_candidates(CycleContext.from_state(state))
        round_number = _integer(state, "planning_round") + 1
        return _event(
            state,
            f"planner:{result.planner_id}:{result.termination_reason}",
            planner_id=result.planner_id,
            planner_session_id=result.planner_session_id,
            candidate_set_id=result.candidate_set_id,
            planner_candidate_count=result.candidate_count,
            planner_termination_reason=result.termination_reason,
            planning_round=round_number,
            decision_status="PLANS_PROPOSED",
            last_reason=f"candidate-count={result.candidate_count}",
        )

    def evaluate(state: CognitiveCycleState) -> dict[str, object]:
        result = operations.evaluate_candidates(CycleContext.from_state(state))
        return _event(
            state,
            f"candidate-evaluation:{result.disposition.value}",
            selected_candidate_id=result.selected_candidate_id,
            decision_status=result.disposition.value,
            last_reason=result.reason,
        )

    def resolve_b2(state: CognitiveCycleState) -> dict[str, object]:
        context = CycleContext.from_state(state)
        child_input = b2_child_input(context)
        child_result = b2_graph.invoke(child_input)
        disposition = child_result.get("disposition", "ESCALATE")
        return _event(
            state,
            f"b2-resolution:{disposition}",
            impasse_case_id=child_result.get("impasse_case_id", ""),
            impasse_investigation_reference=child_result.get("investigation_reference", ""),
            uncertainty_assessment_id=child_result.get("uncertainty_assessment_id", ""),
            uncertainty_assessment_version=child_result.get("uncertainty_assessment_version", 0),
            recovery_procedure_draft_id=child_result.get("recovery_procedure_draft_id", ""),
            decision_status=disposition,
            last_reason=child_result.get("reason", "B2 child returned no reason"),
        )

    def govern_intention(state: CognitiveCycleState) -> dict[str, object]:
        context = CycleContext.from_state(state)
        result = operations.govern_intention(context)
        reconsiderations = _integer(state, "reconsideration_count")
        if result.action in (IntentionAction.RECONSIDER, IntentionAction.CHANGE_METHOD):
            reconsiderations += 1
        authority_changed = (
            result.intention_id != context.intention_id
            or result.planning_method_id != context.planning_method_id
            or result.planning_candidate_plan_reference != context.planning_candidate_plan_reference
            or result.intention_objective_fingerprint != context.intention_objective_fingerprint
        )
        discard_session = authority_changed or result.action in (
            IntentionAction.RECONSIDER,
            IntentionAction.CHANGE_METHOD,
        )
        return _event(
            state,
            f"b4-intention:{result.action.value}",
            reconsideration_count=reconsiderations,
            planner_session_id="" if discard_session else context.planner_session_id,
            intention_id=result.intention_id,
            intention_version=result.intention_version,
            planning_method_id=result.planning_method_id,
            planning_candidate_plan_reference=result.planning_candidate_plan_reference,
            intention_objective_fingerprint=result.intention_objective_fingerprint,
            decision_status=result.action.value,
            last_reason=result.reason,
        )

    def govern_meta_control(state: CognitiveCycleState) -> dict[str, object]:
        context = CycleContext.from_state(state)
        result = operations.govern_meta_control(context)
        meta_round = _integer(state, "meta_control_round") + 1
        scale = _integer(state, "planner_budget_scale_percent")
        reason = _text(state, "planner_budget_downshift_reason")
        status = result.action.value
        explanation = result.explanation
        if result.action == MetaControlAction.REDUCE_COMPUTATION:
            directive = result.planner_budget_downshift
            if directive is None:
                raise CycleStateError(
                    "REDUCE_COMPUTATION requires a typed planner-budget downshift"
                )
            reduced = _reduce_budget(scale, directive.reduction_percent)
            if reduced == scale:
                status = "REDUCTION_EXHAUSTED"
                explanation += (
                    "; no further reduction is possible within the minimum compute envelope"
                )
            else:
                scale = reduced
                reason = (
                    f"{explanation} [{directive.policy_id}, {directive.reduction_percent}% "
                    f"reduction; "
                    f"cumulative scale={scale}%]"
                )
        return _event(
            state,
            f"b6-meta-control:{result.action.value}",
            meta_control_round=meta_round,
            meta_control_maximum_uncertainty=result.maximum_uncertainty,
            planner_budget_scale_percent=scale,
            planner_budget_downshift_reason=reason,
            decision_status=status,
            last_reason=explanation,
        )

    def await_human_control(state: CognitiveCycleState) -> dict[str, object]:
        response = interrupt(
            {
                "kind": "human_control",
                "request_id": _text(state, "request_id"),
                "reason": _text(state, "last_reason"),
                "allowed_actions": ["CONTINUE", "PROVIDE_EVIDENCE", "REDUCE_COMPUTATION", "ABORT"],
            }
        )
        if not isinstance(response, dict):
            raise CycleStateError("human-control resume must be a host-supplied object")
        response_id = response.get("response_reference")
        actor_id = response.get("authenticated_actor_id")
        if (
            not isinstance(response_id, str)
            or not response_id.strip()
            or not isinstance(actor_id, str)
            or not actor_id.strip()
        ):
            raise CycleStateError(
                (
                    "human-control resume requires a host-issued response and authenticated actor "
                    "reference"
                )
            )
        resumed = {
            **state,
            "human_control_response_id": response_id.strip(),
            "human_control_actor_id": actor_id.strip(),
        }
        result = operations.resolve_human_control(CycleContext.from_state(resumed))
        if result.response_reference != response_id.strip() or result.actor_id != actor_id.strip():
            raise PermissionError(
                "human-control identity/reference do not match host-authenticated resume data"
            )
        scale = _integer(state, "planner_budget_scale_percent")
        reason = _text(state, "planner_budget_downshift_reason")
        status = result.action.value
        explanation = result.reason
        if result.action == HumanControlAction.REDUCE_COMPUTATION:
            reduced = _reduce_budget(scale, 50)
            if reduced == scale:
                status = "REDUCTION_EXHAUSTED"
                explanation += "; minimum compute envelope already reached"
            else:
                scale = reduced
                reason = (
                    f"{explanation} [human-authorized 50% reduction; cumulative scale={scale}%]"
                )
        return _event(
            state,
            f"human-control:{result.action.value}",
            human_control_response_id="",
            human_control_actor_id="",
            human_control_audit_reference=result.response_reference,
            human_control_actor_audit_id=result.actor_id,
            planner_budget_scale_percent=scale,
            planner_budget_downshift_reason=reason,
            decision_status=status,
            last_reason=explanation,
        )

    def authorize(state: CognitiveCycleState) -> dict[str, object]:
        result = operations.prepare_authorization(CycleContext.from_state(state))
        return _event(
            state,
            f"authorization:{result.disposition.value}",
            approval_id=result.approval_id,
            state_changing_candidate=result.state_changing,
            decision_status=result.disposition.value,
            last_reason=result.reason,
        )

    def await_approval(state: CognitiveCycleState) -> dict[str, object]:
        approval_id = _text(state, "approval_id")
        if (
            not approval_id
            or not _text(state, "selected_candidate_id")
            or not _text(state, "candidate_set_id")
        ):
            raise CycleStateError(
                "approval request is not bound to a selected candidate and candidate set"
            )
        response = interrupt(
            {
                "kind": "candidate_approval",
                "request_id": _text(state, "request_id"),
                "approval_id": approval_id,
                "candidate_id": _text(state, "selected_candidate_id"),
                "candidate_set_id": _text(state, "candidate_set_id"),
                "intention_id": _text(state, "intention_id"),
                "intention_version": _integer(state, "intention_version"),
            }
        )
        if not isinstance(response, dict):
            raise CycleStateError("approval resume must be a host-supplied object")
        response_id = response.get("response_reference")
        approver_id = response.get("authenticated_approver_id")
        if (
            not isinstance(response_id, str)
            or not response_id.strip()
            or not isinstance(approver_id, str)
            or not approver_id.strip()
        ):
            raise CycleStateError(
                (
                    "approval resume requires host-issued response and authenticated approver "
                    "references"
                )
            )
        resumed = {
            **state,
            "approval_response_id": response_id.strip(),
            "approver_id": approver_id.strip(),
        }
        result = operations.resolve_approval(CycleContext.from_state(resumed))
        if result.approval_id != approval_id:
            raise PermissionError("approval response resolved to a different approval record")
        if (
            result.candidate_id != _text(state, "selected_candidate_id")
            or result.candidate_set_id != _text(state, "candidate_set_id")
            or result.intention_id != _text(state, "intention_id")
            or result.intention_version != _integer(state, "intention_version")
        ):
            raise PermissionError(
                "approval is not bound to the exact candidate set and intention version"
            )
        if result.approver_id != approver_id.strip():
            raise PermissionError("approval approver does not match the authenticated host actor")
        return _event(
            state,
            f"approval-resolution:{result.disposition.value}",
            approval_response_id=response_id.strip(),
            approver_id=result.approver_id,
            approval_decision=result.disposition.value,
            approval_evidence_reference=result.evidence_reference,
            decision_status=result.disposition.value,
            last_reason=result.reason,
        )

    def revalidate(state: CognitiveCycleState) -> dict[str, object]:
        result = operations.revalidate_plan(CycleContext.from_state(state))
        return _event(
            state,
            f"plan-revalidation:{result.disposition.value}",
            decision_status=result.disposition.value,
            last_reason=result.reason,
        )

    def execute(state: CognitiveCycleState) -> dict[str, object]:
        result = operations.execute_authorized_candidate(CycleContext.from_state(state))
        return _event(
            state,
            f"action-execution:{result.disposition.value}",
            execution_operation_id=result.operation_id,
            execution_result_reference=result.result_reference,
            decision_status=result.disposition.value,
            last_reason=result.reason,
        )

    def observe(state: CognitiveCycleState) -> dict[str, object]:
        context = CycleContext.from_state(state)
        observation = operations.observe_and_reconcile(context)
        memory_update = operations.update_working_memory_from_observation(context, observation)
        status = observation.disposition.value
        reason = observation.reason
        if memory_update.disposition == WorkingMemoryUpdateDisposition.CONFLICT:
            status = "WORKING_MEMORY_CONFLICT"
            reason = (
                f"Persisted observation has a working-memory version conflict: "
                f"{memory_update.reason}"
            )
        elif memory_update.disposition == WorkingMemoryUpdateDisposition.FAILED:
            status = "WORKING_MEMORY_UPDATE_FAILED"
            reason = memory_update.reason
        updates: dict[str, object] = {
            "observation_id": observation.observation_id,
            "observation_disposition": observation.disposition.value,
            "observation_memory_retry_count": 0,
            "evidence_set_id": observation.evidence_set_id or context.evidence_set_id,
            "decision_status": status,
            "last_reason": reason,
        }
        if memory_update.disposition == WorkingMemoryUpdateDisposition.UPDATED:
            updates["working_memory_id"] = memory_update.working_memory_id
            updates["working_memory_version"] = memory_update.working_memory_version
        return _event(
            state,
            (
                f"post-action-observation:{observation.disposition.value};working-memory:"
                f"{memory_update.disposition.value}"
            ),
            **updates,
        )

    def reload_memory_after_observation_conflict(state: CognitiveCycleState) -> dict[str, object]:
        if not _text(state, "observation_id"):
            raise CycleStateError(
                "cannot retry working-memory projection without a persisted observation reference"
            )
        loaded = operations.load_context(CycleContext.from_state(state))
        return _event(
            state,
            f"working-memory-reloaded-for-observation:{loaded.working_memory_version}",
            working_memory_id=loaded.working_memory_id,
            working_memory_version=loaded.working_memory_version,
            intention_id=loaded.intention_id,
            intention_version=loaded.intention_version,
            decision_status="WORKING_MEMORY_RELOADED",
        )

    def retry_observation_memory_update(state: CognitiveCycleState) -> dict[str, object]:
        result = operations.update_working_memory_from_stored_observation(
            CycleContext.from_state(state)
        )
        attempts = _integer(state, "observation_memory_retry_count") + 1
        if result.disposition == WorkingMemoryUpdateDisposition.UPDATED:
            status = _text(state, "observation_disposition")
        elif (
            result.disposition == WorkingMemoryUpdateDisposition.CONFLICT
            and attempts < MAX_OBSERVATION_MEMORY_RETRIES
        ):
            status = "WORKING_MEMORY_CONFLICT"
        else:
            status = "WORKING_MEMORY_UPDATE_FAILED"
        updates: dict[str, object] = {
            "observation_memory_retry_count": attempts,
            "decision_status": status,
            "last_reason": result.reason,
        }
        if result.disposition == WorkingMemoryUpdateDisposition.UPDATED:
            updates["working_memory_id"] = result.working_memory_id
            updates["working_memory_version"] = result.working_memory_version
        return _event(
            state,
            f"working-memory-observation-retry:{result.disposition.value}:attempt={attempts}",
            **updates,
        )

    def learn(state: CognitiveCycleState) -> dict[str, object]:
        result = operations.record_outcome_episode(CycleContext.from_state(state))
        return _event(
            state,
            f"outcome-episode-recorded-unverified:{result.episode_id}",
            decision_status="OUTCOME_RECORDED_UNVERIFIED",
            last_reason=f"episode={result.episode_id}",
        )

    def complete(state: CognitiveCycleState) -> dict[str, object]:
        terminal = (
            "TERMINATED_BY_INTENTION"
            if _text(state, "decision_status") == "TERMINATE"
            else "COMPLETED"
        )
        return _event(state, f"cognitive-cycle:{terminal}", decision_status=terminal)

    def escalate(state: CognitiveCycleState) -> dict[str, object]:
        reason = (
            _text(state, "last_reason") or "Cognitive cycle stopped without an executable outcome"
        )
        operations.record_escalation(CycleContext.from_state(state), reason)
        return _event(
            state, "cognitive-cycle:ESCALATED", decision_status="ESCALATED", last_reason=reason
        )

    def interpretation_route(state: CognitiveCycleState) -> str:
        status = _text(state, "decision_status")
        if status == "READY":
            return "load-context"
        if (
            status == "NEEDS_CLARIFICATION"
            and _integer(state, "clarification_round") < MAX_CLARIFICATION_ROUNDS
        ):
            return "await-clarification"
        return "escalate"

    def evidence_route(state: CognitiveCycleState) -> str:
        status = _text(state, "decision_status")
        if status == "READY":
            return "assess-after-retrieval"
        if (
            status == "NEEDS_EXTERNAL_EVIDENCE"
            and _integer(state, "evidence_request_count") < MAX_EVIDENCE_REQUESTS
        ):
            return "await-evidence"
        if status == "IMPASSE":
            return _route_to_b2_or_escalate(state)
        return "escalate"

    def accepted_evidence_route(state: CognitiveCycleState) -> str:
        status = _text(state, "decision_status")
        if status == "ACCEPTED":
            return "load-context"
        if status == "IMPASSE":
            return _route_to_b2_or_escalate(state)
        return "escalate"

    def workspace_route(state: CognitiveCycleState) -> str:
        status = _text(state, "decision_status")
        if status == "ADMITTED":
            return "propose"
        if status in ("INCOMPLETE", "INSUFFICIENT_CAPACITY"):
            return _route_to_b2_or_escalate(state)
        return "escalate"

    def evaluation_route(state: CognitiveCycleState) -> str:
        status = _text(state, "decision_status")
        if status == "SELECTED":
            return "refresh-after-planning"
        if (
            status == "NEEDS_MORE_SEARCH"
            and _integer(state, "planning_round") < MAX_PLANNING_ROUNDS
        ):
            return "propose"
        if (
            status == "NEEDS_EVIDENCE"
            and _integer(state, "evidence_request_count") < MAX_EVIDENCE_REQUESTS
        ):
            return "await-evidence"
        if status in ("IMPASSE", "NO_FEASIBLE_CANDIDATE"):
            return "refresh-before-impasse" if not _text(state, "impasse_case_id") else "escalate"
        return "escalate"

    def b2_route(state: CognitiveCycleState) -> str:
        return "load-context" if _text(state, "decision_status") == "RESOLVED" else "escalate"

    def intention_route(state: CognitiveCycleState) -> str:
        status = _text(state, "decision_status")
        if status == "CONTINUE":
            return "meta-control"
        if status in ("RECONSIDER", "CHANGE_METHOD"):
            return (
                "load-context"
                if _integer(state, "reconsideration_count") <= MAX_RECONSIDERATIONS
                else "escalate"
            )
        if status == "SUSPEND":
            return "await-human-control"
        if status == "TERMINATE":
            return "complete"
        return "escalate"

    def meta_route(state: CognitiveCycleState) -> str:
        status = _text(state, "decision_status")
        if status == "CONTINUE":
            return "authorize"
        if status == "REQUEST_EVIDENCE":
            return (
                "await-evidence"
                if _integer(state, "evidence_request_count") < MAX_EVIDENCE_REQUESTS
                else "escalate"
            )
        if status == "REDUCE_COMPUTATION":
            return (
                "propose"
                if _integer(state, "meta_control_round") < MAX_RECONSIDERATIONS
                else "escalate"
            )
        if status == "INTERRUPT_FOR_HUMAN":
            return "await-human-control"
        return "escalate"

    def human_control_route(state: CognitiveCycleState) -> str:
        status = _text(state, "decision_status")
        if status == "CONTINUE":
            return "refresh-after-human"
        if status == "PROVIDE_EVIDENCE":
            return (
                "await-evidence"
                if _integer(state, "evidence_request_count") < MAX_EVIDENCE_REQUESTS
                else "escalate"
            )
        if status == "REDUCE_COMPUTATION":
            return (
                "propose"
                if _integer(state, "meta_control_round") < MAX_RECONSIDERATIONS
                else "escalate"
            )
        return "escalate"

    def authorization_route(state: CognitiveCycleState) -> str:
        status = _text(state, "decision_status")
        if status == "NO_APPROVAL_REQUIRED":
            return "revalidate"
        if status == "REQUIRES_APPROVAL":
            return "await-approval"
        return "escalate"

    def approval_route(state: CognitiveCycleState) -> str:
        return "revalidate" if _text(state, "decision_status") == "APPROVED" else "escalate"

    def revalidation_route(state: CognitiveCycleState) -> str:
        status = _text(state, "decision_status")
        if status == "VALID":
            return "execute"
        if status == "STALE":
            return (
                "load-context"
                if _integer(state, "planning_round") < MAX_RECONSIDERATIONS
                else "escalate"
            )
        if status == "NEEDS_EVIDENCE":
            return (
                "await-evidence"
                if _integer(state, "evidence_request_count") < MAX_EVIDENCE_REQUESTS
                else "escalate"
            )
        return "escalate"

    def execution_route(state: CognitiveCycleState) -> str:
        return (
            "observe"
            if _text(state, "decision_status") in ("SUCCEEDED", "UNKNOWN_OUTCOME")
            else "escalate"
        )

    def observation_route(state: CognitiveCycleState) -> str:
        status = _text(state, "decision_status")
        if status == "OBJECTIVE_SATISFIED":
            return "learn"
        if status == "RECONSIDER":
            return "load-context"
        if status == "NEEDS_EVIDENCE":
            return (
                "await-evidence"
                if _integer(state, "evidence_request_count") < MAX_EVIDENCE_REQUESTS
                else "escalate"
            )
        if status == "WORKING_MEMORY_CONFLICT":
            return "reload-memory"
        return "escalate"

    def memory_retry_route(state: CognitiveCycleState) -> str:
        status = _text(state, "decision_status")
        if status == "OBJECTIVE_SATISFIED":
            return "learn"
        if status == "RECONSIDER":
            return "load-context"
        if status == "NEEDS_EVIDENCE":
            return (
                "await-evidence"
                if _integer(state, "evidence_request_count") < MAX_EVIDENCE_REQUESTS
                else "escalate"
            )
        if status == "WORKING_MEMORY_CONFLICT":
            return "reload-memory"
        return "escalate"

    def assess_after_planning(state: CognitiveCycleState) -> dict[str, object]:
        return _assess_uncertainty(
            state,
            operations,
            (
                f"post-planning:{_text(state, "candidate_set_id")}:round-"
                f"{_integer(state, "planning_round")}"
            ),
            "uncertainty-after-planning",
        )

    def assess_before_impasse(state: CognitiveCycleState) -> dict[str, object]:
        return _assess_uncertainty(
            state,
            operations,
            (
                f"pre-impasse-planning:{_text(state, "candidate_set_id")}:round-"
                f"{_integer(state, "planning_round")}"
            ),
            "uncertainty-before-impasse",
        )

    def assess_after_human(state: CognitiveCycleState) -> dict[str, object]:
        return _assess_uncertainty(
            state,
            operations,
            (
                f"post-human-control:{_text(state, "human_control_audit_reference")}:meta-"
                f"{_integer(state, "meta_control_round")}"
            ),
            "uncertainty-after-human-control",
        )

    builder = StateGraph(CognitiveCycleState)
    nodes = {
        "initialize": initialize,
        "interpret": interpret,
        "await-clarification": await_clarification,
        "load-context": load_context,
        "assess-before-retrieval": assess_before_retrieval,
        "retrieve": retrieve,
        "assess-after-retrieval": assess_after_retrieval,
        "await-evidence": await_external_evidence,
        "prepare-workspace": prepare_workspace,
        "propose": propose,
        "evaluate": evaluate,
        "assess-after-planning": assess_after_planning,
        "assess-before-impasse": assess_before_impasse,
        "assess-after-human": assess_after_human,
        "b2-resolution": resolve_b2,
        "govern-intention": govern_intention,
        "govern-meta-control": govern_meta_control,
        "await-human-control": await_human_control,
        "authorize": authorize,
        "await-approval": await_approval,
        "revalidate": revalidate,
        "execute": execute,
        "observe": observe,
        "reload-memory": reload_memory_after_observation_conflict,
        "retry-memory-update": retry_observation_memory_update,
        "learn": learn,
        "complete": complete,
        "escalate": escalate,
    }
    for name, node in nodes.items():
        builder.add_node(name, node)
    builder.add_edge(START, "initialize")
    builder.add_edge("initialize", "interpret")
    builder.add_conditional_edges(
        "interpret",
        interpretation_route,
        {
            "load-context": "load-context",
            "await-clarification": "await-clarification",
            "escalate": "escalate",
        },
    )
    builder.add_edge("await-clarification", "interpret")
    builder.add_edge("load-context", "assess-before-retrieval")
    builder.add_edge("assess-before-retrieval", "retrieve")
    builder.add_conditional_edges(
        "retrieve",
        evidence_route,
        {
            "assess-after-retrieval": "assess-after-retrieval",
            "await-evidence": "await-evidence",
            "b2": "b2-resolution",
            "escalate": "escalate",
        },
    )
    builder.add_edge("assess-after-retrieval", "prepare-workspace")
    builder.add_conditional_edges(
        "await-evidence",
        accepted_evidence_route,
        {
            "load-context": "load-context",
            "b2": "b2-resolution",
            "escalate": "escalate",
        },
    )
    builder.add_conditional_edges(
        "prepare-workspace",
        workspace_route,
        {
            "propose": "propose",
            "b2": "b2-resolution",
            "escalate": "escalate",
        },
    )
    builder.add_edge("propose", "evaluate")
    builder.add_conditional_edges(
        "evaluate",
        evaluation_route,
        {
            "refresh-after-planning": "assess-after-planning",
            "propose": "propose",
            "await-evidence": "await-evidence",
            "refresh-before-impasse": "assess-before-impasse",
            "escalate": "escalate",
        },
    )
    builder.add_edge("assess-after-planning", "govern-intention")
    builder.add_edge("assess-before-impasse", "b2-resolution")
    builder.add_conditional_edges(
        "b2-resolution",
        b2_route,
        {
            "load-context": "load-context",
            "escalate": "escalate",
        },
    )
    builder.add_conditional_edges(
        "govern-intention",
        intention_route,
        {
            "meta-control": "govern-meta-control",
            "load-context": "load-context",
            "await-human-control": "await-human-control",
            "complete": "complete",
            "escalate": "escalate",
        },
    )
    builder.add_conditional_edges(
        "govern-meta-control",
        meta_route,
        {
            "authorize": "authorize",
            "await-evidence": "await-evidence",
            "propose": "propose",
            "await-human-control": "await-human-control",
            "escalate": "escalate",
        },
    )
    builder.add_conditional_edges(
        "await-human-control",
        human_control_route,
        {
            "refresh-after-human": "assess-after-human",
            "await-evidence": "await-evidence",
            "propose": "propose",
            "escalate": "escalate",
        },
    )
    builder.add_edge("assess-after-human", "govern-meta-control")
    builder.add_conditional_edges(
        "authorize",
        authorization_route,
        {
            "revalidate": "revalidate",
            "await-approval": "await-approval",
            "escalate": "escalate",
        },
    )
    builder.add_conditional_edges(
        "await-approval",
        approval_route,
        {
            "revalidate": "revalidate",
            "escalate": "escalate",
        },
    )
    builder.add_conditional_edges(
        "revalidate",
        revalidation_route,
        {
            "execute": "execute",
            "load-context": "load-context",
            "await-evidence": "await-evidence",
            "escalate": "escalate",
        },
    )
    builder.add_conditional_edges(
        "execute", execution_route, {"observe": "observe", "escalate": "escalate"}
    )
    builder.add_conditional_edges(
        "observe",
        observation_route,
        {
            "learn": "learn",
            "load-context": "load-context",
            "await-evidence": "await-evidence",
            "reload-memory": "reload-memory",
            "escalate": "escalate",
        },
    )
    builder.add_edge("reload-memory", "retry-memory-update")
    builder.add_conditional_edges(
        "retry-memory-update",
        memory_retry_route,
        {
            "learn": "learn",
            "load-context": "load-context",
            "await-evidence": "await-evidence",
            "reload-memory": "reload-memory",
            "escalate": "escalate",
        },
    )
    builder.add_edge("learn", "complete")
    builder.add_edge("complete", END)
    builder.add_edge("escalate", END)
    active_checkpointer = checkpointer if checkpointer is not None else InMemorySaver()
    return builder.compile(checkpointer=active_checkpointer)


def resume_cycle(graph: Any, thread_id: str, response: Mapping[str, object]) -> dict[str, object]:
    """Resume a paused graph using the same checkpoint thread and host-verified references."""
    if not thread_id.strip():
        raise ValueError("thread_id cannot be blank")
    if not isinstance(response, Mapping):
        raise TypeError("resume response must be a mapping")
    return graph.invoke(Command(resume=dict(response)), {"configurable": {"thread_id": thread_id}})
