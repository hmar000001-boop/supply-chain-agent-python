"""End-to-end PostgreSQL tests for durable CoALA, mechanism and runtime records."""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest

from supply_chain_agent.actions.contracts import (
    ActionEffect,
    ActionFailure,
    ActionFailureCode,
    ActionId,
    ActionLedgerKey,
    ActionReceipt,
    Capability,
)
from supply_chain_agent.mechanisms.b1 import (
    B1MemoryCandidateReference,
    B1MemoryFeatureState,
    B1MemoryKind,
)
from supply_chain_agent.mechanisms.b2 import (
    ChildCapability,
    ImpasseResolutionCase,
    ImpasseSeverity,
    ImpasseSignal,
    ImpasseType,
    ParentContextSnapshot,
)
from supply_chain_agent.mechanisms.b2.procedures import (
    RecoveryProcedureArtifact,
    RecoveryProcedureDraft,
    RecoveryProcedureStatus,
    RegisteredRecoveryActionReference,
)
from supply_chain_agent.mechanisms.b3 import (
    ConsumerReceiptStatus,
    DownstreamOutcomeEvidence,
    WorkspaceReceiptEvidence,
)
from supply_chain_agent.mechanisms.b4 import (
    ContinuationCondition,
    ReconsiderationTrigger,
    RecoveryIntentionId,
    RecoveryIntentionService,
    RecoveryMethodReference,
    TransitionKind,
)
from supply_chain_agent.mechanisms.b6 import (
    BudgetReservationRecovery,
    ResourceBudget,
    ResourceBudgetError,
    ResourceUnit,
    ResourceUsage,
    UncertaintyCalibrationService,
    UncertaintyCalibrationTrainer,
    UncertaintyDimension,
)
from supply_chain_agent.mechanisms.common import DownstreamOutcomeSignal
from supply_chain_agent.memory.common import (
    EntityReference,
    EvidenceReference,
    MemoryScopeId,
    Provenance,
    ProvenanceSource,
)
from supply_chain_agent.memory.episodic import (
    EpisodeEvent,
    EpisodeOutcome,
    EpisodeQuery,
    EpisodicMemoryService,
)
from supply_chain_agent.memory.procedural import (
    ProceduralMemoryService,
    ProcedureArtifactReference,
    ProcedureKind,
    ProcedureVersion,
)
from supply_chain_agent.memory.semantic import (
    SemanticFact,
    SemanticFactQuery,
    SemanticMemoryService,
)
from supply_chain_agent.memory.working import MemoryText, WorkingMemoryService
from supply_chain_agent.persistence.composition import open_postgres_persistence
from supply_chain_agent.persistence.migration_runner import PostgresMigrationRunner
from supply_chain_agent.persistence.postgres_runtime import payload_fingerprint
from supply_chain_agent.persistence.records import (
    ApprovalStatus,
    ExecutionArtifactRecord,
    ObservationRecord,
    PersistedApproval,
    PlannerSessionCheckpoint,
    PlannerSessionStatus,
)
from supply_chain_agent.runtime.contracts import ExternalObservation, ObservationDisposition
from tests.support.scenarios import world


NOW = datetime(2026, 2, 10, 10, 0, tzinfo=UTC)
pytestmark = pytest.mark.integration


def _objective():
    scenario = world()
    return scenario.recovery_objectives[next(iter(scenario.recovery_objectives))]


@pytest.fixture()
def postgres_store():
    dsn = os.getenv("POSTGRES_DSN")
    if not dsn:
        pytest.skip("POSTGRES_DSN is not configured")
    scope = MemoryScopeId(f"m5-ci:{uuid.uuid4()}")
    store = open_postgres_persistence(dsn, scope)
    try:
        yield store
    finally:
        store.close()


def _provenance(recorded_at: datetime) -> Provenance:
    return Provenance(
        ProvenanceSource.AUTHORITATIVE_SYSTEM,
        "postgres-integration-source",
        NOW,
        recorded_at,
        "test-v1",
    )


def test_migrations_are_checksummed_idempotent_and_current(postgres_store) -> None:
    assert postgres_store.migrations.supported_version == 5
    result = PostgresMigrationRunner(postgres_store.pool).migrate()
    assert result.applied == 0
    assert result.skipped == 5
    assert PostgresMigrationRunner(postgres_store.pool).verify_current().supported_version == 5


