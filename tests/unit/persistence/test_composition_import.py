"""Regression guard for the complete M5 PostgreSQL persistence package."""


def test_postgres_composition_and_migration_helpers_import_without_connections() -> None:
    from supply_chain_agent.persistence import (
        MigrationResult,
        PostgresMigrationRunner,
        open_postgres_persistence,
        postgres_langgraph_checkpointer,
    )
    from supply_chain_agent.persistence.migration_runner import MIGRATIONS

    assert MigrationResult is not None
    assert callable(PostgresMigrationRunner)
    assert callable(open_postgres_persistence)
    assert callable(postgres_langgraph_checkpointer)
    assert tuple(item.version for item in MIGRATIONS) == (1, 2, 3, 4, 5)
