"""Integration tests for cognitive-cycle routing and human-interruption boundaries."""

from __future__ import annotations

from dataclasses import replace

import pytest

from supply_chain_agent.runtime.contracts import (
    ApprovalDisposition,
    ApprovalResolved,
    AuthorizationDisposition,
    AuthorizationPrepared,
    CandidateEvaluation,
    ContextLoaded,
    CycleContext,
    EpisodeRecorded,
    EvaluationDisposition,
    EvidenceAcceptance,
    EvidenceAccepted,
    EvidenceDisposition,
    EvidenceRetrieved,
    ExecutionDisposition,
    ExternalObservation,
    HumanControlAction,
    HumanControlResolution,
    ImpasseDisposition,
    ImpasseInvestigated,
    ImpasseOpened,
    ImpasseResolved,
    IntentionAction,
    IntentionGovernance,
    InterpretationOutcome,
    InterpretationResult,
    MetaControlAction,
    MetaControlDecision,
    ObservationDisposition,
    PlannerBudgetDownshift,
    PlanningPrepared,
    PlanRevalidation,
    RevalidationDisposition,
    UncertaintyReference,
    WorkingMemoryUpdated,
    WorkingMemoryUpdateDisposition,
    WorkspaceDisposition,
    WorkspacePrepared,
)
from supply_chain_agent.runtime.graph import build_cognitive_cycle_graph, resume_cycle
from supply_chain_agent.runtime.state import initial_cycle_state

OBJECTIVE_FINGERPRINT = "a" * 64


