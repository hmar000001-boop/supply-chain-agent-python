from __future__ import annotations

import pytest

from supply_chain_agent.application.req09_demo import (
    DEMO_APPROVAL_ID,
    DEMO_APPROVAL_RESPONSE,
    DEMO_CANDIDATE_ID,
    DEMO_CANDIDATE_SET_ID,
    DEMO_INTENTION_ID,
    DEMO_OPERATOR_ID,
    _Req09DemoOperations,
)
from supply_chain_agent.runtime.contracts import (
    ApprovalDisposition,
    AuthorizationDisposition,
    CycleContext,
    ExecutionDisposition,
    ObservationDisposition,
    RevalidationDisposition,
)


def _approved_context() -> CycleContext:
    return CycleContext(
        request_id="REQ-09",
        execution_id="req09-execution-001",
        memory_scope_id="req09-demo-scope",
        request="Reserve five units from the authorized lot.",
        selected_candidate_id=DEMO_CANDIDATE_ID,
        candidate_set_id=DEMO_CANDIDATE_SET_ID,
        intention_id=DEMO_INTENTION_ID,
        intention_version=1,
        approval_id=DEMO_APPROVAL_ID,
        approval_response_id=DEMO_APPROVAL_RESPONSE,
        approver_id=DEMO_OPERATOR_ID,
        approval_decision=ApprovalDisposition.APPROVED.value,
    )


def test_req09_requires_exact_authorization_and_approval_before_dispatch() -> None:
    operations = _Req09DemoOperations()
    context = _approved_context()

    prepared = operations.prepare_authorization(context)
    assert prepared.disposition == AuthorizationDisposition.REQUIRES_APPROVAL
    assert operations.dispatch_attempts == 0
    assert operations.world.current_snapshot.version == 0

    resolved = operations.resolve_approval(context)
    assert resolved.disposition == ApprovalDisposition.APPROVED
    assert resolved.candidate_id == DEMO_CANDIDATE_ID
    assert resolved.candidate_set_id == DEMO_CANDIDATE_SET_ID
    assert resolved.intention_id == DEMO_INTENTION_ID
    assert resolved.approver_id == DEMO_OPERATOR_ID
    assert operations.revalidate_plan(context).disposition == RevalidationDisposition.VALID


def test_req09_unknown_ack_is_reconciled_without_a_second_dispatch() -> None:
    operations = _Req09DemoOperations()
    context = _approved_context()

    execution = operations.execute_authorized_candidate(context)
    assert execution.disposition == ExecutionDisposition.UNKNOWN_OUTCOME
    assert operations.dispatch_attempts == 1
    assert operations.applied_effects == 1
    assert operations.world.current_snapshot.version == 1

    observation = operations.observe_and_reconcile(context)
    assert observation.disposition == ObservationDisposition.OBJECTIVE_SATISFIED

    with pytest.raises(RuntimeError, match="must not dispatch.*twice"):
        operations.execute_authorized_candidate(context)

    assert operations.dispatch_attempts == 1
    assert operations.applied_effects == 1
    assert operations.world.current_snapshot.version == 1


def test_req09_episode_is_recorded_but_not_self_verified() -> None:
    operations = _Req09DemoOperations()
    context = _approved_context()
    operations.execute_authorized_candidate(context)
    observation = operations.observe_and_reconcile(context)
    assert observation.disposition == ObservationDisposition.OBJECTIVE_SATISFIED

    result = operations.record_outcome_episode(context)
    episode = operations.episodes.load(result.episode_id)

    assert result.episode_id
    assert episode.status.value == "RECORDED"