def test_all_four_coala_memory_repositories_survive_adapter_reconstruction(postgres_store) -> None:
    scope = postgres_store.scope_id
    working = WorkingMemoryService(postgres_store.working_memory, timedelta(hours=2))
    snapshot = working.open(scope, NOW)
    snapshot = working.put(
        snapshot.id,
        snapshot.version,
        "supplier.capacity",
        MemoryText("80 each"),
        (),
        NOW + timedelta(minutes=1),
    )

    entity = EntityReference("supplier", "SUP-POSTGRES-1")
    provenance_time = NOW + timedelta(minutes=2)
    evidence = EvidenceReference("source-record", "SRC-POSTGRES-1")
    episodes = EpisodicMemoryService(postgres_store.episodes, timedelta(days=30))
    episode = episodes.record(
        scope,
        "Supplier capacity confirmation",
        "The authoritative supplier record confirmed the revised capacity window.",
        EpisodeOutcome.SUCCESS,
        NOW,
        NOW + timedelta(minutes=1),
        provenance_time,
        (entity,),
        (
            EpisodeEvent(
                "CAPACITY_CONFIRMED",
                "Capacity confirmation received.",
                NOW + timedelta(seconds=30),
                (evidence,),
            ),
        ),
        (evidence,),
        _provenance(provenance_time),
        "m5-episode-idempotency",
    )
    verified = episodes.verify(
        episode.id,
        episode.version,
        "independent-reviewer",
        EvidenceReference("review", "REVIEW-1"),
        provenance_time + timedelta(minutes=1),
    )
    duplicate_after_review = episodes.record(
        scope,
        "Supplier capacity confirmation",
        "The authoritative supplier record confirmed the revised capacity window.",
        EpisodeOutcome.SUCCESS,
        NOW,
        NOW + timedelta(minutes=1),
        provenance_time,
        (entity,),
        (
            EpisodeEvent(
                "CAPACITY_CONFIRMED",
                "Capacity confirmation received.",
                NOW + timedelta(seconds=30),
                (evidence,),
            ),
        ),
        (evidence,),
        _provenance(provenance_time),
        "m5-episode-idempotency",
    )
    assert duplicate_after_review == verified

    facts = SemanticMemoryService(postgres_store.semantic_facts)
    fact = facts.propose(
        SemanticFact.proposed(
            scope,
            entity,
            "capacity_units",
            "80",
            NOW,
            None,
            _provenance(NOW + timedelta(minutes=3)),
        )
    )
    active_fact = facts.activate_trusted(
        fact.id, fact.revision, "supplier-system-adapter", NOW + timedelta(minutes=4)
    )

    procedures = ProceduralMemoryService(postgres_store.procedural_memory)
    artifact_reference = ProcedureArtifactReference(
        "https://example.test/runbook/supplier-capacity-v1", "a" * 64
    )
    draft = ProcedureVersion.draft(
        scope,
        "supplier-capacity-recovery",
        1,
        ProcedureKind.RUNBOOK,
        "Verify supplier capacity before replanning.",
        artifact_reference,
        _provenance(NOW + timedelta(minutes=5)),
        NOW + timedelta(minutes=5),
        "author",
    )
    staged = procedures.stage(draft)
    validated = procedures.validate(
        staged.id, staged.lifecycle_revision, "reviewer", NOW + timedelta(minutes=6)
    )
    active_procedure = procedures.activate(
        validated.id, validated.lifecycle_revision, "activator", NOW + timedelta(minutes=7)
    )

    reopened = open_postgres_persistence(os.environ["POSTGRES_DSN"], scope, apply_migrations=False)
    try:
        assert reopened.working_memory.find_by_id(snapshot.id) == snapshot
        restored_episode = reopened.episodes.find_by_id(verified.id)
        assert restored_episode == verified
        assert reopened.episodes.find_verified(
            EpisodeQuery(scope, entity, NOW + timedelta(minutes=4))
        ) == (verified,)
        assert reopened.semantic_facts.find_by_id(active_fact.id) == active_fact
        active_query = SemanticFactQuery(
            scope, entity, "capacity_units", NOW + timedelta(minutes=4), NOW + timedelta(minutes=8)
        )
        assert reopened.semantic_facts.find_active(active_query) == (active_fact,)
        assert reopened.procedural_memory.find_by_id(active_procedure.id) == active_procedure
        assert (
            reopened.procedural_memory.find_active(scope, "supplier-capacity-recovery")
            == active_procedure
        )
    finally:
        reopened.close()


