from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from supply_chain_agent.actions.contracts import ActionId, ActionReceipt
from supply_chain_agent.mechanisms.b1 import B1MemoryCandidateReference, B1MemoryKind
from supply_chain_agent.mechanisms.b6 import (
    BudgetReservationLease,
    CalibrationProfileStatus,
    ResourceBudget,
    ResourceUnit,
    ResourceUsage,
)
from supply_chain_agent.memory.common import MemoryScopeId
from supply_chain_agent.persistence.codec import decode_value, dumps, loads
from supply_chain_agent.persistence.errors import ScopeMismatchError
from supply_chain_agent.persistence.migration_runner import MIGRATIONS, split_sql_statements
from supply_chain_agent.persistence.postgres_mechanisms import PostgresB1MemoryFeatureRepository
from supply_chain_agent.persistence.postgres_runtime import (
    PostgresExecutionArtifactStore,
    PostgresObservationStore,
    payload_fingerprint,
)
from supply_chain_agent.persistence.records import (
    ApprovalStatus,
    ExecutionArtifactRecord,
    ObservationRecord,
    PersistedApproval,
    PlannerSessionCheckpoint,
    PlannerSessionStatus,
)
from supply_chain_agent.runtime.contracts import ExternalObservation, ObservationDisposition

NOW = datetime(2026, 1, 12, 10, 0, tzinfo=UTC)
SCOPE = MemoryScopeId("persistence-unit-test")


def test_typed_codec_round_trips_compute_budget_and_fenced_lease() -> None:
    budget = ResourceBudget(
        {ResourceUnit.MODEL_CALLS: 5, ResourceUnit.INPUT_TOKENS: 900}, NOW + timedelta(hours=1)
    )
    lease = BudgetReservationLease(
        "reservation-1",
        "execution-1",
        ResourceUsage.of(ResourceUnit.MODEL_CALLS, 2),
        NOW,
        "worker-a",
        7,
        NOW + timedelta(minutes=2),
        NOW + timedelta(seconds=3),
    )

    assert loads(dumps(budget)) == budget
    assert loads(dumps(lease)) == lease


def test_typed_codec_round_trips_runtime_observation_records() -> None:
    value = ObservationRecord(
        SCOPE,
        "execution-1",
        "observation-1",
        "a" * 64,
        NOW,
        ExternalObservation(
            ObservationDisposition.RECONSIDER, "observation-1", "evidence-1", "reconcile"
        ),
    )
    assert loads(dumps(value)) == value


def test_str_enums_round_trip_as_their_registered_enum_types() -> None:
    assert loads(dumps(ResourceUnit.MODEL_CALLS)) is ResourceUnit.MODEL_CALLS
    assert loads(dumps(PlannerSessionStatus.ACTIVE)) is PlannerSessionStatus.ACTIVE
    assert loads(dumps(ObservationDisposition.RECONSIDER)) is ObservationDisposition.RECONSIDER


def test_typed_codec_rejects_unregistered_classes_and_unknown_type_tags() -> None:
    class Arbitrary:
        pass

    with pytest.raises(TypeError, match="not registered"):
        dumps(Arbitrary())
    with pytest.raises(ValueError, match="unregistered persisted"):
        decode_value({"$dataclass": "builtins:dict", "fields": {}})


def test_planner_session_checkpoint_is_scope_bound_and_immutable() -> None:
    checkpoint = PlannerSessionCheckpoint(
        SCOPE,
        "session-1",
        "RAP_INSPIRED_MCTS",
        "1" * 64,
        "2" * 64,
        0,
        PlannerSessionStatus.ACTIVE,
        {"expansions": 3},
        {"frontier": ["a", "b"]},
        NOW,
        NOW,
    )
    restored = loads(dumps(checkpoint))
    assert restored == checkpoint
    with pytest.raises(TypeError):
        restored.counters["expansions"] = 4
    with pytest.raises(ValueError, match="SHA-256"):
        PlannerSessionCheckpoint(
            SCOPE,
            "session-1",
            "RAP_INSPIRED_MCTS",
            "bad",
            "2" * 64,
            0,
            PlannerSessionStatus.ACTIVE,
            {},
            {},
            NOW,
            NOW,
        )


