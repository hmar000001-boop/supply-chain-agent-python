from __future__ import annotations

import os
import uuid

import pytest

pytest.importorskip("langgraph")

from supply_chain_agent.application.req09_demo import run_req09_full_graph_demo
from supply_chain_agent.persistence.composition import postgres_langgraph_checkpointer


@pytest.mark.integration
def test_req09_full_graph_interrupt_resume_uses_postgres_checkpointer() -> None:
    dsn = os.getenv("POSTGRES_DSN")
    if not dsn:
        pytest.skip("POSTGRES_DSN is not configured")

    thread_id = f"m6-req09-{uuid.uuid4()}"
    with postgres_langgraph_checkpointer(dsn) as checkpointer:
        result = run_req09_full_graph_demo(checkpointer=checkpointer, thread_id=thread_id)

    assert result.decision_status == "COMPLETED"
    assert result.paused_before_approval is True
    assert result.effects_before_approval == 0
    assert result.final_world_version == 1
    assert result.active_reservation_count == 1
    assert result.dispatch_attempts == 1
    assert result.applied_effects == 1
    assert result.observation_disposition == "OBJECTIVE_SATISFIED"
    assert result.episode_status == "RECORDED"