def test_action_ledger_and_b6_budget_lease_survive_restarts_without_replay(postgres_store) -> None:
    ledger = postgres_store.action_ledger
    key = ActionLedgerKey("operator-1", ActionId("simulator.reserve_inventory"), "idempotency-1")
    fingerprint = "a" * 64
    acquired = ledger.claim(key, fingerprint, NOW)
    assert acquired.status == "ACQUIRED"
    operation_id = acquired.entry.operation_id
    receipt = ActionReceipt(
        key.action_id,
        operation_id,
        key.principal_id,
        "correlation-1",
        NOW,
        NOW + timedelta(seconds=2),
    )
    ledger.complete(key, receipt)
    assert ledger.inspect(key, fingerprint).status == "COMPLETED"

    unknown_key = ActionLedgerKey(
        "operator-1", ActionId("simulator.place_purchase_order"), "idempotency-unknown"
    )
    unknown_claim = ledger.claim(unknown_key, "b" * 64, NOW + timedelta(seconds=3))
    ledger.fail(
        unknown_key,
        ActionFailure(
            ActionFailureCode.UNKNOWN_OUTCOME, "acknowledgement lost", outcome_unknown=True
        ),
    )
    reopened = open_postgres_persistence(
        os.environ["POSTGRES_DSN"], postgres_store.scope_id, apply_migrations=False
    )
    try:
        assert reopened.action_ledger.inspect(key, fingerprint).entry.receipt == receipt
        assert reopened.action_ledger.inspect(unknown_key, "b" * 64).status == "UNKNOWN_OUTCOME"
        assert (
            reopened.action_ledger.claim(unknown_key, "b" * 64, NOW + timedelta(minutes=1)).status
            == "UNKNOWN_OUTCOME"
        )
        reopened.action_ledger.reconcile_not_applied(
            unknown_key,
            unknown_claim.entry.operation_id,
            ActionFailure(
                ActionFailureCode.TRANSIENT_FAILURE, "provider confirms no effect", retryable=True
            ),
        )
        assert (
            reopened.action_ledger.claim(unknown_key, "b" * 64, NOW + timedelta(minutes=2)).status
            == "ACQUIRED"
        )

        budgets = reopened.resource_budgets
        budgets.register(
            "execution-budget",
            ResourceBudget({ResourceUnit.MODEL_CALLS: 12}, NOW + timedelta(days=1)),
        )
        budgets.reserve(
            "execution-budget", "normal-commit", ResourceUsage.of(ResourceUnit.MODEL_CALLS, 2), NOW
        )
        normal = budgets.commit(
            "execution-budget",
            "normal-commit",
            ResourceUsage.of(ResourceUnit.MODEL_CALLS, 2),
            NOW + timedelta(seconds=1),
        )
        assert normal.consumed[ResourceUnit.MODEL_CALLS] == 2

        first_lease = budgets.acquire_lease(
            "execution-budget",
            "lease-before-start",
            "worker-a",
            ResourceUsage.of(ResourceUnit.MODEL_CALLS, 3),
            NOW + timedelta(minutes=2),
            NOW + timedelta(minutes=1),
        )
        assert (
            budgets.recover_expired_reservations("execution-budget", NOW + timedelta(minutes=3), 10)
            == 1
        )
        reclaimed = budgets.acquire_lease(
            "execution-budget",
            "lease-before-start",
            "worker-b",
            ResourceUsage.of(ResourceUnit.MODEL_CALLS, 3),
            NOW + timedelta(minutes=5),
            NOW + timedelta(minutes=4),
        )
        assert reclaimed.fencing_token > first_lease.fencing_token
        budgets.mark_operation_started(
            "execution-budget",
            reclaimed.reservation_id,
            "worker-b",
            reclaimed.fencing_token,
            NOW + timedelta(minutes=4, seconds=1),
        )
        assert (
            budgets.recover_expired_reservations("execution-budget", NOW + timedelta(minutes=6), 10)
            == 1
        )
        recovered = budgets.find_lease("execution-budget", reclaimed.reservation_id)
        assert (
            recovered.recovery
            == BudgetReservationRecovery.EXPIRED_AFTER_START_CONSERVATIVELY_CHARGED
        )
        assert (
            budgets.snapshot("execution-budget", NOW + timedelta(minutes=7)).consumed[
                ResourceUnit.MODEL_CALLS
            ]
            >= 5
        )
    finally:
        reopened.close()


