"""Full-graph REQ-09 walkthrough: approval, one simulated write, lost ACK, reconciliation.

This is an executable educational host adapter, not a live ERP/WMS integration. It uses
real domain/simulator, action-dispatch, working-memory and episodic-memory components. The
LangGraph graph supplies interruption/checkpoint sequencing; the simulated host supplies
an explicit authenticated approval response and an authoritative world observation.
"""

from __future__ import annotations

import argparse
import json
import os
from dataclasses import asdict, dataclass
from datetime import timedelta
from pathlib import Path

from ..actions.contracts import (
    ActionContext,
    ActionPrincipal,
    Capability,
    CapabilityGrant,
)
from ..actions.dispatcher import ActionDispatcher, ActionRegistry, InMemoryActionExecutionLedger
from ..actions.external import (
    ApplySimulationCommandHandler,
    ApplySimulationCommandInput,
    InMemorySimulationWorld,
)
from ..domain.common import Quantity, UnitOfMeasure
from ..domain.identifiers import ReservationId
from ..evaluation.fixtures import LINE, LOT, NOW, ORDER, build_reference_world
from ..memory.common import (
    EntityReference,
    EvidenceReference,
    MemoryScopeId,
    Provenance,
    ProvenanceSource,
)
from ..memory.episodic import (
    EpisodeEvent,
    EpisodeOutcome,
    EpisodeStatus,
    EpisodicMemoryService,
    InMemoryEpisodeRepository,
)
from ..memory.working import (
    InMemoryWorkingMemoryRepository,
    MemoryText,
    WorkingMemoryService,
)
from ..runtime.contracts import (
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
    PlanningPrepared,
    PlanRevalidation,
    RevalidationDisposition,
    UncertaintyReference,
    WorkingMemoryUpdated,
    WorkingMemoryUpdateDisposition,
    WorkspaceDisposition,
    WorkspacePrepared,
)
from ..simulator.commands import ReserveInventory
from .composition import FullApplicationServices, build_full_cognitive_cycle_graph

DEMO_THREAD_ID = "req09-lost-ack-demo-thread"
DEMO_OPERATOR_ID = "demo-operator-verified-by-host"
DEMO_APPROVAL_RESPONSE = "host-approval-response-req09"
DEMO_APPROVAL_ID = "approval-req09-reserve-inventory"
DEMO_CANDIDATE_ID = "candidate-req09-reserve-inventory"
DEMO_CANDIDATE_SET_ID = "candidate-set-req09"
DEMO_INTENTION_ID = "intention-req09"
DEMO_OBJECTIVE_FINGERPRINT = "a" * 64
DEMO_RESERVATION_ID = ReservationId("RSV-REQ09-01")
DEMO_AS_OF = NOW + timedelta(minutes=1)


def _quantity(value: str) -> Quantity:
    return Quantity.of(value, UnitOfMeasure.EACH)


@dataclass(frozen=True, slots=True)
class Req09DemoResult:
    decision_status: str
    paused_before_approval: bool
    effects_before_approval: int
    final_world_version: int
    active_reservation_count: int
    dispatch_attempts: int
    applied_effects: int
    observation_disposition: str
    episode_id: str
    episode_status: str
    graph_events: tuple[str, ...]
    action_id: str
    idempotency_key: str
    operation_id: str
    result_reference: str
    approval_id: str
    approver_id: str
    candidate_id: str
    candidate_set_id: str
    intention_id: str
    intention_version: int
    episode_is_trusted: bool


