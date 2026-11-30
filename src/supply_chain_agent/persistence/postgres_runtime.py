"""Durable planner checkpoints and host-owned runtime records."""

from __future__ import annotations

import hashlib
from typing import Any

from ..memory.common import MemoryScopeId
from .codec import dumps, loads
from .errors import PersistenceConflict, PlannerCheckpointConflict, ScopeMismatchError
from .records import (
    ApprovalStatus,
    ExecutionArtifactRecord,
    ObservationRecord,
    PersistedApproval,
    PlannerSessionCheckpoint,
)

def _check_scope(expected: str, actual: MemoryScopeId) -> None:
    if expected != actual.value:
        raise ScopeMismatchError("record belongs to a different persistence scope")


class PostgresPlannerSessionStore:
    """Revisioned, scope-qualified ToT/MCTS search-session checkpoint store."""

    def __init__(self, pool: Any, scope_id: MemoryScopeId) -> None:
        self._pool = pool
        self._scope = scope_id.value

    def save_new(self, checkpoint: PlannerSessionCheckpoint) -> None:
        _check_scope(self._scope, checkpoint.scope_id)
        if checkpoint.revision != 0:
            raise ValueError("new planner session must start at revision zero")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                """INSERT INTO planner_session
                   (scope_id,session_id,planner_id,request_fingerprint,algorithm_fingerprint,
                   revision,
                    status,counters,payload,created_at,updated_at)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb,%s,%s)
                   ON CONFLICT DO NOTHING RETURNING session_id""",
                (
                    self._scope,
                    checkpoint.session_id,
                    checkpoint.planner_id,
                    checkpoint.request_fingerprint,
                    checkpoint.algorithm_fingerprint,
                    checkpoint.revision,
                    checkpoint.status.value,
                    dumps(checkpoint.counters),
                    dumps(checkpoint),
                    checkpoint.created_at,
                    checkpoint.updated_at,
                ),
            )
            if cursor.fetchone() is None:
                raise PlannerCheckpointConflict(
                    "planner session already exists in this memory scope"
                )

    def find(
        self,
        session_id: str,
        *,
        request_fingerprint: str | None = None,
        algorithm_fingerprint: str | None = None,
    ) -> PlannerSessionCheckpoint | None:
        with self._pool.connection() as connection, connection.cursor() as cursor:
            cursor.execute(
                "SELECT payload FROM planner_session WHERE scope_id=%s AND session_id=%s",
                (self._scope, session_id),
            )
            row = cursor.fetchone()
        if row is None:
            return None
        checkpoint = loads(row[0])
        if (
            request_fingerprint is not None
            and checkpoint.request_fingerprint != request_fingerprint
        ):
            raise PlannerCheckpointConflict("planner session request fingerprint does not match")
        if (
            algorithm_fingerprint is not None
            and checkpoint.algorithm_fingerprint != algorithm_fingerprint
        ):
            raise PlannerCheckpointConflict("planner session algorithm fingerprint does not match")
        return checkpoint

    def compare_and_set(self, checkpoint: PlannerSessionCheckpoint, expected_revision: int) -> bool:
        _check_scope(self._scope, checkpoint.scope_id)
        if checkpoint.revision != expected_revision + 1:
            raise ValueError("planner session update must advance exactly one revision")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                """UPDATE planner_session
                   SET revision=%s,status=%s,counters=%s::jsonb,payload=%s::jsonb,updated_at=%s
                   WHERE scope_id=%s AND session_id=%s AND revision=%s AND planner_id=%s
                     AND request_fingerprint=%s AND algorithm_fingerprint=%s AND created_at=%s
                     AND updated_at<=%s
                   RETURNING session_id""",
                (
                    checkpoint.revision,
                    checkpoint.status.value,
                    dumps(checkpoint.counters),
                    dumps(checkpoint),
                    checkpoint.updated_at,
                    self._scope,
                    checkpoint.session_id,
                    expected_revision,
                    checkpoint.planner_id,
                    checkpoint.request_fingerprint,
                    checkpoint.algorithm_fingerprint,
                    checkpoint.created_at,
                    checkpoint.updated_at,
                ),
            )
            return cursor.fetchone() is not None


