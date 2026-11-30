"""Production PostgreSQL composition for the supply-chain agent repositories."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from ..memory.common import MemoryScopeId
from .migration_runner import MigrationResult, PostgresMigrationRunner
from .postgres_b2 import PostgresImpasseCaseRepository
from .postgres_ledgers import PostgresActionExecutionLedger, PostgresResourceBudgetLedger
from .postgres_mechanisms import (
    PostgresB1MemoryFeatureRepository,
    PostgresB3OutcomeEvidenceRepository,
    PostgresIntentionTransitionRecorder,
    PostgresRecoveryIntentionRepository,
    PostgresRecoveryProcedureArtifactStore,
    PostgresRecoveryProcedureDraftRepository,
    PostgresUncertaintyCalibrationRepository,
)
from .postgres_memory import (
    PostgresEpisodeRepository,
    PostgresProceduralMemoryRepository,
    PostgresSemanticFactRepository,
    PostgresWorkingMemoryRepository,
)
from .postgres_runtime import (
    PostgresApprovalRepository,
    PostgresExecutionArtifactStore,
    PostgresObservationStore,
    PostgresPlannerSessionStore,
)


@dataclass(slots=True)
class PostgresPersistence:
    """Scope-bound repository bundle over one psycopg connection pool.

    This object owns the pool lifecycle. Repository instances are lightweight adapters and share
    the same pool and explicit memory scope; none stores an unscoped process-global connection.
    """

    pool: Any
    scope_id: MemoryScopeId
    migrations: MigrationResult
    working_memory: PostgresWorkingMemoryRepository
    episodes: PostgresEpisodeRepository
    semantic_facts: PostgresSemanticFactRepository
    procedural_memory: PostgresProceduralMemoryRepository
    action_ledger: PostgresActionExecutionLedger
    resource_budgets: PostgresResourceBudgetLedger
    b1_memory_features: PostgresB1MemoryFeatureRepository
    b2_impasse_cases: PostgresImpasseCaseRepository
    b2_recovery_drafts: PostgresRecoveryProcedureDraftRepository
    b2_recovery_artifacts: PostgresRecoveryProcedureArtifactStore
    b3_outcomes: PostgresB3OutcomeEvidenceRepository
    b4_intentions: PostgresRecoveryIntentionRepository
    b4_intention_transitions: PostgresIntentionTransitionRecorder
    b6_calibration_profiles: PostgresUncertaintyCalibrationRepository
    planner_sessions: PostgresPlannerSessionStore
    approvals: PostgresApprovalRepository
    observations: PostgresObservationStore
    execution_artifacts: PostgresExecutionArtifactStore

    def close(self) -> None:
        self.pool.close()

    def __enter__(self) -> PostgresPersistence:
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()


def open_postgres_persistence(
    dsn: str,
    scope_id: MemoryScopeId,
    *,
    min_size: int = 1,
    max_size: int = 10,
    apply_migrations: bool = True,
) -> PostgresPersistence:
    """Open PostgreSQL repositories and optionally apply this application's migrations.

    ``psycopg_pool`` is imported lazily so domain-only users can import the package without
    initializing database drivers. The returned object must be closed or used as a context manager.
    """
    if not isinstance(dsn, str) or not dsn.strip():
        raise ValueError("PostgreSQL DSN cannot be blank")
    if min_size < 1 or max_size < min_size:
        raise ValueError("connection pool sizes are invalid")
    from psycopg_pool import ConnectionPool

    pool = ConnectionPool(
        conninfo=dsn,
        min_size=min_size,
        max_size=max_size,
        kwargs={"autocommit": False},
        open=True,
    )
    try:
        runner = PostgresMigrationRunner(pool)
        migration_result = runner.migrate() if apply_migrations else runner.verify_current()
        return PostgresPersistence(
            pool=pool,
            scope_id=scope_id,
            migrations=migration_result,
            working_memory=PostgresWorkingMemoryRepository(pool, scope_id),
            episodes=PostgresEpisodeRepository(pool, scope_id),
            semantic_facts=PostgresSemanticFactRepository(pool, scope_id),
            procedural_memory=PostgresProceduralMemoryRepository(pool, scope_id),
            action_ledger=PostgresActionExecutionLedger(pool, scope_id),
            resource_budgets=PostgresResourceBudgetLedger(pool, scope_id),
            b1_memory_features=PostgresB1MemoryFeatureRepository(pool, scope_id),
            b2_impasse_cases=PostgresImpasseCaseRepository(pool, scope_id),
            b2_recovery_drafts=PostgresRecoveryProcedureDraftRepository(pool, scope_id),
            b2_recovery_artifacts=PostgresRecoveryProcedureArtifactStore(pool),
            b3_outcomes=PostgresB3OutcomeEvidenceRepository(pool, scope_id),
            b4_intentions=PostgresRecoveryIntentionRepository(pool, scope_id),
            b4_intention_transitions=PostgresIntentionTransitionRecorder(pool, scope_id),
            b6_calibration_profiles=PostgresUncertaintyCalibrationRepository(pool, scope_id),
            planner_sessions=PostgresPlannerSessionStore(pool, scope_id),
            approvals=PostgresApprovalRepository(pool, scope_id),
            observations=PostgresObservationStore(pool, scope_id),
            execution_artifacts=PostgresExecutionArtifactStore(pool, scope_id),
        )
    except Exception:
        pool.close()
        raise


@contextmanager
def postgres_langgraph_checkpointer(dsn: str) -> Iterator[Any]:
    """Open LangGraph's PostgreSQL checkpointer for the duration of graph execution.

    The checkpointer stores graph cursor/state only. It does not replace the CoALA repositories,
    action ledger, B6 ledger or simulated business-world system of record.
    """
    if not isinstance(dsn, str) or not dsn.strip():
        raise ValueError("PostgreSQL DSN cannot be blank")
    from langgraph.checkpoint.postgres import PostgresSaver

    with PostgresSaver.from_conn_string(dsn) as checkpointer:
        checkpointer.setup()
        yield checkpointer


@contextmanager
def postgres_cognitive_cycle_graph(operations: Any, dsn: str) -> Iterator[Any]:
    """Compile a cognitive-cycle graph with a live PostgreSQL checkpointer.

    Keep the context open for the full period in which the compiled graph may be invoked/resumed.
    """
    from ..runtime.graph import build_cognitive_cycle_graph

    with postgres_langgraph_checkpointer(dsn) as checkpointer:
        yield build_cognitive_cycle_graph(operations, checkpointer=checkpointer)