class _Req09DemoOperations:
    """Deterministic operations adapter; domain mutation still uses ActionDispatcher."""

    def __init__(self) -> None:
        self.world = InMemorySimulationWorld(build_reference_world())
        self.reservation_command = ReserveInventory(
            "REQ-09-reserve-five-units",
            DEMO_RESERVATION_ID,
            ORDER,
            LINE,
            LOT,
            _quantity("5"),
            DEMO_AS_OF + timedelta(minutes=2),
        )
        self.action_input = ApplySimulationCommandInput(0, self.reservation_command)
        self.handler = ApplySimulationCommandHandler(self.world)
        resources = self.handler.resources(self.action_input)
        principal = ActionPrincipal(
            "req09-demo-simulation-service",
            frozenset({CapabilityGrant.scoped(Capability.SUPPLY_CHAIN_SIMULATE, resources)}),
        )
        self.action_context = ActionContext(
            "req09-execution-001",
            "req09-correlation-001",
            principal,
            DEMO_AS_OF + timedelta(minutes=2),
            "req09-reserve-idempotency-key",
        )
        self.registry = ActionRegistry().register(self.handler)
        self.ledger = InMemoryActionExecutionLedger()
        self.dispatcher = ActionDispatcher(
            self.registry,
            self.ledger,
            clock=lambda: DEMO_AS_OF + timedelta(minutes=3),
        )
        self.dispatch_attempts = 0
        self.applied_effects = 0
        self.uncertainty_version = 0
        self.escalations: list[str] = []
        self.observation_disposition = ""
        self.last_operation_id = ""
        self.last_result_reference = ""
        self.last_episode_id = ""

        scope = MemoryScopeId("req09-demo-scope")
        self.working_repository = InMemoryWorkingMemoryRepository()
        self.working = WorkingMemoryService(self.working_repository, timedelta(hours=2))
        self.working_snapshot = self.working.open(scope, DEMO_AS_OF)
        self.episode_repository = InMemoryEpisodeRepository()
        self.episodes = EpisodicMemoryService(self.episode_repository, timedelta(days=30))
        self.scope = scope

    def interpret(self, context: CycleContext) -> InterpretationResult:
        return InterpretationResult(
            InterpretationOutcome.READY,
            "reserve five fulfillment units from the authorized primary inventory lot",
            "REQ-09 is a specific simulated inventory reservation request.",
        )

    def record_clarification(self, context: CycleContext) -> None:
        raise RuntimeError("REQ-09 demonstration does not request clarification")

    def load_context(self, context: CycleContext) -> ContextLoaded:
        snapshot = self.working.load(self.working_snapshot.id)
        return ContextLoaded(
            snapshot.id,
            snapshot.version,
            DEMO_INTENTION_ID,
            1,
            "COT_SEQUENTIAL",
            "planner-result-req09",
            DEMO_OBJECTIVE_FINGERPRINT,
        )

    def assess_uncertainty(self, context: CycleContext, trigger_id: str) -> UncertaintyReference:
        self.uncertainty_version += 1
        return UncertaintyReference(
            "req09-uncertainty-series",
            self.uncertainty_version,
            context.execution_id,
            context.memory_scope_id,
        )

    def retrieve_evidence(self, context: CycleContext) -> EvidenceRetrieved:
        return EvidenceRetrieved(
            EvidenceDisposition.READY,
            "evidence-set-req09-v1",
            0.10,
            "Simulator snapshot confirms the primary lot is available and quality-cleared.",
            self.working_snapshot.id,
            self.working.load(self.working_snapshot.id).version,
        )

    def accept_external_evidence(self, context: CycleContext) -> EvidenceAccepted:
        return EvidenceAccepted(
            EvidenceAcceptance.REJECTED, "", "No external evidence is used in this demo."
        )

    def prepare_workspace(self, context: CycleContext) -> WorkspacePrepared:
        return WorkspacePrepared(
            WorkspaceDisposition.ADMITTED, "workspace-req09-v1", "One scoped candidate admitted."
        )

    def propose_candidates(self, context: CycleContext) -> PlanningPrepared:
        return PlanningPrepared(
            "COT_SEQUENTIAL",
            "planner-session-req09-v1",
            DEMO_CANDIDATE_SET_ID,
            1,
            "COMPLETED:one deterministic candidate",
        )

    def evaluate_candidates(self, context: CycleContext) -> CandidateEvaluation:
        return CandidateEvaluation(
            EvaluationDisposition.SELECTED,
            DEMO_CANDIDATE_ID,
            (
                "Five units are available in the current simulator snapshot; "
                "proposal remains non-authoritative."
            ),
        )

    def open_impasse(self, context: CycleContext) -> ImpasseOpened:
        return ImpasseOpened("req09-unused-impasse", "Unexpected REQ-09 impasse")

    def investigate_impasse(self, context: CycleContext) -> ImpasseInvestigated:
        return ImpasseInvestigated(
            "req09-unused-investigation", "No impasse investigation is needed."
        )

    def validate_impasse_return(self, context: CycleContext) -> ImpasseResolved:
        return ImpasseResolved(
            ImpasseDisposition.UNRESOLVED, "", "REQ-09 does not use B2 recovery."
        )

    def govern_intention(self, context: CycleContext) -> IntentionGovernance:
        return IntentionGovernance(
            IntentionAction.CONTINUE,
            DEMO_INTENTION_ID,
            1,
            (
                "Continue the existing reservation objective without changing its "
                "identity or fingerprint."
            ),
            "COT_SEQUENTIAL",
            "planner-result-req09",
            DEMO_OBJECTIVE_FINGERPRINT,
        )

    def govern_meta_control(self, context: CycleContext) -> MetaControlDecision:
        return MetaControlDecision(
            MetaControlAction.CONTINUE, "Compute budget is within bounds.", 0.10
        )

    def resolve_human_control(self, context: CycleContext):
        raise RuntimeError("REQ-09 uses candidate approval, not a human-control interruption")

    def prepare_authorization(self, context: CycleContext) -> AuthorizationPrepared:
        if (
            context.selected_candidate_id != DEMO_CANDIDATE_ID
            or context.candidate_set_id != DEMO_CANDIDATE_SET_ID
        ):
            return AuthorizationPrepared(
                AuthorizationDisposition.DENIED, False, "", "Candidate binding mismatch."
            )
        return AuthorizationPrepared(
            AuthorizationDisposition.REQUIRES_APPROVAL,
            True,
            DEMO_APPROVAL_ID,
            "State-changing simulated reservation requires explicit human approval.",
        )

    def resolve_approval(self, context: CycleContext) -> ApprovalResolved:
        if (
            context.approval_response_id != DEMO_APPROVAL_RESPONSE
            or context.approver_id != DEMO_OPERATOR_ID
        ):
            return ApprovalResolved(
                ApprovalDisposition.INVALID,
                context.approval_id,
                context.selected_candidate_id,
                context.candidate_set_id,
                context.intention_id,
                context.intention_version,
                context.approver_id,
                "",
                (
                    "Host approval response or authenticated actor does not match the "
                    "demonstration contract."
                ),
            )
        return ApprovalResolved(
            ApprovalDisposition.APPROVED,
            DEMO_APPROVAL_ID,
            DEMO_CANDIDATE_ID,
            DEMO_CANDIDATE_SET_ID,
            DEMO_INTENTION_ID,
            1,
            DEMO_OPERATOR_ID,
            "host-approval-evidence-req09",
            (
                "The demo host authenticated the operator and approved this exact "
                "candidate and intention version."
            ),
        )

    def revalidate_plan(self, context: CycleContext) -> PlanRevalidation:
        if (
            context.approval_decision != ApprovalDisposition.APPROVED.value
            or context.approval_id != DEMO_APPROVAL_ID
            or context.selected_candidate_id != DEMO_CANDIDATE_ID
            or self.world.current_snapshot.version != 0
        ):
            return PlanRevalidation(
                RevalidationDisposition.STALE, "Approval, candidate or simulator version is stale."
            )
        return PlanRevalidation(
            RevalidationDisposition.VALID,
            "Exact approval binding and simulator version revalidated.",
        )

    def execute_authorized_candidate(self, context: CycleContext):
        from ..runtime.contracts import AuthorizedExecution

        if self.dispatch_attempts >= 1:
            raise RuntimeError("REQ-09 demo must not dispatch the same authorized candidate twice")
        self.dispatch_attempts += 1
        result = self.dispatcher.dispatch(
            self.handler.descriptor.id,
            self.action_context,
            self.action_input,
        )
        if result.status.value != "SUCCEEDED" or result.receipt is None:
            raise RuntimeError(
                f"simulated authorized action did not succeed: {result.status.value}"
            )
        self.applied_effects += 1
        self.last_operation_id = result.receipt.operation_id
        self.last_result_reference = result.receipt.result_reference or ""
        # The dispatcher committed its receipt and the simulator changed once. Simulate the
        # caller losing that acknowledgement before it reaches the graph. The graph is told
        # UNKNOWN_OUTCOME and must observe/reconcile; it must not dispatch again.
        return AuthorizedExecution(
            ExecutionDisposition.UNKNOWN_OUTCOME,
            result.receipt.operation_id,
            result.receipt.result_reference or "simulated-write-committed",
            "The simulator committed the action, but the client acknowledgement was lost.",
        )

    def observe_and_reconcile(self, context: CycleContext) -> ExternalObservation:
        snapshot = self.world.current_snapshot
        reservation = snapshot.reservations.get(DEMO_RESERVATION_ID)
        if reservation is None or reservation.status.value != "ACTIVE":
            self.observation_disposition = ObservationDisposition.NOT_VERIFIED.value
            return ExternalObservation(
                ObservationDisposition.NOT_VERIFIED,
                "observation-req09-v1",
                "evidence-set-req09-observation-v1",
                (
                    "The authoritative simulator snapshot does not contain the expected "
                    "active reservation."
                ),
            )
        if reservation.fulfillment_quantity != _quantity("5"):
            self.observation_disposition = ObservationDisposition.NOT_VERIFIED.value
            return ExternalObservation(
                ObservationDisposition.NOT_VERIFIED,
                "observation-req09-v1",
                "evidence-set-req09-observation-v1",
                "The observed reservation quantity does not match the approved candidate.",
            )
        self.observation_disposition = ObservationDisposition.OBJECTIVE_SATISFIED.value
        return ExternalObservation(
            ObservationDisposition.OBJECTIVE_SATISFIED,
            "observation-req09-v1",
            "evidence-set-req09-observation-v1",
            (
                "The authoritative simulator snapshot confirms exactly one active "
                "five-unit reservation."
            ),
        )

    def update_working_memory_from_observation(
        self, context: CycleContext, observation: ExternalObservation
    ) -> WorkingMemoryUpdated:
        try:
            current = self.working.load(context.working_memory_id)
            updated = self.working.put(
                current.id,
                current.version,
                "req09:last-observation",
                MemoryText(f"{observation.disposition.value}:{observation.observation_id}"),
                (EvidenceReference("simulator-observation", observation.observation_id),),
                DEMO_AS_OF + timedelta(minutes=4),
            )
            return WorkingMemoryUpdated(
                WorkingMemoryUpdateDisposition.UPDATED,
                updated.id,
                updated.version,
                "Persisted the observation projection to working memory.",
            )
        except Exception as exc:
            return WorkingMemoryUpdated(
                WorkingMemoryUpdateDisposition.FAILED,
                "",
                0,
                f"Working-memory observation projection failed: {type(exc).__name__}",
            )

    def update_working_memory_from_stored_observation(
        self, context: CycleContext
    ) -> WorkingMemoryUpdated:
        return WorkingMemoryUpdated(
            WorkingMemoryUpdateDisposition.FAILED,
            "",
            0,
            "REQ-09 demonstration does not expect a memory projection conflict.",
        )

    def record_outcome_episode(self, context: CycleContext) -> EpisodeRecorded:
        completed = DEMO_AS_OF + timedelta(minutes=4)
        recorded = completed + timedelta(seconds=1)
        evidence = (
            EvidenceReference("action-receipt", self.last_operation_id),
            EvidenceReference("simulator-observation", "observation-req09-v1"),
        )
        episode = self.episodes.record_idempotent(
            self.scope,
            "REQ-09 simulated reservation with lost acknowledgement",
            (
                "A five-unit reservation was applied once, its acknowledgement was "
                "lost, and the simulator snapshot verified the resulting "
                "reservation."
            ),
            EpisodeOutcome.SUCCESS,
            DEMO_AS_OF,
            completed,
            recorded,
            (
                EntityReference("customer-order", str(ORDER)),
                EntityReference("inventory-lot", str(LOT)),
            ),
            (
                EpisodeEvent(
                    "ACTION_APPLIED",
                    "The simulator accepted one reservation command.",
                    DEMO_AS_OF + timedelta(minutes=3),
                    evidence[:1],
                ),
                EpisodeEvent(
                    "ACKNOWLEDGEMENT_LOST",
                    "The client did not receive the successful dispatch response.",
                    DEMO_AS_OF + timedelta(minutes=3, seconds=1),
                    (),
                ),
                EpisodeEvent(
                    "OUTCOME_RECONCILED",
                    "The authoritative snapshot confirmed one active reservation.",
                    completed,
                    evidence[1:],
                ),
            ),
            evidence,
            Provenance(
                ProvenanceSource.SIMULATOR,
                "req09-demo-simulator",
                completed,
                recorded,
                str(self.world.current_snapshot.version),
            ),
            idempotency_key=f"{context.execution_id}:outcome-episode",
        )
        self.last_episode_id = episode.id
        # The episode is deliberately still RECORDED/UNVERIFIED. A host reviewer is not
        # simulated by this happy-path walkthrough.
        return EpisodeRecorded(episode.id)

    def record_escalation(self, context: CycleContext, reason: str) -> None:
        self.escalations.append(reason)