class PostgresApprovalRepository:
    """Persistent host-approval records bound to an exact plan and intention version."""

    _TERMINAL = frozenset(
        {
            ApprovalStatus.APPROVED,
            ApprovalStatus.DENIED,
            ApprovalStatus.EXPIRED,
            ApprovalStatus.REVOKED,
        }
    )

    def __init__(self, pool: Any, scope_id: MemoryScopeId) -> None:
        self._pool = pool
        self._scope = scope_id.value

    def save_new(self, approval: PersistedApproval) -> None:
        _check_scope(self._scope, approval.scope_id)
        if approval.status != ApprovalStatus.PENDING or approval.revision != 0:
            raise ValueError("new approval must be PENDING at revision zero")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                """INSERT INTO runtime_approval
                   (scope_id,approval_id,execution_id,candidate_set_id,candidate_id,intention_id,
                    intention_version,status,revision,expires_at,created_at,decided_at,payload)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb)
                   ON CONFLICT DO NOTHING RETURNING approval_id""",
                self._columns(approval),
            )
            if cursor.fetchone() is None:
                raise PersistenceConflict("approval identifier already exists in this scope")

    def find(self, approval_id: str) -> PersistedApproval | None:
        with self._pool.connection() as connection, connection.cursor() as cursor:
            cursor.execute(
                "SELECT payload FROM runtime_approval WHERE scope_id=%s AND approval_id=%s",
                (self._scope, approval_id),
            )
            row = cursor.fetchone()
        return loads(row[0]) if row else None

    def compare_and_set(
        self, approval_id: str, expected_revision: int, replacement: PersistedApproval
    ) -> bool:
        _check_scope(self._scope, replacement.scope_id)
        if replacement.approval_id != approval_id or replacement.revision != expected_revision + 1:
            raise ValueError("approval update must preserve identity and advance one revision")
        if replacement.status not in self._TERMINAL:
            raise ValueError("approval can only transition from PENDING to a terminal decision")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                """UPDATE runtime_approval SET status=%s,revision=%s,decided_at=%s,payload=%s::jsonb
                   WHERE scope_id=%s AND approval_id=%s AND revision=%s AND status='PENDING'
                     AND execution_id=%s AND candidate_set_id=%s AND candidate_id=%s
                     AND intention_id=%s AND intention_version=%s
                     AND expires_at=%s AND created_at=%s
                   RETURNING approval_id""",
                (
                    replacement.status.value,
                    replacement.revision,
                    replacement.decided_at,
                    dumps(replacement),
                    self._scope,
                    approval_id,
                    expected_revision,
                    replacement.execution_id,
                    replacement.candidate_set_id,
                    replacement.candidate_id,
                    replacement.intention_id,
                    replacement.intention_version,
                    replacement.expires_at,
                    replacement.created_at,
                ),
            )
            return cursor.fetchone() is not None

    @staticmethod
    def _columns(value: PersistedApproval) -> tuple[Any, ...]:
        return (
            value.scope_id.value,
            value.approval_id,
            value.execution_id,
            value.candidate_set_id,
            value.candidate_id,
            value.intention_id,
            value.intention_version,
            value.status.value,
            value.revision,
            value.expires_at,
            value.created_at,
            value.decided_at,
            dumps(value),
        )


