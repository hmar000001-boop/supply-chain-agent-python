from datetime import datetime, timedelta

import pytest

from supply_chain_agent.mechanisms.b6 import (
    BudgetReservationRecovery,
    CalibrationMetadata,
    CalibrationProfileStatus,
    CalibrationStatus,
    InMemoryResourceBudgetLedger,
    InMemoryUncertaintyCalibrationRepository,
    MetaControlAction,
    MetaControlGovernor,
    MetaControlPolicy,
    MetaControlReason,
    ReservationStatus,
    ResourceBudget,
    ResourceBudgetError,
    ResourceUnit,
    ResourceUsage,
    ResumeCondition,
    UncertaintyAssessment,
    UncertaintyCalibrationObservation,
    UncertaintyCalibrationService,
    UncertaintyCalibrationTrainer,
    UncertaintyDimension,
    UncertaintyGovernanceDirective,
    UncertaintyReference,
    UncertaintySignal,
)
from supply_chain_agent.memory.common import EvidenceReference, MemoryScopeId
from tests.support.scenarios import NOW

SCOPE = MemoryScopeId("b6-scope")


def assessment(values=None, valid_until=None):
    uncertainty = values or {
        UncertaintyDimension.EVIDENCE: 0.1,
        UncertaintyDimension.HYPOTHESIS: 0.1,
        UncertaintyDimension.PLAN: 0.1,
    }
    return UncertaintyAssessment(
        UncertaintyReference("assessment-1", 1, "execution-1", SCOPE.value),
        NOW,
        valid_until or NOW + timedelta(hours=1),
        "validated-evidence-set-1",
        # Values are heuristic unless independently calibrated.
        CalibrationMetadata.not_calibrated(),
        {
            dimension: UncertaintySignal(dimension, value, f"reviewed {dimension.value.lower()}", 2)
            for dimension, value in uncertainty.items()
        },
    )


def budget_snapshot(limit=10, consumed=0, deadline=None):
    ledger = InMemoryResourceBudgetLedger()
    ledger.register(
        "execution-1",
        ResourceBudget({ResourceUnit.MODEL_CALLS: limit}, deadline or NOW + timedelta(hours=1)),
    )
    if consumed:
        ledger.reserve(
            "execution-1", "seed", ResourceUsage.of(ResourceUnit.MODEL_CALLS, consumed), NOW
        )
        ledger.commit(
            "execution-1",
            "seed",
            ResourceUsage.of(ResourceUnit.MODEL_CALLS, consumed),
            NOW + timedelta(seconds=1),
        )
    return ledger, ledger.snapshot("execution-1", NOW + timedelta(seconds=2))


def test_resource_units_are_compute_only_and_do_not_include_business_inventory_or_money():
    names = {unit.value for unit in ResourceUnit}
    assert "MODEL_CALLS" in names
    assert "SEARCH_EXPANSIONS" in names
    assert "INVENTORY" not in names
    assert "MONEY" not in names
    assert "SUPPLIER_CAPACITY" not in names


def test_reservation_holds_budget_and_duplicate_reserve_is_idempotent():
    ledger = InMemoryResourceBudgetLedger()
    ledger.register(
        "execution-1", ResourceBudget({ResourceUnit.MODEL_CALLS: 10}, NOW + timedelta(hours=1))
    )
    request = ResourceUsage.of(ResourceUnit.MODEL_CALLS, 6)
    first = ledger.reserve("execution-1", "reservation-1", request, NOW)
    duplicate = ledger.reserve("execution-1", "reservation-1", request, NOW + timedelta(seconds=1))
    snapshot = ledger.snapshot("execution-1", NOW + timedelta(seconds=2))
    assert first == duplicate
    assert snapshot.remaining(ResourceUnit.MODEL_CALLS) == 4
    with pytest.raises(PermissionError, match="different amounts"):
        ledger.reserve(
            "execution-1", "reservation-1", ResourceUsage.of(ResourceUnit.MODEL_CALLS, 5), NOW
        )


def test_reserve_rejects_oversubscription_before_consuming_budget():
    ledger, _ = budget_snapshot(limit=10)
    with pytest.raises(ResourceBudgetError, match="resource budget exceeded"):
        ledger.reserve(
            "execution-1", "too-large", ResourceUsage.of(ResourceUnit.MODEL_CALLS, 11), NOW
        )
    assert ledger.snapshot("execution-1", NOW).remaining(ResourceUnit.MODEL_CALLS) == 10