def test_b2_recovery_draft_and_content_addressed_artifact_survive_restart(postgres_store) -> None:
    scope = postgres_store.scope_id
    draft = RecoveryProcedureDraft(
        "recovery-draft-pg-1",
        scope,
        "execution-pg-2",
        "case-pg-2",
        "REQ-PG-2",
        4,
        "c" * 64,
        "supplier.capacity.verify",
        (
            RegisteredRecoveryActionReference(
                "simulator.reserve_inventory",
                Capability.SUPPLY_CHAIN_SIMULATE,
                ActionEffect.DOMAIN_WRITE,
                "a" * 64,
            ),
        ),
        ("inventory.available",),
        ("inventory.reserved",),
        ("inventory.insufficient",),
        (EvidenceReference("supplier-record", "record-pg-2"),),
        "f" * 64,
        0,
        RecoveryProcedureStatus.DRAFT,
        NOW,
        NOW,
        NOW + timedelta(hours=1),
    )
    postgres_store.b2_recovery_drafts.save_new(draft)
    restored_draft = postgres_store.b2_recovery_drafts.find_by_id(draft.id)
    assert restored_draft == draft

    approved = draft.approve(
        "independent-approver", "approval-evidence-pg-2", NOW + timedelta(minutes=1)
    )
    assert postgres_store.b2_recovery_drafts.compare_and_set(draft.id, 0, approved)
    artifact = RecoveryProcedureArtifact.from_draft(approved)
    reference = postgres_store.b2_recovery_artifacts.publish(artifact)

    reopened = open_postgres_persistence(os.environ["POSTGRES_DSN"], scope, apply_migrations=False)
    try:
        assert reopened.b2_recovery_drafts.find_by_id(draft.id) == approved
        assert reopened.b2_recovery_artifacts.retrieve(reference, scope) == artifact
        with pytest.raises(PermissionError, match="different memory scope"):
            reopened.b2_recovery_artifacts.retrieve(reference, MemoryScopeId("different-scope"))
    finally:
        reopened.close()


def test_planner_approval_observation_and_artifact_records_are_scope_bound(postgres_store) -> None:
    scope = postgres_store.scope_id
    planner = PlannerSessionCheckpoint(
        scope,
        "session-1",
        "RAP_INSPIRED_MCTS",
        "1" * 64,
        "2" * 64,
        0,
        PlannerSessionStatus.ACTIVE,
        {"expansions": 1},
        {"frontier": ["candidate-a"]},
        NOW,
        NOW,
    )
    postgres_store.planner_sessions.save_new(planner)
    restored = postgres_store.planner_sessions.find("session-1", request_fingerprint="1" * 64)
    assert restored == planner
    next_revision = PlannerSessionCheckpoint(
        scope,
        planner.session_id,
        planner.planner_id,
        planner.request_fingerprint,
        planner.algorithm_fingerprint,
        1,
        PlannerSessionStatus.PAUSED,
        {"expansions": 2},
        {"frontier": ["candidate-b"]},
        planner.created_at,
        NOW + timedelta(seconds=1),
    )
    assert postgres_store.planner_sessions.compare_and_set(next_revision, 0)
    tampered_creation = PlannerSessionCheckpoint(
        scope,
        planner.session_id,
        planner.planner_id,
        planner.request_fingerprint,
        planner.algorithm_fingerprint,
        2,
        PlannerSessionStatus.PAUSED,
        {"expansions": 3},
        {"frontier": []},
        planner.created_at - timedelta(seconds=1),
        NOW + timedelta(seconds=2),
    )
    assert not postgres_store.planner_sessions.compare_and_set(tampered_creation, 1)

    approval = PersistedApproval(
        scope,
        "approval-1",
        "execution-1",
        "candidate-set-1",
        "candidate-1",
        "intention-1",
        0,
        ApprovalStatus.PENDING,
        0,
        NOW + timedelta(minutes=10),
        NOW,
    )
    postgres_store.approvals.save_new(approval)
    approved = PersistedApproval(
        scope,
        approval.approval_id,
        approval.execution_id,
        approval.candidate_set_id,
        approval.candidate_id,
        approval.intention_id,
        approval.intention_version,
        ApprovalStatus.APPROVED,
        1,
        approval.expires_at,
        approval.created_at,
        NOW + timedelta(minutes=1),
        "human-operator",
        "approval-evidence-1",
        "approved exact candidate",
    )
    assert postgres_store.approvals.compare_and_set(approval.approval_id, 0, approved)
    assert postgres_store.approvals.find(approval.approval_id) == approved

    observation_payload = ExternalObservation(
        ObservationDisposition.RECONSIDER,
        "observation-1",
        "provider-evidence-1",
        "reconcile provider outcome",
    )
    observation = ObservationRecord(
        scope,
        "execution-1",
        "observation-1",
        payload_fingerprint(observation_payload),
        NOW,
        observation_payload,
    )
    assert postgres_store.observations.save(observation) == observation
    assert postgres_store.observations.save(observation) == observation
    artifact_payload = {"candidate": "candidate-1", "replayValidated": True}
    artifact = ExecutionArtifactRecord(
        scope,
        "artifact-1",
        "execution-1",
        "PLAN",
        payload_fingerprint(artifact_payload),
        NOW,
        artifact_payload,
    )
    assert postgres_store.execution_artifacts.save(artifact) == artifact
    assert postgres_store.execution_artifacts.find(artifact.artifact_id) == artifact