def test_persisted_approval_requires_binding_and_decision_evidence() -> None:
    pending = PersistedApproval(
        SCOPE,
        "approval-1",
        "execution-1",
        "set-1",
        "candidate-1",
        "intention-1",
        4,
        ApprovalStatus.PENDING,
        0,
        NOW + timedelta(minutes=10),
        NOW,
    )
    assert loads(dumps(pending)) == pending
    with pytest.raises(ValueError, match="evidence_reference"):
        PersistedApproval(
            SCOPE,
            "approval-2",
            "execution-1",
            "set-1",
            "candidate-1",
            "intention-1",
            4,
            ApprovalStatus.APPROVED,
            1,
            NOW + timedelta(minutes=10),
            NOW,
            NOW,
            "human-operator",
            "",
            "approved",
        )


def test_persistence_records_have_stable_fingerprints() -> None:
    record = ExecutionArtifactRecord(
        SCOPE, "artifact-1", "execution-1", "PLAN", "3" * 64, NOW, {"selected": ["a", "b"]}
    )
    assert payload_fingerprint(record) == payload_fingerprint(loads(dumps(record)))


def test_migration_manifest_is_ordered_and_contains_five_versioned_scripts() -> None:
    assert [migration.version for migration in MIGRATIONS] == [1, 2, 3, 4, 5]
    assert len({migration.filename for migration in MIGRATIONS}) == len(MIGRATIONS)


def test_sql_splitter_respects_quoted_semicolons_and_comments() -> None:
    script = """-- first
    CREATE TABLE example (value text DEFAULT 'a;b');
    /* keep ; here */ INSERT INTO example VALUES ('it''s; valid');
    INSERT INTO example VALUES ("semi;colon");
    """
    commands = split_sql_statements(script)
    assert len(commands) == 3
    assert "'a;b'" in commands[0]
    assert "'it''s; valid'" in commands[1]
    assert "\"semi;colon\"" in commands[2]


def test_sql_splitter_rejects_unterminated_quotes_and_block_comments() -> None:
    with pytest.raises(Exception, match="unterminated SQL"):
        split_sql_statements("INSERT INTO t VALUES ('not closed);")
    with pytest.raises(Exception, match="unterminated SQL"):
        split_sql_statements("/* not closed")


def test_action_receipt_round_trips_with_exact_action_identity() -> None:
    receipt = ActionReceipt(
        ActionId("simulator.reserve_inventory"),
        "operation-1",
        "operator-1",
        "request-1",
        NOW,
        NOW + timedelta(milliseconds=10),
        "result://one",
        {"worldVersion": "8"},
    )
    assert loads(dumps(receipt)) == receipt


def test_calibration_profile_status_enum_is_registered_for_persistence() -> None:
    # Keep the B6 calibration enum in the allow-listed model set and ensure it survives round-trip.
    assert loads(dumps(CalibrationProfileStatus.VALIDATED)) == CalibrationProfileStatus.VALIDATED


def test_b1_persistence_repository_rejects_cross_scope_feature_references() -> None:
    repository = PostgresB1MemoryFeatureRepository(None, SCOPE)
    outside = B1MemoryCandidateReference(
        B1MemoryKind.EPISODIC, MemoryScopeId("other-scope"), "episode-1", 0
    )
    with pytest.raises(ScopeMismatchError, match="different persistence scope"):
        repository.find(outside)


def test_observation_and_artifact_stores_reject_caller_supplied_wrong_fingerprints() -> None:
    raw_observation = ExternalObservation(
        ObservationDisposition.RECONSIDER,
        "obs-2",
        "evidence-2",
        "reconcile outcome",
    )
    wrong_observation = ObservationRecord(
        SCOPE, "execution-1", "obs-2", "f" * 64, NOW, raw_observation
    )
    with pytest.raises(ValueError, match="fingerprint does not match"):
        PostgresObservationStore(None, SCOPE).save(wrong_observation)

    payload = {"candidate": "candidate-2", "validated": True}
    wrong_artifact = ExecutionArtifactRecord(
        SCOPE, "artifact-2", "execution-1", "PLAN", "e" * 64, NOW, payload
    )
    with pytest.raises(ValueError, match="fingerprint does not match"):
        PostgresExecutionArtifactStore(None, SCOPE).save(wrong_artifact)