def test_commit_charges_actual_usage_and_is_idempotent():
    ledger, _ = budget_snapshot(limit=10)
    request = ResourceUsage.of(ResourceUnit.MODEL_CALLS, 5)
    actual = ResourceUsage.of(ResourceUnit.MODEL_CALLS, 6)
    ledger.reserve("execution-1", "reservation-1", request, NOW)
    first = ledger.commit("execution-1", "reservation-1", actual, NOW + timedelta(seconds=1))
    second = ledger.commit("execution-1", "reservation-1", actual, NOW + timedelta(seconds=2))
    assert first.consumed[ResourceUnit.MODEL_CALLS] == 6
    assert second.consumed[ResourceUnit.MODEL_CALLS] == 6
    with pytest.raises(ResourceBudgetError, match="different actual"):
        ledger.commit("execution-1", "reservation-1", request, NOW + timedelta(seconds=2))


def test_committed_overrun_is_recorded_and_detected_not_silently_clamped():
    ledger, _ = budget_snapshot(limit=5)
    ledger.reserve(
        "execution-1", "reservation-1", ResourceUsage.of(ResourceUnit.MODEL_CALLS, 3), NOW
    )
    snapshot = ledger.commit(
        "execution-1",
        "reservation-1",
        ResourceUsage.of(ResourceUnit.MODEL_CALLS, 7),
        NOW + timedelta(seconds=1),
    )
    assert snapshot.consumed[ResourceUnit.MODEL_CALLS] == 7
    assert snapshot.over_budget()


def test_release_returns_reserved_capacity_and_cannot_release_committed_work():
    ledger, _ = budget_snapshot(limit=10)
    ledger.reserve(
        "execution-1", "reservation-1", ResourceUsage.of(ResourceUnit.MODEL_CALLS, 5), NOW
    )
    released = ledger.release("execution-1", "reservation-1", NOW + timedelta(seconds=1))
    assert released.remaining(ResourceUnit.MODEL_CALLS) == 10
    assert (
        ledger.release("execution-1", "reservation-1", NOW + timedelta(seconds=2)).remaining(
            ResourceUnit.MODEL_CALLS
        )
        == 10
    )
    ledger.reserve(
        "execution-1", "reservation-2", ResourceUsage.of(ResourceUnit.MODEL_CALLS, 1), NOW
    )
    ledger.commit(
        "execution-1",
        "reservation-2",
        ResourceUsage.of(ResourceUnit.MODEL_CALLS, 1),
        NOW + timedelta(seconds=1),
    )
    with pytest.raises(ResourceBudgetError, match="cannot be released"):
        ledger.release("execution-1", "reservation-2", NOW + timedelta(seconds=2))


def test_governor_stops_after_actual_resource_overrun():
    ledger, _ = budget_snapshot(limit=5)
    ledger.reserve("execution-1", "overrun", ResourceUsage.of(ResourceUnit.MODEL_CALLS, 2), NOW)
    overrun = ledger.commit(
        "execution-1",
        "overrun",
        ResourceUsage.of(ResourceUnit.MODEL_CALLS, 7),
        NOW + timedelta(seconds=1),
    )
    decision = MetaControlGovernor(MetaControlPolicy(0.4, 0.8, 0.2)).evaluate(
        overrun,
        assessment(),
        ResourceUsage.of(ResourceUnit.MODEL_CALLS, 1),
        NOW + timedelta(seconds=2),
    )
    assert decision.action == MetaControlAction.STOP
    assert decision.reason == MetaControlReason.REQUIRED_RESOURCE_EXHAUSTED
    assert decision.resume_condition == ResumeCondition.NEVER


def test_deadline_expiry_stops_execution():
    _, snapshot = budget_snapshot(deadline=NOW + timedelta(minutes=1))
    decision = MetaControlGovernor(MetaControlPolicy(0.4, 0.8, 0.2)).evaluate(
        snapshot,
        assessment(),
        ResourceUsage.of(ResourceUnit.MODEL_CALLS, 1),
        NOW + timedelta(minutes=2),
    )
    assert decision.action == MetaControlAction.STOP
    assert decision.reason == MetaControlReason.DEADLINE_EXCEEDED
    assert decision.resume_condition == ResumeCondition.NEVER


def test_uncertainty_requires_more_evidence_before_human_threshold():
    _, snapshot = budget_snapshot()
    values = {
        UncertaintyDimension.EVIDENCE: 0.6,
        UncertaintyDimension.HYPOTHESIS: 0.2,
        UncertaintyDimension.PLAN: 0.2,
    }
    decision = MetaControlGovernor(MetaControlPolicy(0.5, 0.85, 0.2)).evaluate(
        snapshot, assessment(values), ResourceUsage.of(ResourceUnit.MODEL_CALLS, 1), NOW
    )
    assert decision.action == MetaControlAction.REQUEST_EVIDENCE
    assert decision.resume_condition == ResumeCondition.NEW_EVIDENCE


