"""Regression guard for the M5 PostgreSQL composition public module."""


def test_postgres_composition_helpers_are_importable_without_opening_connections() -> None:
    from supply_chain_agent.persistence.composition import (
        open_postgres_persistence,
        postgres_langgraph_checkpointer,
    )

    assert callable(open_postgres_persistence)
    assert callable(postgres_langgraph_checkpointer)
