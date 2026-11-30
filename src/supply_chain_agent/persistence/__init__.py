"""PostgreSQL persistence adapters and composition for the supply-chain agent."""

from .composition import (
    PostgresPersistence,
    open_postgres_persistence,
    postgres_cognitive_cycle_graph,
    postgres_langgraph_checkpointer,
)
from .errors import (
    ActionLedgerConflict,
    MigrationChecksumError,
    MigrationError,
    PersistenceConflict,
    PersistenceError,
    PlannerCheckpointConflict,
    ScopeMismatchError,
    UnsupportedSchemaVersion,
)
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
    payload_fingerprint,
)
from .records import (
    ApprovalStatus,
    ExecutionArtifactRecord,
    ObservationRecord,
    PersistedApproval,
    PlannerSessionCheckpoint,
    PlannerSessionStatus,
)

__all__ = [
    "ActionLedgerConflict",
    "ApprovalStatus",
    "ExecutionArtifactRecord",
    "MigrationChecksumError",
    "MigrationError",
    "MigrationResult",
    "ObservationRecord",
    "PersistedApproval",
    "PersistenceConflict",
    "PersistenceError",
    "PlannerCheckpointConflict",
    "PlannerSessionCheckpoint",
    "PlannerSessionStatus",
    "PostgresActionExecutionLedger",
    "PostgresApprovalRepository",
    "PostgresB1MemoryFeatureRepository",
    "PostgresB3OutcomeEvidenceRepository",
    "PostgresEpisodeRepository",
    "PostgresExecutionArtifactStore",
    "PostgresImpasseCaseRepository",
    "PostgresIntentionTransitionRecorder",
    "PostgresMigrationRunner",
    "PostgresObservationStore",
    "PostgresPersistence",
    "PostgresPlannerSessionStore",
    "PostgresProceduralMemoryRepository",
    "PostgresRecoveryIntentionRepository",
    "PostgresRecoveryProcedureArtifactStore",
    "PostgresRecoveryProcedureDraftRepository",
    "PostgresResourceBudgetLedger",
    "PostgresSemanticFactRepository",
    "PostgresUncertaintyCalibrationRepository",
    "PostgresWorkingMemoryRepository",
    "ScopeMismatchError",
    "UnsupportedSchemaVersion",
    "open_postgres_persistence",
    "payload_fingerprint",
    "postgres_cognitive_cycle_graph",
    "postgres_langgraph_checkpointer",
]