def test_b1_b2_b3_b4_and_b6_mechanism_records_are_durable(postgres_store) -> None:
    scope = postgres_store.scope_id
    reference = B1MemoryCandidateReference(B1MemoryKind.EPISODIC, scope, "episode-feature-1", 0)
    feature = B1MemoryFeatureState.empty(reference, NOW)
    postgres_store.b1_memory_features.save_new(feature)
    accessed = feature.record_access(
        "access-event-1", ("supplier-delay",), NOW + timedelta(seconds=1)
    )
    assert postgres_store.b1_memory_features.compare_and_set(reference, 0, accessed)
    assert postgres_store.b1_memory_features.find(reference) == accessed

    parent = ParentContextSnapshot(scope, "REQ-PG-1", 2, "c" * 64)
    signal = ImpasseSignal(
        ImpasseType.MISSING_CONFIRMATION,
        ImpasseSeverity.HIGH,
        "supplier:SUP-PG-1",
        "supplier confirmation is missing",
        (EvidenceReference("supplier-record", "record-1"),),
        NOW,
    )
    capabilities = frozenset({ChildCapability.MEMORY_RETRIEVE, ChildCapability.REASONING_INVOKE})
    case = ImpasseResolutionCase.open(
        "case-pg-1",
        scope,
        "execution-pg-1",
        parent,
        signal,
        capabilities,
        capabilities,
        NOW,
        NOW + timedelta(minutes=10),
        2,
    )
    postgres_store.b2_impasse_cases.save_new(case)
    started = case.start(NOW + timedelta(seconds=1))
    assert postgres_store.b2_impasse_cases.compare_and_set(case.id, 0, started)
    assert postgres_store.b2_impasse_cases.find_by_id(case.id) == started

    fingerprint = "d" * 64
    receipt = WorkspaceReceiptEvidence(
        "receipt-pg-1",
        scope,
        "cycle-pg-1",
        "workspace-pg-1",
        "consumer-pg-1",
        ConsumerReceiptStatus.ACCEPTED,
        {"candidate-pg-1": fingerprint},
        "e" * 64,
        "admission-v1",
        NOW,
    )
    postgres_store.b3_outcomes.append_receipt(receipt)
    assert postgres_store.b3_outcomes.find_receipt(scope, receipt.receipt_id) == receipt
    outcome = DownstreamOutcomeEvidence(
        "outcome-pg-1",
        receipt.receipt_id,
        scope,
        receipt.cycle_id,
        receipt.workspace_id,
        "candidate-pg-1",
        fingerprint,
        receipt.consumer_id,
        DownstreamOutcomeSignal.USEFUL,
        "independent-verifier",
        (EvidenceReference("order-fulfillment", "proof-1"),),
        receipt.admission_policy_version,
        NOW + timedelta(minutes=1),
    )
    postgres_store.b3_outcomes.append_outcome(outcome)
    postgres_store.b3_outcomes.append_outcome(outcome)

    intention_service = RecoveryIntentionService(
        postgres_store.b4_intentions,
        postgres_store.b4_intention_transitions,
    )
    intention = intention_service.create(
        _objective(),
        scope,
        "objective-owner",
        RecoveryMethodReference("method-a", "plan-a"),
        NOW,
        continuation=ContinuationCondition.until_deadline(NOW + timedelta(days=1)),
        triggers=frozenset(ReconsiderationTrigger),
        intention_id=RecoveryIntentionId("intention-pg-1"),
    )
    intention = intention_service.request_reconsideration(
        intention.id,
        intention.version,
        ReconsiderationTrigger.METHOD_FAILURE,
        "b4-governor",
        "current method failed",
        NOW + timedelta(minutes=2),
    )
    assert intention.version == 1
    events = postgres_store.b4_intention_transitions.events(intention.id)
    assert [event.kind for event in events] == [
        TransitionKind.CREATED,
        TransitionKind.RECONSIDERATION_REQUESTED,
    ]
    assert [event.sequence for event in events] == [1, 2]

    calibration = UncertaintyCalibrationService(
        postgres_store.b6_calibration_profiles,
        UncertaintyCalibrationTrainer(),
    )
    trained = calibration.train(
        scope,
        "supply-chain-uncertainty-v1",
        _calibration_samples_for_scope(scope, "train-pg", NOW - timedelta(days=4)),
        "trainer",
        NOW - timedelta(days=3),
    )
    assert trained.id
    validated = calibration.validate(
        trained.id,
        trained.version,
        _calibration_samples_for_scope(scope, "holdout-pg", NOW - timedelta(days=2)),
        "independent-reviewer",
    )
    active = calibration.activate(validated.id, validated.version, "independent-approver", NOW)
    assert calibration.active(scope, "supply-chain-uncertainty-v1") == active