class FakeOperations:
    """Deterministic host adapter; graph tests never call a model or mutate a real system."""

    def __init__(self) -> None:
        self.uncertainty_version = 0
        self.interpretation_calls = 0
        self.clarifications: list[str] = []
        self.retrieval_calls = 0
        self.evidence_acceptance = EvidenceAcceptance.ACCEPTED
        self.proposal_calls = 0
        self.evaluations: list[EvaluationDisposition] = [EvaluationDisposition.SELECTED]
        self.impasse_disposition = ImpasseDisposition.UNRESOLVED
        self.intention_action = IntentionAction.CONTINUE
        self.meta_actions: list[MetaControlAction] = [MetaControlAction.CONTINUE]
        self.authorization = AuthorizationDisposition.NO_APPROVAL_REQUIRED
        self.state_changing = False
        self.approval_disposition = ApprovalDisposition.APPROVED
        self.revalidation = RevalidationDisposition.VALID
        self.execution_disposition = ExecutionDisposition.SUCCEEDED
        self.observation_disposition = ObservationDisposition.OBJECTIVE_SATISFIED
        self.memory_update_dispositions: list[WorkingMemoryUpdateDisposition] = [
            WorkingMemoryUpdateDisposition.UPDATED
        ]
        self.retry_update_disposition = WorkingMemoryUpdateDisposition.UPDATED
        self.human_action = HumanControlAction.CONTINUE
        self.execution_calls = 0
        self.observation_calls = 0
        self.stored_observation_update_calls = 0
        self.episode_calls = 0
        self.escalations: list[str] = []
        self.child_contexts: list[CycleContext] = []
        self.loaded_contexts: list[CycleContext] = []
        self.change_method_on_governance = False

    def interpret(self, context: CycleContext) -> InterpretationResult:
        self.interpretation_calls += 1
        if not self.clarifications and self.interpretation_calls == 1:
            return (
                InterpretationResult(
                    InterpretationOutcome.NEEDS_CLARIFICATION,
                    "clarify supply request",
                    "Destination is missing.",
                )
                if self._needs_clarification
                else InterpretationResult(
                    InterpretationOutcome.READY,
                    "reconcile disrupted order",
                    "Request is ready for deterministic analysis.",
                )
            )
        return InterpretationResult(
            InterpretationOutcome.READY,
            "reconcile disrupted order",
            "Clarification recorded; request is ready.",
        )

    @property
    def _needs_clarification(self) -> bool:
        return getattr(self, "needs_clarification", False)

    def record_clarification(self, context: CycleContext) -> None:
        self.clarifications.append(context.clarification_context)

    def load_context(self, context: CycleContext) -> ContextLoaded:
        self.loaded_contexts.append(context)
        changed = self.change_method_on_governance and context.reconsideration_count > 0
        return ContextLoaded(
            "wm-1",
            max(1, context.working_memory_version),
            "intention-1",
            2 if changed else 1,
            "planner-tot" if changed else "planner-cot",
            "method-plan-tot" if changed else "method-plan-1",
            OBJECTIVE_FINGERPRINT,
        )

    def assess_uncertainty(self, context: CycleContext, trigger_id: str) -> UncertaintyReference:
        self.uncertainty_version += 1
        return UncertaintyReference(
            "uncertainty-series-1",
            self.uncertainty_version,
            context.execution_id,
            context.memory_scope_id,
        )

    def retrieve_evidence(self, context: CycleContext) -> EvidenceRetrieved:
        self.retrieval_calls += 1
        disposition = EvidenceDisposition.READY
        if getattr(self, "needs_external_evidence_once", False) and self.retrieval_calls == 1:
            disposition = EvidenceDisposition.NEEDS_EXTERNAL_EVIDENCE
        return EvidenceRetrieved(
            disposition,
            "evidence-set-1" if disposition == EvidenceDisposition.READY else "",
            0.2,
            "Evidence retrieved."
            if disposition == EvidenceDisposition.READY
            else "Carrier evidence is missing.",
        )

    def accept_external_evidence(self, context: CycleContext) -> EvidenceAccepted:
        assert context.evidence_response_id == "evidence-response-1"
        return EvidenceAccepted(
            self.evidence_acceptance, "evidence-set-2", "External evidence accepted."
        )

    def prepare_workspace(self, context: CycleContext) -> WorkspacePrepared:
        return WorkspacePrepared(
            WorkspaceDisposition.ADMITTED, "workspace-1", "Workspace admitted."
        )

    def propose_candidates(self, context: CycleContext) -> PlanningPrepared:
        self.proposal_calls += 1
        return PlanningPrepared(
            "COT_SEQUENTIAL",
            f"planner-session-{self.proposal_calls}",
            f"candidate-set-{self.proposal_calls}",
            1,
            "COMPLETED",
        )

    def evaluate_candidates(self, context: CycleContext) -> CandidateEvaluation:
        disposition = self.evaluations.pop(0) if len(self.evaluations) > 1 else self.evaluations[0]
        candidate = "candidate-1" if disposition == EvaluationDisposition.SELECTED else ""
        return CandidateEvaluation(disposition, candidate, f"Evaluation: {disposition.value}.")

    def open_impasse(self, context: CycleContext) -> ImpasseOpened:
        self.child_contexts.append(context)
        return ImpasseOpened("impasse-1", "No feasible action candidate.")

    def investigate_impasse(self, context: CycleContext) -> ImpasseInvestigated:
        self.child_contexts.append(context)
        return ImpasseInvestigated("investigation-1", "Capacity and route alternatives reviewed.")

    def validate_impasse_return(self, context: CycleContext) -> ImpasseResolved:
        self.child_contexts.append(context)
        findings = (
            "validated-findings-1"
            if self.impasse_disposition == ImpasseDisposition.RESOLVED
            else ""
        )
        return ImpasseResolved(self.impasse_disposition, findings, "Parent version revalidated.")

    def govern_intention(self, context: CycleContext) -> IntentionGovernance:
        if self.change_method_on_governance and context.reconsideration_count == 0:
            return IntentionGovernance(
                IntentionAction.CHANGE_METHOD,
                "intention-1",
                2,
                "Switch to the bounded tree-search method without changing the objective.",
                "planner-tot",
                "method-plan-tot",
                context.intention_objective_fingerprint,
            )
        method_id = (
            "planner-tot" if context.reconsideration_count > 0 else context.planning_method_id
        )
        plan_reference = (
            "method-plan-tot"
            if context.reconsideration_count > 0
            else context.planning_candidate_plan_reference
        )
        return IntentionGovernance(
            self.intention_action,
            "intention-1",
            2 if context.reconsideration_count > 0 else 1,
            "Intention governance decision.",
            method_id,
            plan_reference,
            context.intention_objective_fingerprint,
        )

    def govern_meta_control(self, context: CycleContext) -> MetaControlDecision:
        action = self.meta_actions.pop(0) if len(self.meta_actions) > 1 else self.meta_actions[0]
        downshift = (
            PlannerBudgetDownshift("test-policy", 50)
            if action == MetaControlAction.REDUCE_COMPUTATION
            else None
        )
        return MetaControlDecision(action, "Meta-control decision.", 0.2, downshift)

    def resolve_human_control(self, context: CycleContext) -> HumanControlResolution:
        return HumanControlResolution(
            self.human_action,
            context.human_control_actor_id,
            context.human_control_response_id,
            "Host response authenticated.",
        )

    def prepare_authorization(self, context: CycleContext) -> AuthorizationPrepared:
        return AuthorizationPrepared(
            self.authorization,
            self.state_changing,
            "approval-1"
            if self.authorization == AuthorizationDisposition.REQUIRES_APPROVAL
            else "",
            "Authorization policy evaluated.",
        )

    def resolve_approval(self, context: CycleContext) -> ApprovalResolved:
        return ApprovalResolved(
            self.approval_disposition,
            context.approval_id,
            context.selected_candidate_id,
            context.candidate_set_id,
            context.intention_id,
            context.intention_version,
            context.approver_id,
            "approval-evidence-1"
            if self.approval_disposition == ApprovalDisposition.APPROVED
            else "",
            "Approval record resolved.",
        )

    def revalidate_plan(self, context: CycleContext) -> PlanRevalidation:
        return PlanRevalidation(
            self.revalidation, "Plan revalidated against current world and authority."
        )

    def execute_authorized_candidate(self, context: CycleContext):
        from supply_chain_agent.runtime.contracts import AuthorizedExecution

        self.execution_calls += 1
        return AuthorizedExecution(
            self.execution_disposition,
            "operation-1",
            "execution-result-1",
            "Dispatcher returned an execution receipt.",
        )

    def observe_and_reconcile(self, context: CycleContext) -> ExternalObservation:
        self.observation_calls += 1
        return ExternalObservation(
            self.observation_disposition,
            "observation-1",
            "evidence-set-observed-1",
            "Observation reconciled against the simulator.",
        )

    def update_working_memory_from_observation(
        self, context: CycleContext, observation: ExternalObservation
    ) -> WorkingMemoryUpdated:
        disposition = (
            self.memory_update_dispositions.pop(0)
            if len(self.memory_update_dispositions) > 1
            else self.memory_update_dispositions[0]
        )
        return WorkingMemoryUpdated(
            disposition,
            "wm-1" if disposition == WorkingMemoryUpdateDisposition.UPDATED else "",
            2 if disposition == WorkingMemoryUpdateDisposition.UPDATED else 0,
            "Observation projection applied."
            if disposition == WorkingMemoryUpdateDisposition.UPDATED
            else "Optimistic version conflict.",
        )

    def update_working_memory_from_stored_observation(
        self, context: CycleContext
    ) -> WorkingMemoryUpdated:
        self.stored_observation_update_calls += 1
        return WorkingMemoryUpdated(
            self.retry_update_disposition,
            "wm-1"
            if self.retry_update_disposition == WorkingMemoryUpdateDisposition.UPDATED
            else "",
            3 if self.retry_update_disposition == WorkingMemoryUpdateDisposition.UPDATED else 0,
            "Stored observation projection applied.",
        )

    def record_outcome_episode(self, context: CycleContext) -> EpisodeRecorded:
        self.episode_calls += 1
        return EpisodeRecorded("episode-unverified-1")

    def record_escalation(self, context: CycleContext, reason: str) -> None:
        self.escalations.append(reason)