def test_high_uncertainty_interrupts_for_human():
    _, snapshot = budget_snapshot()
    values = {
        UncertaintyDimension.EVIDENCE: 0.2,
        UncertaintyDimension.HYPOTHESIS: 0.9,
        UncertaintyDimension.PLAN: 0.2,
    }
    decision = MetaControlGovernor(MetaControlPolicy(0.5, 0.8, 0.2)).evaluate(
        snapshot, assessment(values), ResourceUsage.of(ResourceUnit.MODEL_CALLS, 1), NOW
    )
    assert decision.action == MetaControlAction.INTERRUPT_FOR_HUMAN
    assert decision.resume_condition == ResumeCondition.HUMAN_DECISION


def test_blocked_next_step_interrupts_before_uncertainty_routing():
    _, snapshot = budget_snapshot(limit=5, consumed=4)
    values = {
        UncertaintyDimension.EVIDENCE: 0.9,
        UncertaintyDimension.HYPOTHESIS: 0.9,
        UncertaintyDimension.PLAN: 0.9,
    }
    decision = MetaControlGovernor(MetaControlPolicy(0.5, 0.8, 0.2)).evaluate(
        snapshot, assessment(values), ResourceUsage.of(ResourceUnit.MODEL_CALLS, 2), NOW
    )
    assert decision.action == MetaControlAction.INTERRUPT_FOR_HUMAN
    assert decision.reason == MetaControlReason.REQUIRED_RESOURCE_EXHAUSTED
    assert decision.resume_condition == ResumeCondition.BUDGET_REPLENISHED


def test_low_compute_margin_emits_explicit_bounded_downshift():
    _, snapshot = budget_snapshot(limit=10, consumed=8)
    decision = MetaControlGovernor(MetaControlPolicy(0.5, 0.8, 0.25, 40)).evaluate(
        snapshot, assessment(), ResourceUsage.of(ResourceUnit.MODEL_CALLS, 1), NOW
    )
    assert decision.action == MetaControlAction.REDUCE_COMPUTATION
    assert decision.planner_budget_downshift.reduction_percent == 40


def test_assessment_requires_all_three_scoped_uncertainty_dimensions():
    with pytest.raises(ValueError, match="exactly"):
        UncertaintyAssessment(
            UncertaintyReference("a", 1, "e", SCOPE.value),
            NOW,
            NOW + timedelta(hours=1),
            "p",
            CalibrationMetadata.not_calibrated(),
            {
                UncertaintyDimension.EVIDENCE: UncertaintySignal(
                    UncertaintyDimension.EVIDENCE, 0.2, "evidence", 1
                )
            },
        )


def test_assessment_is_invalid_outside_execution_scope_or_validity_window():
    value = assessment()
    assert value.is_current_for("execution-1", SCOPE.value, NOW + timedelta(minutes=10))
    assert not value.is_current_for("other-execution", SCOPE.value, NOW + timedelta(minutes=10))
    assert not value.is_current_for("execution-1", SCOPE.value, value.valid_until)


def _calibration_samples(prefix: str, start: datetime, count_per_dimension: int = 20):
    samples = []
    for dimension in UncertaintyDimension:
        for index in range(count_per_dimension):
            sample_id = f"{prefix}-{dimension.value}-{index:02d}"
            samples.append(
                UncertaintyCalibrationObservation(
                    sample_id,
                    SCOPE,
                    "fulfillment-error-v1",
                    dimension,
                    0.5,
                    index % 2 == 0,
                    EvidenceReference("independent-label", f"{sample_id}-label"),
                    start + timedelta(seconds=index),
                )
            )
    return tuple(samples)


def test_calibration_requires_disjoint_train_holdout_and_three_independent_roles():
    repository = InMemoryUncertaintyCalibrationRepository()
    service = UncertaintyCalibrationService(repository, UncertaintyCalibrationTrainer())
    training = _calibration_samples("train", NOW - timedelta(days=4))
    holdout = _calibration_samples("holdout", NOW - timedelta(days=2))
    trained = service.train(
        SCOPE, "fulfillment-error-v1", training, "trainer", NOW - timedelta(days=3)
    )
    assert trained.status == CalibrationProfileStatus.TRAINED
    with pytest.raises(PermissionError, match="trainer cannot"):
        service.validate(trained.id, trained.version, holdout, "trainer")
    validated = service.validate(trained.id, trained.version, holdout, "reviewer")
    assert validated.status == CalibrationProfileStatus.VALIDATED
    with pytest.raises(PermissionError, match="third independent"):
        service.activate(validated.id, validated.version, "reviewer", NOW)
    active = service.activate(validated.id, validated.version, "approver", NOW)
    assert active.status == CalibrationProfileStatus.ACTIVE