def run_req09_full_graph_demo(
    *, checkpointer=None, thread_id: str = DEMO_THREAD_ID
) -> Req09DemoResult:
    """Execute REQ-09 through approval and lost-ack reconciliation.

    A caller may inject a PostgreSQL checkpointer for integration testing. The default
    graph builder uses its documented in-memory saver for the local deterministic demo.
    """
    if not isinstance(thread_id, str) or not thread_id.strip():
        raise ValueError("thread_id cannot be blank")
    from ..runtime.graph import resume_cycle
    from ..runtime.state import initial_cycle_state

    operations = _Req09DemoOperations()
    decision_services = _DemoDecisionServices(operations)
    lifecycle_services = _DemoLifecycleServices(operations, decision_services)
    graph, _ = build_full_cognitive_cycle_graph(
        FullApplicationServices(decision_services, lifecycle_services),
        checkpointer=checkpointer,
    )
    state = initial_cycle_state(
        request_id="REQ-09",
        execution_id="req09-execution-001",
        memory_scope_id=operations.scope.value,
        request="Reserve five fulfillment units from the primary inventory lot for order SO-100.",
    )
    state.update(
        {
            "intention_id": DEMO_INTENTION_ID,
            "intention_version": 1,
            "planning_method_id": "COT_SEQUENTIAL",
            "planning_candidate_plan_reference": "planner-result-req09",
            "intention_objective_fingerprint": DEMO_OBJECTIVE_FINGERPRINT,
        }
    )
    paused = graph.invoke(state, {"configurable": {"thread_id": thread_id}})
    interrupts = paused.get("__interrupt__", ())
    if (
        not interrupts
        or operations.dispatch_attempts != 0
        or operations.world.current_snapshot.version != 0
    ):
        raise RuntimeError("REQ-09 did not pause before any simulated effect")
    completed = resume_cycle(
        graph,
        thread_id,
        {
            "response_reference": DEMO_APPROVAL_RESPONSE,
            "authenticated_approver_id": DEMO_OPERATOR_ID,
        },
    )
    reservation = operations.world.current_snapshot.reservations.get(DEMO_RESERVATION_ID)
    active_count = sum(
        1
        for item in operations.world.current_snapshot.reservations.values()
        if item.status.value == "ACTIVE" and item.id == DEMO_RESERVATION_ID
    )
    episode = operations.episodes.load(operations.last_episode_id)
    result = Req09DemoResult(
        decision_status=str(completed.get("decision_status", "")),
        paused_before_approval=True,
        effects_before_approval=0,
        final_world_version=operations.world.current_snapshot.version,
        active_reservation_count=active_count if reservation else 0,
        dispatch_attempts=operations.dispatch_attempts,
        applied_effects=operations.applied_effects,
        observation_disposition=operations.observation_disposition,
        episode_id=episode.id,
        episode_status=episode.status.value,
        graph_events=tuple(completed.get("events", ())),
        action_id=self_action_id(operations),
        idempotency_key=operations.action_context.idempotency_key,
        operation_id=operations.last_operation_id,
        result_reference=operations.last_result_reference,
        approval_id=DEMO_APPROVAL_ID,
        approver_id=DEMO_OPERATOR_ID,
        candidate_id=DEMO_CANDIDATE_ID,
        candidate_set_id=DEMO_CANDIDATE_SET_ID,
        intention_id=DEMO_INTENTION_ID,
        intention_version=1,
        episode_is_trusted=episode.status != EpisodeStatus.RECORDED,
    )
    if result.decision_status != "COMPLETED":
        raise RuntimeError(f"REQ-09 graph did not complete: {result.decision_status}")
    if result.final_world_version != 1 or result.active_reservation_count != 1:
        raise RuntimeError("REQ-09 did not produce exactly one committed reservation")
    if result.dispatch_attempts != 1 or result.applied_effects != 1:
        raise RuntimeError("REQ-09 duplicated or omitted the simulated effect")
    if result.observation_disposition != ObservationDisposition.OBJECTIVE_SATISFIED.value:
        raise RuntimeError(
            "REQ-09 lost acknowledgement was not reconciled against the authoritative snapshot"
        )
    if result.episode_status != EpisodeStatus.RECORDED.value:
        raise RuntimeError(
            "REQ-09 must leave its outcome episode unverified pending independent review"
        )
    return result