def _initial_state() -> dict[str, object]:
    state = initial_cycle_state(
        request_id="REQ-09",
        execution_id="exec-1",
        memory_scope_id="tenant-a",
        request="Resolve the delayed supply-chain order.",
    )
    state.update(
        {
            "intention_id": "intention-1",
            "intention_version": 1,
            "planning_method_id": "planner-cot",
            "planning_candidate_plan_reference": "method-plan-1",
            "intention_objective_fingerprint": OBJECTIVE_FINGERPRINT,
        }
    )
    return state


def _invoke_to_interrupt(graph, state: dict[str, object], thread_id: str):
    result = graph.invoke(state, {"configurable": {"thread_id": thread_id}})
    assert "__interrupt__" in result
    return result


def test_read_only_cycle_runs_through_retrieval_planning_and_observation() -> None:
    operations = FakeOperations()
    graph = build_cognitive_cycle_graph(operations)

    result = graph.invoke(_initial_state(), {"configurable": {"thread_id": "m4-read-only"}})

    assert result["decision_status"] == "COMPLETED"
    assert result["uncertainty_assessment_version"] == 3
    assert operations.execution_calls == 1
    assert operations.observation_calls == 1
    assert operations.episode_calls == 1
    assert not operations.escalations


def test_state_changing_candidate_pauses_before_execution_and_resumes_after_bound_approval() -> (
    None
):
    operations = FakeOperations()
    operations.authorization = AuthorizationDisposition.REQUIRES_APPROVAL
    operations.state_changing = True
    graph = build_cognitive_cycle_graph(operations)
    thread_id = "m4-approved-effect"

    _invoke_to_interrupt(graph, _initial_state(), thread_id)

    assert operations.execution_calls == 0
    completed = resume_cycle(
        graph,
        thread_id,
        {"response_reference": "approval-response-1", "authenticated_approver_id": "operator-7"},
    )

    assert completed["decision_status"] == "COMPLETED"
    assert operations.execution_calls == 1