def test_action_ledger_survives_a_separate_python_process() -> None:
    dsn = os.getenv("POSTGRES_DSN")
    if not dsn:
        pytest.skip("POSTGRES_DSN is not configured")
    scope = MemoryScopeId(f"m5-process-restart:{uuid.uuid4()}")
    store = open_postgres_persistence(dsn, scope)
    key = ActionLedgerKey(
        "process-restart-operator",
        ActionId("simulator.reserve_inventory"),
        "process-restart-key",
    )
    fingerprint = "d" * 64
    claimed = store.action_ledger.claim(key, fingerprint, NOW)
    receipt = ActionReceipt(
        key.action_id,
        claimed.entry.operation_id,
        key.principal_id,
        "process-restart-correlation",
        NOW,
        NOW + timedelta(seconds=1),
    )
    store.action_ledger.complete(key, receipt)

    unknown_key = ActionLedgerKey(
        "process-restart-operator",
        ActionId("simulator.place_purchase_order"),
        "process-restart-unknown",
    )
    store.action_ledger.claim(unknown_key, "e" * 64, NOW + timedelta(seconds=2))
    store.action_ledger.fail(
        unknown_key,
        ActionFailure(
            ActionFailureCode.UNKNOWN_OUTCOME,
            "provider acknowledgement was lost",
            outcome_unknown=True,
        ),
    )
    scope_id = scope.value

    # A new interpreter and a new connection pool model application-process reconstruction.
    store.close()
    script = textwrap.dedent(
        """
        import os
        from supply_chain_agent.actions.contracts import ActionId, ActionLedgerKey
        from supply_chain_agent.memory.common import MemoryScopeId
        from supply_chain_agent.persistence.composition import open_postgres_persistence

        store = open_postgres_persistence(
            os.environ["POSTGRES_DSN"], MemoryScopeId(os.environ["M5_SCOPE_ID"]),
            apply_migrations=False,
        )
        try:
            completed_key = ActionLedgerKey(
                os.environ["M5_PRINCIPAL"], ActionId(os.environ["M5_ACTION_ID"]),
                os.environ["M5_IDEMPOTENCY_KEY"],
            )
            completed = store.action_ledger.inspect(completed_key, os.environ["M5_FINGERPRINT"])
            unknown_key = ActionLedgerKey(
                os.environ["M5_PRINCIPAL"], ActionId(os.environ["M5_UNKNOWN_ACTION_ID"]),
                os.environ["M5_UNKNOWN_IDEMPOTENCY_KEY"],
            )
            unknown = store.action_ledger.inspect(unknown_key, os.environ["M5_UNKNOWN_FINGERPRINT"])
            assert completed is not None and completed.status == "COMPLETED"
            assert completed.entry.receipt.operation_id == os.environ["M5_OPERATION_ID"]
            assert unknown is not None and unknown.status == "UNKNOWN_OUTCOME"
            print("PROCESS_RESTART_STATE_VERIFIED")
        finally:
            store.close()
        """
    )
    env = os.environ.copy()
    env.update(
        {
            "M5_SCOPE_ID": scope_id,
            "M5_PRINCIPAL": key.principal_id,
            "M5_ACTION_ID": key.action_id.value,
            "M5_IDEMPOTENCY_KEY": key.idempotency_key,
            "M5_FINGERPRINT": fingerprint,
            "M5_OPERATION_ID": receipt.operation_id,
            "M5_UNKNOWN_ACTION_ID": unknown_key.action_id.value,
            "M5_UNKNOWN_IDEMPOTENCY_KEY": unknown_key.idempotency_key,
            "M5_UNKNOWN_FINGERPRINT": "e" * 64,
        }
    )
    completed = subprocess.run(
        [sys.executable, "-c", script],
        check=True,
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
    )
    assert "PROCESS_RESTART_STATE_VERIFIED" in completed.stdout


