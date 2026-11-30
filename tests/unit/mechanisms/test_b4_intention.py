from dataclasses import replace
from datetime import timedelta

import pytest

from supply_chain_agent.domain.enums import RecoveryObjectiveStatus
from supply_chain_agent.mechanisms.b4 import (
    ContinuationCondition,
    DelegationReturn,
    HostTerminationAuthorization,
    InMemoryRecoveryIntentionRepository,
    InMemoryRecoveryIntentionTransitionRecorder,
    IntentionStatus,
    IntentionTerminationReason,
    ObjectiveFingerprint,
    ObjectiveSatisfactionProof,
    ReconsiderationTrigger,
    RecoveryIntentionId,
    RecoveryIntentionService,
    RecoveryMethodReference,
    TransitionKind,
)
from supply_chain_agent.memory.common import EvidenceReference, MemoryScopeId
from tests.support.scenarios import NOW, world


def objective():
    return world().recovery_objectives[next(iter(world().recovery_objectives))]


def service_and_intention():
    recorder = InMemoryRecoveryIntentionTransitionRecorder()
    service = RecoveryIntentionService(InMemoryRecoveryIntentionRepository(), recorder)
    value = service.create(
        objective(),
        MemoryScopeId("scope-b4"),
        "objective-owner",
        RecoveryMethodReference("method-a", "plan-a"),
        NOW,
        continuation=ContinuationCondition.until_deadline(NOW + timedelta(days=3)),
        triggers=frozenset(ReconsiderationTrigger),
        intention_id=RecoveryIntentionId("intention-1"),
    )
    return service, value, recorder


def test_objective_fingerprint_is_order_independent_and_stable():
    value = objective()
    reordered = replace(
        value,
        affected_orders=frozenset(reversed(tuple(value.affected_orders))),
        hard_constraints=frozenset(reversed(tuple(value.hard_constraints))),
    )
    assert ObjectiveFingerprint.from_objective(value) == ObjectiveFingerprint.from_objective(
        reordered
    )
    assert len(ObjectiveFingerprint.from_objective(value).value) == 64


def test_method_cannot_change_without_reconsideration():
    service, current, _ = service_and_intention()
    with pytest.raises(RuntimeError, match="reconsideration"):
        service.change_method(
            current.id,
            0,
            RecoveryMethodReference("method-b", "plan-b"),
            current.objective_fingerprint,
            "b4-governor",
            NOW + timedelta(minutes=1),
        )


def test_method_change_preserves_objective_fingerprint():
    service, current, recorder = service_and_intention()
    pending = service.request_reconsideration(
        current.id,
        0,
        ReconsiderationTrigger.METHOD_FAILURE,
        "b4-governor",
        "current method failed",
        NOW + timedelta(minutes=1),
    )
    changed = service.change_method(
        pending.id,
        pending.version,
        RecoveryMethodReference("method-b", "plan-b"),
        pending.objective_fingerprint,
        "b4-governor",
        NOW + timedelta(minutes=2),
    )
    assert changed.status == IntentionStatus.ACTIVE
    assert changed.objective_fingerprint == current.objective_fingerprint
    assert changed.current_method.method_id == "method-b"
    assert [event.kind for event in recorder.events()] == [
        TransitionKind.CREATED,
        TransitionKind.RECONSIDERATION_REQUESTED,
        TransitionKind.METHOD_CHANGED,
    ]


def test_method_change_rejects_changed_objective_fingerprint():
    service, current, _ = service_and_intention()
    pending = service.request_reconsideration(
        current.id,
        0,
        ReconsiderationTrigger.OPERATOR_REQUEST,
        "b4-governor",
        "review",
        NOW + timedelta(minutes=1),
    )
    with pytest.raises(PermissionError, match="protected objective"):
        service.change_method(
            pending.id,
            pending.version,
            RecoveryMethodReference("method-b", "plan-b"),
            "0" * 64,
            "b4-governor",
            NOW + timedelta(minutes=2),
        )


def test_reconsideration_requires_configured_trigger_and_authorized_actor():
    service, current, _ = service_and_intention()
    with pytest.raises(PermissionError, match="not authorized"):
        service.request_reconsideration(
            current.id,
            0,
            ReconsiderationTrigger.METHOD_FAILURE,
            "model-proposal",
            "change method",
            NOW + timedelta(minutes=1),
        )
    grant = HostTerminationAuthorization(
        "not-an-operator", "forged-auth-ref", NOW + timedelta(minutes=1)
    )
    with pytest.raises(PermissionError, match="termination policy"):
        service.terminate_after_host_authorization(
            current.id,
            0,
            grant,
            "stop",
            IntentionTerminationReason.OPERATOR_CANCELLED,
            NOW + timedelta(minutes=2),
        )