def test_denied_approval_never_reaches_action_dispatch() -> None:
    operations = FakeOperations()
    operations.authorization = AuthorizationDisposition.REQUIRES_APPROVAL
    operations.state_changing = True
    operations.approval_disposition = ApprovalDisposition.DENIED
    graph = build_cognitive_cycle_graph(operations)
    thread_id = "m4-denied-effect"

    _invoke_to_interrupt(graph, _initial_state(), thread_id)
    completed = resume_cycle(
        graph,
        thread_id,
        {"response_reference": "approval-response-2", "authenticated_approver_id": "operator-7"},
    )

    assert completed["decision_status"] == "ESCALATED"
    assert operations.execution_calls == 0


def test_unknown_external_outcome_is_observed_and_never_blindly_reexecuted() -> None:
    operations = FakeOperations()
    operations.execution_disposition = ExecutionDisposition.UNKNOWN_OUTCOME
    operations.observation_disposition = ObservationDisposition.NOT_VERIFIED
    graph = build_cognitive_cycle_graph(operations)

    result = graph.invoke(_initial_state(), {"configurable": {"thread_id": "m4-unknown-outcome"}})

    assert result["decision_status"] == "ESCALATED"
    assert operations.execution_calls == 1
    assert operations.observation_calls == 1


def test_working_memory_conflict_retries_persisted_observation_without_reexecution() -> None:
    operations = FakeOperations()
    operations.memory_update_dispositions = [
        WorkingMemoryUpdateDisposition.CONFLICT,
        WorkingMemoryUpdateDisposition.UPDATED,
    ]
    graph = build_cognitive_cycle_graph(operations)

    result = graph.invoke(_initial_state(), {"configurable": {"thread_id": "m4-memory-conflict"}})

    assert result["decision_status"] == "COMPLETED"
    assert operations.execution_calls == 1
    assert operations.observation_calls == 1
    assert operations.stored_observation_update_calls == 1


def test_b2_child_does_not_receive_parent_objective_or_planning_method() -> None:
    operations = FakeOperations()
    operations.evaluations = [EvaluationDisposition.NO_FEASIBLE_CANDIDATE]
    operations.impasse_disposition = ImpasseDisposition.UNRESOLVED
    graph = build_cognitive_cycle_graph(operations)

    result = graph.invoke(_initial_state(), {"configurable": {"thread_id": "m4-b2-boundary"}})

    assert result["decision_status"] == "ESCALATED"
    assert operations.child_contexts
    for child_context in operations.child_contexts:
        assert child_context.request == "B2 child investigation"
        assert child_context.intention_objective_fingerprint == ""
        assert child_context.planning_method_id == ""


def test_host_clarification_is_required_and_recorded_before_reinterpretation() -> None:
    operations = FakeOperations()
    operations.needs_clarification = True
    graph = build_cognitive_cycle_graph(operations)
    thread_id = "m4-clarification"

    _invoke_to_interrupt(graph, _initial_state(), thread_id)
    completed = resume_cycle(
        graph,
        thread_id,
        {
            "clarification_text": "Deliver the order to the North distribution centre.",
            "response_reference": "clarification-response-1",
        },
    )

    assert completed["decision_status"] == "COMPLETED"
    assert operations.clarifications == ["Deliver the order to the North distribution centre."]


def test_b6_downshift_is_cumulative_and_sent_back_through_planner_operation() -> None:
    operations = FakeOperations()
    operations.meta_actions = [MetaControlAction.REDUCE_COMPUTATION, MetaControlAction.CONTINUE]
    graph = build_cognitive_cycle_graph(operations)

    result = graph.invoke(_initial_state(), {"configurable": {"thread_id": "m4-b6-downshift"}})

    assert result["decision_status"] == "COMPLETED"
    assert result["planner_budget_scale_percent"] == 50
    assert operations.proposal_calls == 2


