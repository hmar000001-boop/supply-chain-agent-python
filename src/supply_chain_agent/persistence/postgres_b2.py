"""PostgreSQL repository for durable, parent-protected B2 impasse cases."""

from __future__ import annotations

from typing import Any

from ..mechanisms.b2 import ImpasseResolutionCase
from ..memory.common import MemoryScopeId
from .codec import dumps, loads
from .errors import PersistenceConflict, ScopeMismatchError


class PostgresImpasseCaseRepository:
    """Scope-bound B2 case store with compare-and-set lifecycle transitions."""

    def __init__(self, pool: Any, scope_id: MemoryScopeId) -> None:
        self._pool = pool
        self._scope = scope_id.value

    def save_new(self, case: ImpasseResolutionCase) -> None:
        self._check_scope(case)
        if case.version != 0:
            raise ValueError("new B2 impasse case must start at version zero")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                """INSERT INTO b2_impasse_case
                   (scope_id,case_id,execution_id,parent_request_id,parent_working_memory_version,
                    objective_fingerprint,status,version,opened_at,deadline,payload)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb)
                   ON CONFLICT DO NOTHING RETURNING case_id""",
                self._columns(case),
            )
            if cursor.fetchone() is None:
                raise PersistenceConflict("B2 impasse case already exists in this memory scope")

    def find_by_id(self, case_id: str) -> ImpasseResolutionCase | None:
        with self._pool.connection() as connection, connection.cursor() as cursor:
            cursor.execute(
                "SELECT payload FROM b2_impasse_case WHERE scope_id=%s AND case_id=%s",
                (self._scope, case_id),
            )
            row = cursor.fetchone()
        return loads(row[0]) if row else None

    def compare_and_set(
        self,
        case_id: str,
        expected_version: int,
        replacement: ImpasseResolutionCase,
    ) -> bool:
        self._check_scope(replacement)
        if replacement.id != case_id or replacement.version != expected_version + 1:
            raise ValueError(
                "B2 case update must preserve identity and advance exactly one version"
            )
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                """UPDATE b2_impasse_case
                   SET status=%s,version=%s,payload=%s::jsonb
                   WHERE scope_id=%s AND case_id=%s AND version=%s
                     AND execution_id=%s AND parent_request_id=%s
                     AND parent_working_memory_version=%s AND objective_fingerprint=%s
                     AND opened_at=%s AND deadline=%s
                   RETURNING case_id""",
                (
                    replacement.status.value,
                    replacement.version,
                    dumps(replacement),
                    self._scope,
                    case_id,
                    expected_version,
                    replacement.execution_id,
                    replacement.parent_request_id,
                    replacement.parent_working_memory_version,
                    replacement.objective_fingerprint,
                    replacement.opened_at,
                    replacement.deadline,
                ),
            )
            return cursor.fetchone() is not None

    def for_execution(
        self,
        execution_id: str,
        *,
        include_terminal: bool = True,
        limit: int = 100,
    ) -> tuple[ImpasseResolutionCase, ...]:
        if limit < 1 or limit > 1000:
            raise ValueError("B2 case query limit must be in [1,1000]")
        sql = "SELECT payload FROM b2_impasse_case WHERE scope_id=%s AND execution_id=%s"
        parameters: list[Any] = [self._scope, execution_id]
        if not include_terminal:
            sql += " AND status IN ('OPEN','INVESTIGATING')"
        sql += " ORDER BY opened_at DESC,case_id DESC LIMIT %s"
        parameters.append(limit)
        with self._pool.connection() as connection, connection.cursor() as cursor:
            cursor.execute(sql, parameters)
            return tuple(loads(row[0]) for row in cursor.fetchall())

    @staticmethod
    def _columns(case: ImpasseResolutionCase) -> tuple[Any, ...]:
        return (
            case.scope_id.value,
            case.id,
            case.execution_id,
            case.parent_request_id,
            case.parent_working_memory_version,
            case.objective_fingerprint,
            case.status.value,
            case.version,
            case.opened_at,
            case.deadline,
            dumps(case),
        )

    def _check_scope(self, case: ImpasseResolutionCase) -> None:
        if case.scope_id.value != self._scope:
            raise ScopeMismatchError("B2 impasse case belongs to a different configured scope")