def test_only_active_target_and_scope_matched_profile_marks_assessment_calibrated():
    repository = InMemoryUncertaintyCalibrationRepository()
    service = UncertaintyCalibrationService(repository)
    trained = service.train(
        SCOPE,
        "fulfillment-error-v1",
        _calibration_samples("train2", NOW - timedelta(days=4)),
        "trainer",
        NOW - timedelta(days=3),
    )
    raw = assessment()
    assert raw.calibration.status == CalibrationStatus.NOT_CALIBRATED
    assert (
        service.calibrate(raw, "fulfillment-error-v1").calibration.status
        == CalibrationStatus.NOT_CALIBRATED
    )
    holdout = _calibration_samples("holdout2", NOW - timedelta(days=2))
    validated = service.validate(trained.id, trained.version, holdout, "reviewer")
    service.activate(validated.id, validated.version, "approver", NOW)
    calibrated = service.calibrate(raw, "fulfillment-error-v1")
    assert calibrated.calibration.status == CalibrationStatus.CALIBRATED
    assert calibrated.calibration.profile_id == trained.id


def test_uncalibrated_assessment_cannot_activate_calibrated_governance_diversity_rules():
    directive = UncertaintyGovernanceDirective.from_assessment(assessment())
    assert not directive.calibrated
    assert directive.minimum_distinct_memory_kinds == 1
    assert directive.minimum_distinct_workspace_kinds == 1
    assert not directive.require_independent_plan_verification


def test_owned_budget_lease_requires_start_marker_before_commit_and_fences_owner():
    ledger = InMemoryResourceBudgetLedger()
    ledger.register(
        "execution-1", ResourceBudget({ResourceUnit.MODEL_CALLS: 10}, NOW + timedelta(hours=1))
    )
    lease = ledger.acquire_lease(
        "execution-1",
        "owned-1",
        "worker-a",
        ResourceUsage.of(ResourceUnit.MODEL_CALLS, 4),
        NOW + timedelta(minutes=2),
        NOW,
    )
    assert lease.fencing_token == 1
    with pytest.raises(PermissionError, match="before operation start"):
        ledger.commit_owned(
            "execution-1",
            "owned-1",
            "worker-a",
            1,
            ResourceUsage.of(ResourceUnit.MODEL_CALLS, 3),
            NOW + timedelta(seconds=1),
        )
    started = ledger.mark_operation_started(
        "execution-1", "owned-1", "worker-a", 1, NOW + timedelta(seconds=1)
    )
    renewed = ledger.renew_lease(
        "execution-1",
        "owned-1",
        "worker-a",
        1,
        NOW + timedelta(minutes=4),
        NOW + timedelta(seconds=2),
    )
    assert renewed.operation_started_at == started.operation_started_at
    with pytest.raises(PermissionError, match="stale"):
        ledger.commit_owned(
            "execution-1",
            "owned-1",
            "worker-b",
            1,
            ResourceUsage.of(ResourceUnit.MODEL_CALLS, 3),
            NOW + timedelta(seconds=3),
        )
    snapshot = ledger.commit_owned(
        "execution-1",
        "owned-1",
        "worker-a",
        1,
        ResourceUsage.of(ResourceUnit.MODEL_CALLS, 3),
        NOW + timedelta(seconds=3),
    )
    assert snapshot.consumed[ResourceUnit.MODEL_CALLS] == 3
    assert ledger.find_lease("execution-1", "owned-1").status == ReservationStatus.COMMITTED


def test_expired_unstarted_lease_is_reclaimed_with_higher_fencing_token():
    ledger = InMemoryResourceBudgetLedger()
    ledger.register(
        "execution-1", ResourceBudget({ResourceUnit.MODEL_CALLS: 10}, NOW + timedelta(hours=1))
    )
    first = ledger.acquire_lease(
        "execution-1",
        "owned-2",
        "worker-a",
        ResourceUsage.of(ResourceUnit.MODEL_CALLS, 4),
        NOW + timedelta(seconds=10),
        NOW,
    )
    assert ledger.recover_expired_reservations("execution-1", NOW + timedelta(seconds=10), 1) == 1
    recovered = ledger.find_lease("execution-1", "owned-2")
    assert recovered.recovery == BudgetReservationRecovery.EXPIRED_BEFORE_START
    assert recovered.status == ReservationStatus.RELEASED
    second = ledger.acquire_lease(
        "execution-1",
        "owned-2",
        "worker-b",
        ResourceUsage.of(ResourceUnit.MODEL_CALLS, 4),
        NOW + timedelta(minutes=1),
        NOW + timedelta(seconds=11),
    )
    assert second.fencing_token == first.fencing_token + 2
    with pytest.raises(PermissionError, match="stale"):
        ledger.mark_operation_started(
            "execution-1", "owned-2", "worker-a", first.fencing_token, NOW + timedelta(seconds=12)
        )


