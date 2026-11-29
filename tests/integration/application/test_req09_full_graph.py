from __future__ import annotations

import pytest

pytest.importorskip("langgraph")

from supply_chain_agent.application.req09_demo import run_req09_full_graph_demo


def test_req09_approval_lost_ack_and_reconciliation_end_to_end() -> None:
    result = run_req09_full_graph_demo()
    assert result.decision_status == "COMPLETED"
    assert result.paused_before_approval is True
    assert result.effects_before_approval == 0
    assert result.final_world_version == 1
    assert result.active_reservation_count == 1
    assert result.dispatch_attempts == 1
    assert result.applied_effects == 1
    assert result.observation_disposition == "OBJECTIVE_SATISFIED"
    assert result.episode_status == "RECORDED"
    assert any("UNKNOWN_OUTCOME" in event for event in result.graph_events)
    assert any("outcome-episode-recorded-unverified" in event for event in result.graph_events)