def test_approval_must_match_authenticated_approver_identity() -> None:
    operations = FakeOperations()
    operations.authorization = AuthorizationDisposition.REQUIRES_APPROVAL
    operations.state_changing = True
    original_resolve = operations.resolve_approval

    def mismatched_approver(context: CycleContext) -> ApprovalResolved:
        result = original_resolve(context)
        return replace(result, approver_id="different-operator")

    operations.resolve_approval = mismatched_approver  # type: ignore[method-assign]
    graph = build_cognitive_cycle_graph(operations)
    thread_id = "m4-approval-identity"
    _invoke_to_interrupt(graph, _initial_state(), thread_id)

    with pytest.raises(PermissionError, match="authenticated host actor"):
        resume_cycle(
            graph,
            thread_id,
            {
                "response_reference": "approval-response-3",
                "authenticated_approver_id": "operator-7",
            },
        )

    assert operations.execution_calls == 0


def test_model_or_adapter_cannot_mark_a_state_changing_candidate_approval_free() -> None:
    operations = FakeOperations()
    operations.authorization = AuthorizationDisposition.NO_APPROVAL_REQUIRED
    operations.state_changing = True
    graph = build_cognitive_cycle_graph(operations)

    with pytest.raises(PermissionError, match="cannot bypass explicit approval"):
        graph.invoke(_initial_state(), {"configurable": {"thread_id": "m4-no-approval-bypass"}})

    assert operations.execution_calls == 0


def test_external_evidence_interrupt_resumes_with_host_issued_reference() -> None:
    operations = FakeOperations()
    operations.needs_external_evidence_once = True
    graph = build_cognitive_cycle_graph(operations)
    thread_id = "m4-external-evidence"

    _invoke_to_interrupt(graph, _initial_state(), thread_id)

    assert operations.retrieval_calls == 1
    completed = resume_cycle(
        graph,
        thread_id,
        {"response_reference": "evidence-response-1"},
    )

    assert completed["decision_status"] == "COMPLETED"
    assert operations.retrieval_calls == 2


def test_human_control_interrupt_resumes_with_authenticated_actor() -> None:
    operations = FakeOperations()
    operations.meta_actions = [
        MetaControlAction.INTERRUPT_FOR_HUMAN,
        MetaControlAction.CONTINUE,
    ]
    graph = build_cognitive_cycle_graph(operations)
    thread_id = "m4-human-control"

    _invoke_to_interrupt(graph, _initial_state(), thread_id)

    assert operations.execution_calls == 0
    completed = resume_cycle(
        graph,
        thread_id,
        {
            "response_reference": "human-control-response-1",
            "authenticated_actor_id": "operator-7",
        },
    )

    assert completed["decision_status"] == "COMPLETED"
    assert operations.execution_calls == 1


def test_resolved_b2_child_return_reloads_parent_context_before_planning_resumes() -> None:
    operations = FakeOperations()
    operations.evaluations = [
        EvaluationDisposition.NO_FEASIBLE_CANDIDATE,
        EvaluationDisposition.SELECTED,
    ]
    operations.impasse_disposition = ImpasseDisposition.RESOLVED
    graph = build_cognitive_cycle_graph(operations)

    result = graph.invoke(
        _initial_state(),
        {"configurable": {"thread_id": "m4-b2-resolved-parent-return"}},
    )

    assert result["decision_status"] == "COMPLETED"
    assert result["impasse_case_id"] == "impasse-1"
    assert result["impasse_investigation_reference"] == "investigation-1"
    assert operations.proposal_calls == 2
    assert operations.child_contexts
    assert all(not context.intention_objective_fingerprint for context in operations.child_contexts)


def test_b4_method_change_discards_old_planner_session_and_preserves_objective() -> None:
    operations = FakeOperations()
    operations.change_method_on_governance = True
    graph = build_cognitive_cycle_graph(operations)

    result = graph.invoke(
        _initial_state(),
        {"configurable": {"thread_id": "m4-b4-method-change"}},
    )

    assert result["decision_status"] == "COMPLETED"
    assert result["planning_method_id"] == "planner-tot"
    assert result["planning_candidate_plan_reference"] == "method-plan-tot"
    assert result["intention_objective_fingerprint"] == OBJECTIVE_FINGERPRINT
    assert len(operations.loaded_contexts) >= 2
    reloaded = operations.loaded_contexts[1]
    assert reloaded.planner_session_id == ""
    assert reloaded.intention_objective_fingerprint == OBJECTIVE_FINGERPRINT
