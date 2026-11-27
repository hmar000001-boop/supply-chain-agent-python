"""PostgreSQL-backed interrupt/resume test for the LangGraph checkpointer adapter."""

from __future__ import annotations

import os
import uuid

import pytest
from langgraph.types import Command
from langgraph.checkpoint.postgres import PostgresSaver

from tests.unit.test_langgraph_proof_of_fit import ApprovalState, build_approval_graph


@pytest.mark.integration
def test_postgres_checkpoint_survives_saver_and_graph_reconstruction() -> None:
    dsn = os.getenv("POSTGRES_DSN")
    if not dsn:
        pytest.skip("POSTGRES_DSN is not configured")

    thread_id = f"m0-{uuid.uuid4()}"
    config = {"configurable": {"thread_id": thread_id}}
    initial: ApprovalState = {
        "request_id": "REQ-POSTGRES-01",
        "candidate_reference": "candidate-pg-1",
        "effect_count": 0,
    }

    # First host: persist a graph interrupted before dispatch, then close its checkpointer.
    with PostgresSaver.from_conn_string(dsn) as first_saver:
        first_saver.setup()
        first_graph = build_approval_graph(checkpointer=first_saver)
        paused = first_graph.invoke(initial, config)
        assert "__interrupt__" in paused
        assert paused.get("effect_count", 0) == 0

    # Replacement host: a newly constructed saver and graph must recover the same thread.
    with PostgresSaver.from_conn_string(dsn) as replacement_saver:
        replacement_graph = build_approval_graph(checkpointer=replacement_saver)
        recovered = replacement_graph.get_state(config)
        assert recovered.values["request_id"] == "REQ-POSTGRES-01"
        assert recovered.values.get("effect_count", 0) == 0

        completed = replacement_graph.invoke(Command(resume={"approved": True}), config)

    assert completed["status"] == "APPLIED"
    assert completed["effect_count"] == 1
