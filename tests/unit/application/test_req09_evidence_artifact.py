from __future__ import annotations

import json

import pytest

from supply_chain_agent.application.req09_demo import Req09DemoResult, write_req09_evidence


def _result(*, episode_is_trusted: bool = False) -> Req09DemoResult:
    return Req09DemoResult(
        decision_status="COMPLETED",
        paused_before_approval=True,
        effects_before_approval=0,
        final_world_version=1,
        active_reservation_count=1,
        dispatch_attempts=1,
        applied_effects=1,
        observation_disposition="OBJECTIVE_SATISFIED",
        episode_id="episode-req09",
        episode_status="RECORDED",
        graph_events=(
            "approval-requested",
            "UNKNOWN_OUTCOME",
            "outcome-episode-recorded-unverified",
        ),
        action_id="supply-chain.simulate.command",
        idempotency_key="req09-idempotency-key",
        operation_id="operation-req09",
        result_reference="simulator-result-1",
        approval_id="approval-req09",
        approver_id="demo-operator",
        candidate_id="candidate-req09",
        candidate_set_id="candidate-set-req09",
        intention_id="intention-req09",
        intention_version=1,
        episode_is_trusted=episode_is_trusted,
    )


def test_req09_evidence_writer_persists_provenance_and_nonproduction_limits(tmp_path) -> None:
    output = write_req09_evidence(
        _result(), tmp_path / "nested" / "req09.json", source_revision="test-commit-123"
    )

    document = json.loads(output.read_text(encoding="utf-8"))
    assert document["schema"] == "req09-full-graph-evidence-v1"
    assert document["source_revision"] == "test-commit-123"
    assert document["scenario_id"] == "REQ-09"
    assert document["effect_boundary"] == "SIMULATED_ONLY"
    assert document["production_deployment_claim"] is False
    assert document["trust_boundary"]["approval_before_effect"] is True
    assert document["trust_boundary"]["blind_retry_performed"] is False
    assert document["trust_boundary"]["episode_trusted"] is False
    assert document["result"]["operation_id"] == "operation-req09"
    assert document["result"]["dispatch_attempts"] == 1


def test_req09_evidence_writer_rejects_self_verified_episode_and_unpinned_revision(
    tmp_path,
) -> None:
    with pytest.raises(ValueError, match="must not promote"):
        write_req09_evidence(
            _result(episode_is_trusted=True), tmp_path / "req09.json", source_revision="abc"
        )
    with pytest.raises(ValueError, match="source_revision cannot be blank"):
        write_req09_evidence(_result(), tmp_path / "req09.json", source_revision="  ")


def test_req09_evidence_writer_rejects_an_incomplete_or_unsafe_result(tmp_path) -> None:
    from dataclasses import replace

    unsafe = replace(_result(), dispatch_attempts=2)
    with pytest.raises(ValueError, match="required safety invariants"):
        write_req09_evidence(unsafe, tmp_path / "req09.json", source_revision="abc")
