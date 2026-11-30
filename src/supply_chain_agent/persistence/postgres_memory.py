"""PostgreSQL adapters for the four CoALA memory repository protocols."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from typing import Any

from ..memory.common import (
    MemoryConflictError,
    MemoryNotFoundError,
    MemoryScopeId,
    MemoryVersionConflictError,
)
from ..memory.episodic import Episode, EpisodeQuery, _episode_fingerprint
from ..memory.procedural import ProcedureStatus, ProcedureVersion
from ..memory.semantic import FactStatus, SemanticFact, SemanticFactQuery
from ..memory.working import WorkingMemorySnapshot
from .codec import dumps, loads
from .errors import ScopeMismatchError

def _ensure_scope(expected: str, actual: MemoryScopeId) -> None:
    if expected != actual.value:
        raise ScopeMismatchError("record belongs to a different configured persistence scope")


def _payload(value: Any) -> Any:
    return loads(value)


def _not_found_or_conflict(
    cursor: Any,
    table: str,
    id_column: str,
    scope: str,
    identity: str,
    label: str,
    revision_column: str | None = None,
    expected: int | None = None,
) -> None:
    sql = (
        f"SELECT {revision_column or id_column} FROM {table} "
        f"WHERE scope_id = %s AND {id_column} = %s"
    )
    cursor.execute(sql, (scope, identity))
    row = cursor.fetchone()
    if row is None:
        raise MemoryNotFoundError(f"{label} not found: {identity}")
    if revision_column is not None:
        raise MemoryVersionConflictError(f"{label} revision is {row[0]}, expected {expected}")
    raise MemoryConflictError(f"{label} already exists: {identity}")


class PostgresWorkingMemoryRepository:
    def __init__(self, pool: Any, scope_id: MemoryScopeId) -> None:
        self._pool = pool
        self._scope = scope_id.value

    def find_by_id(self, memory_id: str) -> WorkingMemorySnapshot | None:
        with self._pool.connection() as connection, connection.cursor() as cursor:
            cursor.execute(
                "SELECT payload FROM coala_working_memory WHERE scope_id=%s AND memory_id=%s",
                (self._scope, memory_id),
            )
            row = cursor.fetchone()
        return _payload(row[0]) if row else None

    def insert(self, snapshot: WorkingMemorySnapshot) -> None:
        _ensure_scope(self._scope, snapshot.scope_id)
        if snapshot.version != 0:
            raise ValueError("new working memory must start at version zero")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                """INSERT INTO coala_working_memory
                   (scope_id,memory_id,version,created_at,updated_at,expires_at,payload)
                   VALUES (%s,%s,%s,%s,%s,%s,%s::jsonb) ON CONFLICT DO NOTHING RETURNING
                   memory_id""",
                (
                    self._scope,
                    snapshot.id,
                    snapshot.version,
                    snapshot.created_at,
                    snapshot.updated_at,
                    snapshot.expires_at,
                    dumps(snapshot),
                ),
            )
            if cursor.fetchone() is None:
                _not_found_or_conflict(
                    cursor,
                    "coala_working_memory",
                    "memory_id",
                    self._scope,
                    snapshot.id,
                    "working memory",
                )

    def compare_and_set(self, snapshot: WorkingMemorySnapshot, expected_version: int) -> None:
        _ensure_scope(self._scope, snapshot.scope_id)
        if snapshot.version != expected_version + 1:
            raise ValueError("working-memory update must advance exactly one version")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                """UPDATE coala_working_memory SET version=%s,updated_at=%s,expires_at=%s,
    payload=%s::jsonb
                   WHERE scope_id=%s AND memory_id=%s AND version=%s RETURNING memory_id""",
                (
                    snapshot.version,
                    snapshot.updated_at,
                    snapshot.expires_at,
                    dumps(snapshot),
                    self._scope,
                    snapshot.id,
                    expected_version,
                ),
            )
            if cursor.fetchone() is None:
                _not_found_or_conflict(
                    cursor,
                    "coala_working_memory",
                    "memory_id",
                    self._scope,
                    snapshot.id,
                    "working memory",
                    "version",
                    expected_version,
                )

    def delete_expired(self, at: datetime) -> int:
        if at.tzinfo is None or at.utcoffset() is None:
            raise ValueError("expiry cutoff must be timezone-aware")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                "DELETE FROM coala_working_memory WHERE scope_id=%s AND expires_at<=%s",
                (self._scope, at),
            )
            return cursor.rowcount


class PostgresEpisodeRepository:
    def __init__(self, pool: Any, scope_id: MemoryScopeId) -> None:
        self._pool = pool
        self._scope = scope_id.value

    def find_by_id(self, episode_id: str) -> Episode | None:
        with self._pool.connection() as connection, connection.cursor() as cursor:
            cursor.execute(
                "SELECT payload FROM coala_episode WHERE scope_id=%s AND episode_id=%s",
                (self._scope, episode_id),
            )
            row = cursor.fetchone()
        return _payload(row[0]) if row else None

    def insert(self, episode: Episode) -> Episode:
        _ensure_scope(self._scope, episode.scope_id)
        fingerprint = _episode_fingerprint(episode)
        entity_keys = [f"{item.entity_type}:{item.entity_id}" for item in episode.entities]
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                """INSERT INTO coala_episode
                   (scope_id,episode_id,version,status,completed_at,recorded_at,verified_at,
                   superseded_at,
                    retention_until,idempotency_key,payload_fingerprint,entity_keys,payload)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb)
                   ON CONFLICT DO NOTHING RETURNING payload""",
                (
                    self._scope,
                    episode.id,
                    episode.version,
                    episode.status.value,
                    episode.completed_at,
                    episode.recorded_at,
                    episode.verified_at,
                    episode.superseded_at,
                    episode.retention_until,
                    episode.idempotency_key,
                    fingerprint,
                    entity_keys,
                    dumps(episode),
                ),
            )
            inserted = cursor.fetchone()
            if inserted is not None:
                return _payload(inserted[0])
            if episode.idempotency_key:
                cursor.execute(
                    """SELECT payload,payload_fingerprint FROM coala_episode
                       WHERE scope_id=%s AND idempotency_key=%s FOR UPDATE""",
                    (self._scope, episode.idempotency_key),
                )
                existing = cursor.fetchone()
                if existing is not None:
                    if str(existing[1]).strip() != fingerprint:
                        raise MemoryConflictError(
                            "episode idempotency key was reused for different content"
                        )
                    return _payload(existing[0])
            _not_found_or_conflict(
                cursor, "coala_episode", "episode_id", self._scope, episode.id, "episode"
            )
        raise AssertionError("unreachable")

    def compare_and_set(self, episode: Episode, expected_version: int) -> Episode:
        _ensure_scope(self._scope, episode.scope_id)
        if episode.version != expected_version + 1:
            raise ValueError("episode lifecycle update must advance exactly one version")
        entity_keys = [f"{item.entity_type}:{item.entity_id}" for item in episode.entities]
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                """UPDATE coala_episode SET version=%s,status=%s,verified_at=%s,superseded_at=%s,
                   retention_until=%s,entity_keys=%s,payload=%s::jsonb
                   WHERE scope_id=%s AND episode_id=%s AND version=%s RETURNING payload""",
                (
                    episode.version,
                    episode.status.value,
                    episode.verified_at,
                    episode.superseded_at,
                    episode.retention_until,
                    entity_keys,
                    dumps(episode),
                    self._scope,
                    episode.id,
                    expected_version,
                ),
            )
            row = cursor.fetchone()
            if row is not None:
                return _payload(row[0])
            _not_found_or_conflict(
                cursor,
                "coala_episode",
                "episode_id",
                self._scope,
                episode.id,
                "episode",
                "version",
                expected_version,
            )
        raise AssertionError("unreachable")

    def find_verified(self, query: EpisodeQuery) -> tuple[Episode, ...]:
        _ensure_scope(self._scope, query.scope_id)
        entity_key = (
            None if query.entity is None else f"{query.entity.entity_type}:{query.entity.entity_id}"
        )
        sql = """SELECT payload FROM coala_episode
                 WHERE scope_id=%s AND status IN ('VERIFIED','SUPERSEDED') AND verified_at<=%s
                   AND (status='VERIFIED' OR superseded_at>%s)"""
        parameters: list[Any] = [self._scope, query.known_at, query.known_at]
        if entity_key is not None:
            sql += " AND entity_keys @> ARRAY[%s]::text[]"
            parameters.append(entity_key)
        sql += " ORDER BY completed_at DESC,episode_id DESC LIMIT %s"
        parameters.append(query.limit)
        with self._pool.connection() as connection, connection.cursor() as cursor:
            cursor.execute(sql, parameters)
            return tuple(_payload(row[0]) for row in cursor.fetchall())

    def delete_expired_unverified(self, at: datetime) -> int:
        if at.tzinfo is None or at.utcoffset() is None:
            raise ValueError("retention cutoff must be timezone-aware")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                (
                    "DELETE FROM coala_episode WHERE scope_id=%s AND status='RECORDED' AND "
                    "retention_until<=%s"
                ),
                (self._scope, at),
            )
            return cursor.rowcount


class PostgresSemanticFactRepository:
    def __init__(self, pool: Any, scope_id: MemoryScopeId) -> None:
        self._pool = pool
        self._scope = scope_id.value

    def find_by_id(self, fact_id: str) -> SemanticFact | None:
        with self._pool.connection() as connection, connection.cursor() as cursor:
            cursor.execute(
                "SELECT payload FROM coala_semantic_fact WHERE scope_id=%s AND fact_id=%s",
                (self._scope, fact_id),
            )
            row = cursor.fetchone()
        return _payload(row[0]) if row else None

    def insert(self, fact: SemanticFact) -> SemanticFact:
        _ensure_scope(self._scope, fact.scope_id)
        if fact.status != FactStatus.PROPOSED or fact.revision != 0:
            raise ValueError("only a new proposed semantic fact can be inserted")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            self._lock_fact_key(cursor, fact)
            cursor.execute(
                """INSERT INTO coala_semantic_fact
                   (scope_id,fact_id,revision,status,entity_type,entity_id,predicate,valid_from,
                   valid_to,
                    recorded_at,activated_at,superseded_at,payload)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb)
                   ON CONFLICT DO NOTHING RETURNING payload""",
                (
                    self._scope,
                    fact.id,
                    fact.revision,
                    fact.status.value,
                    fact.entity.entity_type,
                    fact.entity.entity_id,
                    fact.predicate,
                    fact.valid_from,
                    fact.valid_to,
                    fact.recorded_at,
                    fact.activated_at,
                    fact.superseded_at,
                    dumps(fact),
                ),
            )
            row = cursor.fetchone()
            if row is None:
                _not_found_or_conflict(
                    cursor, "coala_semantic_fact", "fact_id", self._scope, fact.id, "semantic fact"
                )
            return _payload(row[0])

    def compare_and_set(self, fact: SemanticFact, expected_revision: int) -> SemanticFact:
        _ensure_scope(self._scope, fact.scope_id)
        if fact.revision != expected_revision + 1:
            raise ValueError("semantic fact lifecycle update must advance one revision")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            self._lock_fact_key(cursor, fact)
            if fact.status == FactStatus.ACTIVE:
                self._ensure_no_active_overlap(cursor, fact, replacing_id=fact.id)
            cursor.execute(
                """UPDATE coala_semantic_fact SET revision=%s,status=%s,activated_at=%s,
    superseded_at=%s,
                   payload=%s::jsonb WHERE scope_id=%s AND fact_id=%s AND revision=%s RETURNING
                   payload""",
                (
                    fact.revision,
                    fact.status.value,
                    fact.activated_at,
                    fact.superseded_at,
                    dumps(fact),
                    self._scope,
                    fact.id,
                    expected_revision,
                ),
            )
            row = cursor.fetchone()
            if row is not None:
                return _payload(row[0])
            _not_found_or_conflict(
                cursor,
                "coala_semantic_fact",
                "fact_id",
                self._scope,
                fact.id,
                "semantic fact",
                "revision",
                expected_revision,
            )
        raise AssertionError("unreachable")

    def revise_timeline(
        self,
        old_fact: SemanticFact,
        expected_revision: int,
        segments: tuple[SemanticFact, ...],
        reviewer: str,
        review_evidence: Any,
        at: datetime,
    ) -> tuple[SemanticFact, ...]:
        _ensure_scope(self._scope, old_fact.scope_id)
        if not segments:
            raise ValueError("timeline replacement requires at least one proposed segment")
        if len({item.id for item in segments}) != len(segments):
            raise MemoryConflictError("timeline replacement repeats a fact identifier")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            self._lock_fact_key(cursor, old_fact)
            cursor.execute(
                (
                    "SELECT payload FROM coala_semantic_fact WHERE scope_id=%s AND fact_id=%s "
                    "FOR UPDATE"
                ),
                (self._scope, old_fact.id),
            )
            current_row = cursor.fetchone()
            if current_row is None:
                raise MemoryNotFoundError(f"semantic fact not found: {old_fact.id}")
            current = _payload(current_row[0])
            if current.revision != expected_revision:
                raise MemoryVersionConflictError(
                    "semantic fact changed before timeline replacement"
                )
            staged: list[SemanticFact] = []
            for segment in segments:
                cursor.execute(
                    (
                        "SELECT payload FROM coala_semantic_fact WHERE scope_id=%s AND "
                        "fact_id=%s FOR UPDATE"
                    ),
                    (self._scope, segment.id),
                )
                row = cursor.fetchone()
                if row is None:
                    raise MemoryNotFoundError(f"proposed timeline segment not found: {segment.id}")
                found = _payload(row[0])
                if found.revision != segment.revision or found.status != FactStatus.PROPOSED:
                    raise MemoryVersionConflictError(f"timeline segment changed: {segment.id}")
                active = replace(
                    found,
                    status=FactStatus.ACTIVE,
                    revision=found.revision + 1,
                    activated_at=at,
                    activated_by=reviewer,
                    activation_evidence=review_evidence,
                    supersedes_id=current.id,
                )
                self._ensure_no_active_overlap(cursor, active, replacing_id=current.id)
                staged.append(active)
            superseded = replace(
                current,
                status=FactStatus.SUPERSEDED,
                revision=current.revision + 1,
                superseded_at=at,
            )
            self._update_fact(cursor, superseded, expected_revision)
            for active in staged:
                self._update_fact(cursor, active, active.revision - 1)
            return tuple(staged)

    def find_active(self, query: SemanticFactQuery) -> tuple[SemanticFact, ...]:
        _ensure_scope(self._scope, query.scope_id)
        entity = query.entity
        sql = """SELECT payload FROM coala_semantic_fact
                 WHERE scope_id=%s AND entity_type=%s AND entity_id=%s
                   AND status IN ('ACTIVE','SUPERSEDED') AND activated_at<=%s
                   AND (status='ACTIVE' OR superseded_at>%s)
                   AND valid_from<=%s AND (valid_to IS NULL OR valid_to>%s)"""
        parameters: list[Any] = [
            self._scope,
            entity.entity_type,
            entity.entity_id,
            query.known_at,
            query.known_at,
            query.valid_at,
            query.valid_at,
        ]
        if query.predicate is not None:
            sql += " AND predicate=%s"
            parameters.append(query.predicate)
        sql += " ORDER BY valid_from DESC,activated_at DESC,fact_id DESC LIMIT %s"
        parameters.append(query.limit)
        with self._pool.connection() as connection, connection.cursor() as cursor:
            cursor.execute(sql, parameters)
            return tuple(_payload(row[0]) for row in cursor.fetchall())

    def delete_superseded_before(self, at: datetime, cutoff: datetime) -> int:
        if any(value.tzinfo is None or value.utcoffset() is None for value in (at, cutoff)):
            raise ValueError("semantic retention times must be timezone-aware")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                """DELETE FROM coala_semantic_fact WHERE scope_id=%s AND status='SUPERSEDED'
                   AND superseded_at<=%s AND recorded_at<=%s""",
                (self._scope, cutoff, at),
            )
            return cursor.rowcount

    def _lock_fact_key(self, cursor: Any, fact: SemanticFact) -> None:
        key = f"{self._scope}:{fact.entity.entity_type}:{fact.entity.entity_id}:{fact.predicate}"
        cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (key,))

    def _ensure_no_active_overlap(
        self, cursor: Any, candidate: SemanticFact, replacing_id: str | None
    ) -> None:
        if candidate.status != FactStatus.ACTIVE:
            return
        cursor.execute(
            """SELECT payload FROM coala_semantic_fact WHERE scope_id=%s AND entity_type=%s
               AND entity_id=%s AND predicate=%s AND status='ACTIVE' AND fact_id<>%s FOR UPDATE""",
            (
                self._scope,
                candidate.entity.entity_type,
                candidate.entity.entity_id,
                candidate.predicate,
                replacing_id or "",
            ),
        )
        for row in cursor.fetchall():
            existing = _payload(row[0])
            starts_before_end = (
                candidate.valid_to is None or existing.valid_from < candidate.valid_to
            )
            ends_after_start = existing.valid_to is None or candidate.valid_from < existing.valid_to
            if starts_before_end and ends_after_start:
                raise MemoryConflictError(
                    "overlapping active semantic facts require explicit timeline revision"
                )

    def _update_fact(self, cursor: Any, fact: SemanticFact, expected_revision: int) -> None:
        cursor.execute(
            """UPDATE coala_semantic_fact SET revision=%s,status=%s,activated_at=%s,
    superseded_at=%s,
               payload=%s::jsonb WHERE scope_id=%s AND fact_id=%s AND revision=%s RETURNING
               fact_id""",
            (
                fact.revision,
                fact.status.value,
                fact.activated_at,
                fact.superseded_at,
                dumps(fact),
                self._scope,
                fact.id,
                expected_revision,
            ),
        )
        if cursor.fetchone() is None:
            raise MemoryVersionConflictError(
                f"semantic fact changed during timeline update: {fact.id}"
            )


class PostgresProceduralMemoryRepository:
    def __init__(self, pool: Any, scope_id: MemoryScopeId) -> None:
        self._pool = pool
        self._scope = scope_id.value

    def stage(self, draft: ProcedureVersion) -> ProcedureVersion:
        _ensure_scope(self._scope, draft.scope_id)
        if draft.status != ProcedureStatus.DRAFT or draft.lifecycle_revision != 0:
            raise ValueError("only a new DRAFT procedure can be staged")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            self._lock_key(cursor, draft.procedure_key)
            cursor.execute(
                (
                    "SELECT procedure_id,version_number FROM coala_procedural_version WHERE "
                    "scope_id=%s AND procedure_key=%s ORDER BY version_number FOR UPDATE"
                ),
                (self._scope, draft.procedure_key),
            )
            versions = cursor.fetchall()
            expected_number = len(versions) + 1
            expected_predecessor = str(versions[-1][0]) if versions else None
            if (
                draft.version_number != expected_number
                or draft.predecessor_id != expected_predecessor
            ):
                raise MemoryConflictError(
                    "procedure version sequence or predecessor is inconsistent"
                )
            digest = draft.artifact.sha256
            cursor.execute(
                """INSERT INTO coala_procedural_version
                   (scope_id,procedure_id,procedure_key,version_number,lifecycle_revision,status,
                    activated_at,retired_at,artifact_sha256,payload)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb)
                   ON CONFLICT DO NOTHING RETURNING payload""",
                (
                    self._scope,
                    draft.id,
                    draft.procedure_key,
                    draft.version_number,
                    draft.lifecycle_revision,
                    draft.status.value,
                    draft.activated_at,
                    draft.retired_at,
                    digest,
                    dumps(draft),
                ),
            )
            row = cursor.fetchone()
            if row is None:
                raise MemoryConflictError("procedure identifier or version already exists")
            return _payload(row[0])

    def find_by_id(self, procedure_id: str) -> ProcedureVersion | None:
        with self._pool.connection() as connection, connection.cursor() as cursor:
            cursor.execute(
                (
                    "SELECT payload FROM coala_procedural_version WHERE scope_id=%s AND "
                    "procedure_id=%s"
                ),
                (self._scope, procedure_id),
            )
            row = cursor.fetchone()
        return _payload(row[0]) if row else None

    def compare_and_set(
        self, procedure: ProcedureVersion, expected_revision: int
    ) -> ProcedureVersion:
        _ensure_scope(self._scope, procedure.scope_id)
        if procedure.lifecycle_revision != expected_revision + 1:
            raise ValueError("procedure lifecycle transition must advance exactly one revision")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                """UPDATE coala_procedural_version SET lifecycle_revision=%s,status=%s,
    activated_at=%s,
                   retired_at=%s,payload=%s::jsonb WHERE scope_id=%s AND procedure_id=%s
                   AND lifecycle_revision=%s RETURNING payload""",
                (
                    procedure.lifecycle_revision,
                    procedure.status.value,
                    procedure.activated_at,
                    procedure.retired_at,
                    dumps(procedure),
                    self._scope,
                    procedure.id,
                    expected_revision,
                ),
            )
            row = cursor.fetchone()
            if row is not None:
                return _payload(row[0])
            _not_found_or_conflict(
                cursor,
                "coala_procedural_version",
                "procedure_id",
                self._scope,
                procedure.id,
                "procedure",
                "lifecycle_revision",
                expected_revision,
            )
        raise AssertionError("unreachable")

    def activate(
        self, procedure_id: str, expected_revision: int, approver: str, at: datetime
    ) -> ProcedureVersion:
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                (
                    "SELECT payload FROM coala_procedural_version WHERE scope_id=%s AND "
                    "procedure_id=%s FOR UPDATE"
                ),
                (self._scope, procedure_id),
            )
            row = cursor.fetchone()
            if row is None:
                raise MemoryNotFoundError(f"procedure version not found: {procedure_id}")
            current = _payload(row[0])
            if current.lifecycle_revision != expected_revision:
                raise MemoryVersionConflictError("procedure lifecycle revision is stale")
            if current.status != ProcedureStatus.VALIDATED:
                raise RuntimeError("only validated procedures can be activated")
            self._lock_key(cursor, current.procedure_key)
            cursor.execute(
                (
                    "SELECT payload FROM coala_procedural_version WHERE scope_id=%s AND "
                    "procedure_key=%s AND status='ACTIVE' FOR UPDATE"
                ),
                (self._scope, current.procedure_key),
            )
            old_row = cursor.fetchone()
            if old_row is not None:
                old = _payload(old_row[0])
                retired = old.retire(at)
                self._update(cursor, retired, old.lifecycle_revision)
            activated = current.activate(approver, at)
            self._update(cursor, activated, expected_revision)
            return activated

    def find_versions(self, scope_id: MemoryScopeId, key: str) -> tuple[ProcedureVersion, ...]:
        _ensure_scope(self._scope, scope_id)
        with self._pool.connection() as connection, connection.cursor() as cursor:
            cursor.execute(
                (
                    "SELECT payload FROM coala_procedural_version WHERE scope_id=%s AND "
                    "procedure_key=%s ORDER BY version_number"
                ),
                (self._scope, key),
            )
            return tuple(_payload(row[0]) for row in cursor.fetchall())

    def find_active(self, scope_id: MemoryScopeId, key: str) -> ProcedureVersion | None:
        _ensure_scope(self._scope, scope_id)
        with self._pool.connection() as connection, connection.cursor() as cursor:
            cursor.execute(
                (
                    "SELECT payload FROM coala_procedural_version WHERE scope_id=%s AND "
                    "procedure_key=%s AND status='ACTIVE'"
                ),
                (self._scope, key),
            )
            row = cursor.fetchone()
        return _payload(row[0]) if row else None

    def find_active_at(
        self, scope_id: MemoryScopeId, at: datetime, limit: int
    ) -> tuple[ProcedureVersion, ...]:
        _ensure_scope(self._scope, scope_id)
        if limit < 1:
            raise ValueError("procedure query limit must be positive")
        with self._pool.connection() as connection, connection.cursor() as cursor:
            cursor.execute(
                (
                    "SELECT payload FROM coala_procedural_version WHERE scope_id=%s AND "
                    "activated_at<=%s ORDER BY procedure_key,version_number"
                ),
                (self._scope, at),
            )
            candidates = tuple(_payload(row[0]) for row in cursor.fetchall())
        by_key: dict[str, ProcedureVersion] = {}
        for item in candidates:
            if item.status == ProcedureStatus.ACTIVE or (
                item.status == ProcedureStatus.RETIRED
                and item.retired_at is not None
                and at < item.retired_at
            ):
                previous = by_key.get(item.procedure_key)
                if previous is None or (item.activated_at, item.version_number) > (
                    previous.activated_at,
                    previous.version_number,
                ):
                    by_key[item.procedure_key] = item
        return tuple(
            sorted(by_key.values(), key=lambda item: (item.procedure_key, item.version_number))[
                :limit
            ]
        )

    def _lock_key(self, cursor: Any, key: str) -> None:
        cursor.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (f"{self._scope}:{key}",)
        )

    def _update(self, cursor: Any, value: ProcedureVersion, expected: int) -> None:
        cursor.execute(
            """UPDATE coala_procedural_version SET lifecycle_revision=%s,status=%s,activated_at=%s,
               retired_at=%s,payload=%s::jsonb WHERE scope_id=%s AND procedure_id=%s AND
               lifecycle_revision=%s RETURNING procedure_id""",
            (
                value.lifecycle_revision,
                value.status.value,
                value.activated_at,
                value.retired_at,
                dumps(value),
                self._scope,
                value.id,
                expected,
            ),
        )
        if cursor.fetchone() is None:
            raise MemoryVersionConflictError(
                "procedure lifecycle revision changed during activation"
            )