class PostgresObservationStore:
    """Idempotent, scope-bound external observation records used for outcome reconciliation."""

    def __init__(self, pool: Any, scope_id: MemoryScopeId) -> None:
        self._pool = pool
        self._scope = scope_id.value

    def save(self, observation: ObservationRecord) -> ObservationRecord:
        _check_scope(self._scope, observation.scope_id)
        if payload_fingerprint(observation.observation) != observation.fingerprint:
            raise ValueError("observation fingerprint does not match its canonical payload")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                """INSERT INTO external_observation
                   (scope_id,observation_id,execution_id,payload_fingerprint,payload,observed_at)
                   VALUES (%s,%s,%s,%s,%s::jsonb,%s)
                   ON CONFLICT DO NOTHING RETURNING payload""",
                (
                    self._scope,
                    observation.observation_id,
                    observation.execution_id,
                    observation.fingerprint,
                    dumps(observation),
                    observation.observed_at,
                ),
            )
            row = cursor.fetchone()
            if row is not None:
                return loads(row[0])
            cursor.execute(
                "SELECT payload,payload_fingerprint FROM external_observation "
                "WHERE scope_id=%s AND observation_id=%s FOR UPDATE",
                (self._scope, observation.observation_id),
            )
            existing = cursor.fetchone()
            if existing is None or str(existing[1]).strip() != observation.fingerprint:
                raise PersistenceConflict("observation ID was reused with different content")
            value = loads(existing[0])
            if value != observation:
                raise PersistenceConflict(
                    "observation ID fingerprint collision or payload mismatch"
                )
            return value

    def find(self, observation_id: str) -> ObservationRecord | None:
        with self._pool.connection() as connection, connection.cursor() as cursor:
            cursor.execute(
                "SELECT payload FROM external_observation WHERE scope_id=%s AND observation_id=%s",
                (self._scope, observation_id),
            )
            row = cursor.fetchone()
        return loads(row[0]) if row else None

    def for_execution(self, execution_id: str, limit: int = 100) -> tuple[ObservationRecord, ...]:
        if limit < 1 or limit > 1000:
            raise ValueError("observation query limit must be in [1,1000]")
        with self._pool.connection() as connection, connection.cursor() as cursor:
            cursor.execute(
                """SELECT payload FROM external_observation WHERE scope_id=%s AND execution_id=%s
                   ORDER BY observed_at DESC,observation_id DESC LIMIT %s""",
                (self._scope, execution_id, limit),
            )
            return tuple(loads(row[0]) for row in cursor.fetchall())


class PostgresExecutionArtifactStore:
    """Immutable-by-identity store for runtime decision, approval and execution artifacts."""

    def __init__(self, pool: Any, scope_id: MemoryScopeId) -> None:
        self._pool = pool
        self._scope = scope_id.value

    def save(self, artifact: ExecutionArtifactRecord) -> ExecutionArtifactRecord:
        _check_scope(self._scope, artifact.scope_id)
        if payload_fingerprint(artifact.payload) != artifact.fingerprint:
            raise ValueError("execution artifact fingerprint does not match its canonical payload")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                """INSERT INTO runtime_execution_artifact
                   (scope_id,artifact_id,execution_id,artifact_kind,payload_fingerprint,payload,
                   created_at)
                   VALUES (%s,%s,%s,%s,%s,%s::jsonb,%s)
                   ON CONFLICT DO NOTHING RETURNING payload""",
                (
                    self._scope,
                    artifact.artifact_id,
                    artifact.execution_id,
                    artifact.kind,
                    artifact.fingerprint,
                    dumps(artifact),
                    artifact.created_at,
                ),
            )
            row = cursor.fetchone()
            if row is not None:
                return loads(row[0])
            cursor.execute(
                "SELECT payload,payload_fingerprint FROM runtime_execution_artifact "
                "WHERE scope_id=%s AND artifact_id=%s FOR UPDATE",
                (self._scope, artifact.artifact_id),
            )
            existing = cursor.fetchone()
            if existing is None or str(existing[1]).strip() != artifact.fingerprint:
                raise PersistenceConflict("runtime artifact ID was reused with different content")
            value = loads(existing[0])
            if value != artifact:
                raise PersistenceConflict("runtime artifact payload differs for an existing ID")
            return value

    def find(self, artifact_id: str) -> ExecutionArtifactRecord | None:
        with self._pool.connection() as connection, connection.cursor() as cursor:
            cursor.execute(
                (
                    "SELECT payload FROM runtime_execution_artifact WHERE scope_id=%s AND "
                    "artifact_id=%s"
                ),
                (self._scope, artifact_id),
            )
            row = cursor.fetchone()
        return loads(row[0]) if row else None


def payload_fingerprint(value: Any) -> str:
    """Stable SHA-256 over the persistence codec's canonical JSON representation."""
    return hashlib.sha256(dumps(value).encode("utf-8")).hexdigest()