def test_suspend_and_resume_preserve_prior_status():
    service, current, _ = service_and_intention()
    pending = service.request_reconsideration(
        current.id,
        0,
        ReconsiderationTrigger.OPERATOR_REQUEST,
        "b4-governor",
        "review",
        NOW + timedelta(minutes=1),
    )
    suspended = service.suspend(
        pending.id, pending.version, "b4-governor", "pause", NOW + timedelta(minutes=2)
    )
    assert suspended.status == IntentionStatus.SUSPENDED
    resumed = service.resume(
        suspended.id, suspended.version, "b4-governor", NOW + timedelta(minutes=3)
    )
    assert resumed.status == IntentionStatus.RECONSIDERATION_PENDING


def test_delegation_return_can_request_method_reconsideration():
    service, current, _ = service_and_intention()
    delegated = service.delegate(
        current.id, current.version, "b4-governor", "child-case-7", NOW + timedelta(minutes=1)
    )
    returned = service.return_from_delegation(
        delegated.id,
        delegated.version,
        "b4-governor",
        "child-case-7",
        DelegationReturn.METHOD_RECONSIDERATION_REQUIRED,
        NOW + timedelta(minutes=2),
    )
    assert returned.status == IntentionStatus.RECONSIDERATION_PENDING


def test_delegation_return_must_match_active_child():
    service, current, _ = service_and_intention()
    delegated = service.delegate(
        current.id, 0, "b4-governor", "child-case-7", NOW + timedelta(minutes=1)
    )
    with pytest.raises(RuntimeError, match="does not match"):
        service.return_from_delegation(
            delegated.id,
            delegated.version,
            "b4-governor",
            "other-child",
            DelegationReturn.NO_METHOD_CHANGE,
            NOW + timedelta(minutes=2),
        )


def test_completion_requires_matching_proof_and_temporally_valid_evidence():
    service, current, _ = service_and_intention()
    proof = ObjectiveSatisfactionProof(
        current.objective_fingerprint,
        (EvidenceReference("verification", "objective-complete-1"),),
        "independent-verifier",
        "order-fulfillment-v1",
        NOW + timedelta(minutes=1),
    )
    completed = service.complete(current.id, current.version, proof, NOW + timedelta(minutes=2))
    assert completed.status == IntentionStatus.COMPLETED
    assert completed.completion_proof == proof
    service2, current2, _ = service_and_intention()
    invalid = ObjectiveSatisfactionProof(
        "0" * 64, (EvidenceReference("v", "e"),), "v", "p", NOW + timedelta(minutes=1)
    )
    with pytest.raises(PermissionError, match="does not match"):
        service2.complete(current2.id, current2.version, invalid, NOW + timedelta(minutes=2))


def test_termination_requires_host_authorization_and_allowed_termination_actor():
    service, current, _ = service_and_intention()
    grant = HostTerminationAuthorization("operator", "host-approval-91", NOW + timedelta(minutes=1))
    terminated = service.terminate_after_host_authorization(
        current.id,
        current.version,
        grant,
        "operator requested stop",
        IntentionTerminationReason.OPERATOR_CANCELLED,
        NOW + timedelta(minutes=2),
    )
    assert terminated.status == IntentionStatus.TERMINATED
    assert terminated.terminated_by == "operator"


def test_stale_intention_version_is_rejected():
    service, current, _ = service_and_intention()
    service.suspend(current.id, current.version, "b4-governor", "pause", NOW + timedelta(minutes=1))
    with pytest.raises(RuntimeError, match="version"):
        service.resume(current.id, current.version, "b4-governor", NOW + timedelta(minutes=2))


def test_objective_must_be_active_to_create_intention():
    value = objective()
    # The fixture objective is active; terminal objectives must not acquire a live intention.
    assert value.status == RecoveryObjectiveStatus.ACTIVE
    inactive = replace(value, status=RecoveryObjectiveStatus.ABANDONED)
    service = RecoveryIntentionService(InMemoryRecoveryIntentionRepository())
    with pytest.raises(ValueError, match="active recovery objective"):
        service.create(
            inactive,
            MemoryScopeId("scope-b4"),
            "owner",
            RecoveryMethodReference("method", "plan"),
            NOW,
        )


def test_active_plan_binding_is_versioned_and_audited():
    service, current, recorder = service_and_intention()
    updated = service.bind_active_plan(
        current.id, current.version, "plan-revised", "b4-governor", NOW + timedelta(minutes=1)
    )
    assert updated.active_plan_reference == "plan-revised"
    assert updated.version == 1
    assert recorder.events()[-1].kind == TransitionKind.ACTIVE_PLAN_BOUND