def test_action_ledger_allows_only_one_concurrent_claim_for_same_idempotency_key(
    postgres_store,
) -> None:
    key = ActionLedgerKey(
        "parallel-operator", ActionId("simulator.reserve_inventory"), "parallel-key"
    )
    fingerprint = "9" * 64

    def claim(index: int) -> str:
        result = postgres_store.action_ledger.claim(
            key,
            fingerprint,
            NOW + timedelta(milliseconds=index),
        )
        return result.status

    with ThreadPoolExecutor(max_workers=8) as executor:
        statuses = tuple(executor.map(claim, range(8)))

    assert statuses.count("ACQUIRED") == 1
    assert statuses.count("IN_PROGRESS") == 7
    inspection = postgres_store.action_ledger.inspect(key, fingerprint)
    assert inspection is not None and inspection.status == "IN_PROGRESS"


def test_budget_capacity_is_serialized_across_concurrent_reservations(postgres_store) -> None:
    budgets = postgres_store.resource_budgets
    budgets.register(
        "parallel-budget",
        ResourceBudget({ResourceUnit.MODEL_CALLS: 10}, NOW + timedelta(days=1)),
    )

    def reserve(index: int) -> bool:
        try:
            budgets.reserve(
                "parallel-budget",
                f"parallel-reservation-{index}",
                ResourceUsage.of(ResourceUnit.MODEL_CALLS, 2),
                NOW + timedelta(milliseconds=index),
            )
            return True
        except ResourceBudgetError:
            return False

    with ThreadPoolExecutor(max_workers=8) as executor:
        accepted = tuple(executor.map(reserve, range(8)))

    assert sum(accepted) == 5
    snapshot = budgets.snapshot("parallel-budget", NOW + timedelta(seconds=1))
    assert snapshot.reserved[ResourceUnit.MODEL_CALLS] == 10
    assert snapshot.consumed.get(ResourceUnit.MODEL_CALLS, 0) == 0


def _calibration_samples_for_scope(scope: MemoryScopeId, prefix: str, start: datetime):
    from supply_chain_agent.mechanisms.b6 import UncertaintyCalibrationObservation

    samples = []
    for dimension in UncertaintyDimension:
        for index in range(20):
            sample_id = f"{prefix}-{dimension.value}-{index:02d}"
            samples.append(
                UncertaintyCalibrationObservation(
                    sample_id,
                    scope,
                    "supply-chain-uncertainty-v1",
                    dimension,
                    0.5,
                    index % 2 == 0,
                    EvidenceReference("independent-label", f"{sample_id}-label"),
                    start + timedelta(seconds=index),
                )
            )
    return tuple(samples)