class _DemoDecisionServices:
    def __init__(self, operations: _Req09DemoOperations) -> None:
        self.resource_budget_guard = object()
        self._operations = operations

    def retrieve_evidence(self, context: CycleContext) -> EvidenceRetrieved:
        return self._operations.retrieve_evidence(context)

    def prepare_workspace(self, context: CycleContext) -> WorkspacePrepared:
        return self._operations.prepare_workspace(context)

    def propose_candidates(self, context: CycleContext) -> PlanningPrepared:
        return self._operations.propose_candidates(context)

    def evaluate_candidates(self, context: CycleContext) -> CandidateEvaluation:
        return self._operations.evaluate_candidates(context)


class _DemoLifecycleServices:
    def __init__(
        self, operations: _Req09DemoOperations, decision_services: _DemoDecisionServices
    ) -> None:
        self.decision_services = decision_services
        self.resource_budget_guard = decision_services.resource_budget_guard
        self._operations = operations

    def __getattr__(self, name: str):
        return getattr(self._operations, name)


def self_action_id(operations: _Req09DemoOperations) -> str:
    """Return the registered action descriptor identity for the evidence record."""
    return operations.handler.descriptor.id


def write_req09_evidence(
    result: Req09DemoResult,
    output: str | Path,
    *,
    source_revision: str,
) -> Path:
    """Write a versioned, explicit-boundary record of the REQ-09 graph walkthrough."""
    if not source_revision.strip():
        raise ValueError("source_revision cannot be blank")
    if result.episode_is_trusted:
        raise ValueError("REQ-09 walkthrough must not promote its own episode to trusted memory")
    if (
        result.decision_status != "COMPLETED"
        or not result.paused_before_approval
        or result.effects_before_approval != 0
        or result.dispatch_attempts != 1
        or result.applied_effects != 1
        or result.final_world_version != 1
        or result.active_reservation_count != 1
        or result.observation_disposition != ObservationDisposition.OBJECTIVE_SATISFIED.value
        or result.episode_status != EpisodeStatus.RECORDED.value
    ):
        raise ValueError(
            "REQ-09 result does not satisfy the walkthrough's required safety invariants"
        )
    target = Path(output)
    target.parent.mkdir(parents=True, exist_ok=True)
    document = {
        "schema": "req09-full-graph-evidence-v1",
        "source_revision": source_revision,
        "scenario_id": "REQ-09",
        "execution_mode": "DETERMINISTIC_HOST_ADAPTER",
        "effect_boundary": "SIMULATED_ONLY",
        "model_calls": 0,
        "production_deployment_claim": False,
        "decision_service_boundary": (
            "The demonstration uses deterministic decision-service fixtures. It exercises the real "
            "LangGraph lifecycle, action dispatcher, simulator, working-memory and episodic-memory "
            "components, but does not claim a live LLM-backed decision-service composition."
        ),
        "host_authority_boundary": (
            "The approver identity and approval response are deterministic demonstration values; "
            "a real host must authenticate the actor and enforce its authorization policy."
        ),
        "trust_boundary": {
            "approval_before_effect": True,
            "dispatch_attempts": result.dispatch_attempts,
            "applied_simulated_effects": result.applied_effects,
            "unknown_outcome_reconciled_by_observation": (
                result.observation_disposition == ObservationDisposition.OBJECTIVE_SATISFIED.value
            ),
            "blind_retry_performed": False,
            "episode_status": result.episode_status,
            "episode_trusted": result.episode_is_trusted,
        },
        "result": asdict(result),
        "evidence_limit": (
            "This is one deterministic simulated lifecycle walkthrough. It is "
            "not evidence of live ERP/WMS "
            "integration, production authorization, real supplier/carrier "
            "effects, statistical reliability, "
            "or downstream business fulfillment."
        ),
    }
    target.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the deterministic REQ-09 full-graph walkthrough"
    )
    parser.add_argument("--output", type=Path, default=Path("build/req09-full-graph.json"))
    parser.add_argument(
        "--source-revision", default=os.environ.get("GITHUB_SHA", "UNPINNED_WORKTREE")
    )
    args = parser.parse_args(argv)
    result = run_req09_full_graph_demo()
    evidence_path = write_req09_evidence(result, args.output, source_revision=args.source_revision)
    print(
        "REQ-09 full-graph demonstration completed: "
        f"status={result.decision_status}; paused_before_approval={result.paused_before_approval}; "
        f"world_version={result.final_world_version}; "
        f"dispatch_attempts={result.dispatch_attempts}; "
        f"applied_effects={result.applied_effects}; observation={result.observation_disposition}; "
        f"episode_status={result.episode_status}; evidence={evidence_path}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
