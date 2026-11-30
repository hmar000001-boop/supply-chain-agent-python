"""Complete M6 graph-facing composition of decision and lifecycle services.

The graph remains an orchestration controller. Decision services own retrieval,
workspace admission and planning; lifecycle services own memory/mechanism lifecycle,
authority, action dispatch and observations. Both service bundles must use the exact
same resource-budget guard instance so B6 and planning cannot account against split ledgers.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Protocol

from ..runtime.contracts import (
    AuthorizedExecution,
    CandidateEvaluation,
    ContextLoaded,
    CycleContext,
    EpisodeRecorded,
    EvidenceAccepted,
    EvidenceRetrieved,
    ExternalObservation,
    HumanControlResolution,
    ImpasseInvestigated,
    ImpasseOpened,
    ImpasseResolved,
    IntentionGovernance,
    InterpretationResult,
    MetaControlDecision,
    PlanningPrepared,
    PlanRevalidation,
    UncertaintyReference,
    WorkingMemoryUpdated,
    WorkspacePrepared,
)


class CognitiveCycleDecisionServices(Protocol):
    """Decision-side services: retrieval, workspace admission and planning."""

    resource_budget_guard: object

    def retrieve_evidence(self, context: CycleContext) -> EvidenceRetrieved: ...
    def prepare_workspace(self, context: CycleContext) -> WorkspacePrepared: ...
    def propose_candidates(self, context: CycleContext) -> PlanningPrepared: ...
    def evaluate_candidates(self, context: CycleContext) -> CandidateEvaluation: ...


class CognitiveCycleLifecycleServices(Protocol):
    """Lifecycle-side services; their ``decision_services`` must be the shared instance."""

    decision_services: CognitiveCycleDecisionServices
    resource_budget_guard: object

    def interpret(self, context: CycleContext) -> InterpretationResult: ...
    def record_clarification(self, context: CycleContext) -> None: ...
    def load_context(self, context: CycleContext) -> ContextLoaded: ...
    def assess_uncertainty(
        self, context: CycleContext, trigger_id: str
    ) -> UncertaintyReference: ...
    def accept_external_evidence(self, context: CycleContext) -> EvidenceAccepted: ...
    def open_impasse(self, context: CycleContext) -> ImpasseOpened: ...
    def investigate_impasse(self, context: CycleContext) -> ImpasseInvestigated: ...
    def validate_impasse_return(self, context: CycleContext) -> ImpasseResolved: ...
    def govern_intention(self, context: CycleContext) -> IntentionGovernance: ...
    def govern_meta_control(self, context: CycleContext) -> MetaControlDecision: ...
    def resolve_human_control(self, context: CycleContext) -> HumanControlResolution: ...
    def prepare_authorization(self, context: CycleContext) -> Any: ...
    def resolve_approval(self, context: CycleContext) -> Any: ...
    def revalidate_plan(self, context: CycleContext) -> PlanRevalidation: ...
    def execute_authorized_candidate(self, context: CycleContext) -> AuthorizedExecution: ...
    def observe_and_reconcile(self, context: CycleContext) -> ExternalObservation: ...
    def update_working_memory_from_observation(
        self, context: CycleContext, observation: ExternalObservation
    ) -> WorkingMemoryUpdated: ...
    def update_working_memory_from_stored_observation(
        self, context: CycleContext
    ) -> WorkingMemoryUpdated: ...
    def record_outcome_episode(self, context: CycleContext) -> EpisodeRecorded: ...
    def record_escalation(self, context: CycleContext, reason: str) -> None: ...


class CognitiveCycleServiceOperations:
    """Complete operations adapter used by the LangGraph cognitive-cycle graph.

    There is intentionally no catch-all host operations object. Only explicitly typed
    decision and lifecycle bundles can be composed. Identity checks prevent accidental
    construction with two independent planners/budget guards.
    """

    def __init__(
        self,
        decision_services: CognitiveCycleDecisionServices,
        lifecycle_services: CognitiveCycleLifecycleServices,
    ) -> None:
        if decision_services is None or lifecycle_services is None:
            raise TypeError("decision and lifecycle services are required")
        if lifecycle_services.decision_services is not decision_services:
            raise ValueError(
                "decision and lifecycle composition must share the exact decision-service instance"
            )
        shared_guard = getattr(decision_services, "resource_budget_guard", None)
        if shared_guard is None or lifecycle_services.resource_budget_guard is not shared_guard:
            raise ValueError(
                (
                    "Decision and lifecycle services must share the same non-null "
                    "resource-budget guard instance"
                )
            )
        self.decision_services = decision_services
        self.lifecycle_services = lifecycle_services
        self.resource_budget_guard = shared_guard

    # Decision operations are deliberately delegated to the single decision bundle.
    def retrieve_evidence(self, context: CycleContext) -> EvidenceRetrieved:
        return self.decision_services.retrieve_evidence(context)

    def prepare_workspace(self, context: CycleContext) -> WorkspacePrepared:
        return self.decision_services.prepare_workspace(context)

    def propose_candidates(self, context: CycleContext) -> PlanningPrepared:
        return self.decision_services.propose_candidates(context)

    def evaluate_candidates(self, context: CycleContext) -> CandidateEvaluation:
        return self.decision_services.evaluate_candidates(context)

    # Remaining operations belong to the lifecycle bundle.
    def interpret(self, context: CycleContext) -> InterpretationResult:
        return self.lifecycle_services.interpret(context)

    def record_clarification(self, context: CycleContext) -> None:
        self.lifecycle_services.record_clarification(context)

    def load_context(self, context: CycleContext) -> ContextLoaded:
        return self.lifecycle_services.load_context(context)

    def assess_uncertainty(self, context: CycleContext, trigger_id: str) -> UncertaintyReference:
        return self.lifecycle_services.assess_uncertainty(context, trigger_id)

    def accept_external_evidence(self, context: CycleContext) -> EvidenceAccepted:
        return self.lifecycle_services.accept_external_evidence(context)

    def open_impasse(self, context: CycleContext) -> ImpasseOpened:
        return self.lifecycle_services.open_impasse(context)

    def investigate_impasse(self, context: CycleContext) -> ImpasseInvestigated:
        return self.lifecycle_services.investigate_impasse(context)

    def validate_impasse_return(self, context: CycleContext) -> ImpasseResolved:
        return self.lifecycle_services.validate_impasse_return(context)

    def govern_intention(self, context: CycleContext) -> IntentionGovernance:
        return self.lifecycle_services.govern_intention(context)

    def govern_meta_control(self, context: CycleContext) -> MetaControlDecision:
        return self.lifecycle_services.govern_meta_control(context)

    def resolve_human_control(self, context: CycleContext) -> HumanControlResolution:
        return self.lifecycle_services.resolve_human_control(context)

    def prepare_authorization(self, context: CycleContext):
        return self.lifecycle_services.prepare_authorization(context)

    def resolve_approval(self, context: CycleContext):
        return self.lifecycle_services.resolve_approval(context)

    def revalidate_plan(self, context: CycleContext) -> PlanRevalidation:
        return self.lifecycle_services.revalidate_plan(context)

    def execute_authorized_candidate(self, context: CycleContext) -> AuthorizedExecution:
        return self.lifecycle_services.execute_authorized_candidate(context)

    def observe_and_reconcile(self, context: CycleContext) -> ExternalObservation:
        return self.lifecycle_services.observe_and_reconcile(context)

    def update_working_memory_from_observation(
        self, context: CycleContext, observation: ExternalObservation
    ) -> WorkingMemoryUpdated:
        return self.lifecycle_services.update_working_memory_from_observation(context, observation)

    def update_working_memory_from_stored_observation(
        self, context: CycleContext
    ) -> WorkingMemoryUpdated:
        return self.lifecycle_services.update_working_memory_from_stored_observation(context)

    def record_outcome_episode(self, context: CycleContext) -> EpisodeRecorded:
        return self.lifecycle_services.record_outcome_episode(context)

    def record_escalation(self, context: CycleContext, reason: str) -> None:
        self.lifecycle_services.record_escalation(context, reason)


@dataclass(frozen=True, slots=True)
class FullApplicationServices:
    decision_services: CognitiveCycleDecisionServices
    lifecycle_services: CognitiveCycleLifecycleServices

    def operations(self) -> CognitiveCycleServiceOperations:
        return CognitiveCycleServiceOperations(self.decision_services, self.lifecycle_services)


@dataclass(slots=True)
class PostgresCognitiveCycleApplication:
    """Live graph plus its persistence resources; valid only inside its context manager."""

    graph: Any
    operations: CognitiveCycleServiceOperations
    persistence: Any


def build_full_cognitive_cycle_graph(
    services: FullApplicationServices,
    *,
    checkpointer: Any | None = None,
) -> tuple[Any, CognitiveCycleServiceOperations]:
    """Compile the complete graph from decision and lifecycle services, never a fallback host."""
    from ..runtime.graph import build_cognitive_cycle_graph

    operations = services.operations()
    return build_cognitive_cycle_graph(operations, checkpointer=checkpointer), operations


@contextmanager
def open_postgres_cognitive_cycle_application(
    dsn: str,
    scope_id: Any,
    services_factory,
    *,
    min_pool_size: int = 1,
    max_pool_size: int = 10,
) -> Iterator[PostgresCognitiveCycleApplication]:
    """Open scope-bound repositories and a PostgreSQL LangGraph checkpointer.

    ``services_factory(persistence)`` must construct the real decision/lifecycle services,
    trusted host domain/authority ports and one shared durable budget guard using the
    repositories supplied. No model identity, approvals or business authority are fabricated.
    Both database contexts remain open for the full graph invoke/resume lifetime.
    """
    from ..persistence.composition import (
        open_postgres_persistence,
        postgres_langgraph_checkpointer,
    )

    with open_postgres_persistence(
        dsn, scope_id, min_size=min_pool_size, max_size=max_pool_size
    ) as persistence:
        services = services_factory(persistence)
        if not isinstance(services, FullApplicationServices):
            raise TypeError("services_factory must return FullApplicationServices")
        operations = services.operations()
        with postgres_langgraph_checkpointer(dsn) as checkpointer:
            from ..runtime.graph import build_cognitive_cycle_graph

            graph = build_cognitive_cycle_graph(operations, checkpointer=checkpointer)
            yield PostgresCognitiveCycleApplication(graph, operations, persistence)