def test_expired_started_lease_is_conservatively_charged_and_never_reclaimed():
    ledger = InMemoryResourceBudgetLedger()
    ledger.register(
        "execution-1", ResourceBudget({ResourceUnit.MODEL_CALLS: 10}, NOW + timedelta(hours=1))
    )
    started = ledger.acquire_lease(
        "execution-1",
        "possibly-dispatched",
        "worker-a",
        ResourceUsage.of(ResourceUnit.MODEL_CALLS, 4),
        NOW + timedelta(seconds=10),
        NOW,
    )
    ledger.mark_operation_started(
        "execution-1",
        "possibly-dispatched",
        "worker-a",
        started.fencing_token,
        NOW + timedelta(seconds=1),
    )
    assert ledger.recover_expired_reservations("execution-1", NOW + timedelta(seconds=10), 1) == 1
    recovered = ledger.find_lease("execution-1", "possibly-dispatched")
    assert (
        recovered.recovery == BudgetReservationRecovery.EXPIRED_AFTER_START_CONSERVATIVELY_CHARGED
    )
    assert recovered.status == ReservationStatus.COMMITTED
    assert recovered.actual_usage.amount(ResourceUnit.MODEL_CALLS) == 10
    assert ledger.snapshot("execution-1", NOW + timedelta(seconds=11)).over_budget() is False
    # A committed unknown-outcome reservation is not an eligible replay/reclaim candidate.
    same = ledger.acquire_lease(
        "execution-1",
        "possibly-dispatched",
        "worker-b",
        ResourceUsage.of(ResourceUnit.MODEL_CALLS, 4),
        NOW + timedelta(minutes=1),
        NOW + timedelta(seconds=12),
    )
    assert same == recovered


def test_expired_started_lease_preserves_capacity_held_by_other_live_owner():
    ledger = InMemoryResourceBudgetLedger()
    ledger.register(
        "execution-1", ResourceBudget({ResourceUnit.MODEL_CALLS: 10}, NOW + timedelta(hours=1))
    )
    possibly_started = ledger.acquire_lease(
        "execution-1",
        "started",
        "worker-a",
        ResourceUsage.of(ResourceUnit.MODEL_CALLS, 4),
        NOW + timedelta(seconds=10),
        NOW,
    )
    ledger.mark_operation_started(
        "execution-1",
        "started",
        "worker-a",
        possibly_started.fencing_token,
        NOW + timedelta(seconds=1),
    )
    held = ledger.acquire_lease(
        "execution-1",
        "held",
        "worker-b",
        ResourceUsage.of(ResourceUnit.MODEL_CALLS, 3),
        NOW + timedelta(minutes=2),
        NOW + timedelta(seconds=2),
    )
    ledger.recover_expired_reservations("execution-1", NOW + timedelta(seconds=10), 1)
    snapshot = ledger.snapshot("execution-1", NOW + timedelta(seconds=11))
    assert snapshot.consumed[ResourceUnit.MODEL_CALLS] == 7
    assert snapshot.reserved[ResourceUnit.MODEL_CALLS] == 3
    assert held.status == ReservationStatus.ACTIVE


def test_started_owned_reservation_cannot_be_explicitly_released():
    ledger = InMemoryResourceBudgetLedger()
    ledger.register(
        "execution-1", ResourceBudget({ResourceUnit.MODEL_CALLS: 10}, NOW + timedelta(hours=1))
    )
    lease = ledger.acquire_lease(
        "execution-1",
        "started-no-release",
        "worker-a",
        ResourceUsage.of(ResourceUnit.MODEL_CALLS, 2),
        NOW + timedelta(minutes=2),
        NOW,
    )
    ledger.mark_operation_started(
        "execution-1",
        "started-no-release",
        "worker-a",
        lease.fencing_token,
        NOW + timedelta(seconds=1),
    )
    with pytest.raises(PermissionError, match="started work"):
        ledger.release_owned_before_start(
            "execution-1",
            "started-no-release",
            "worker-a",
            lease.fencing_token,
            NOW + timedelta(seconds=2),
        )
