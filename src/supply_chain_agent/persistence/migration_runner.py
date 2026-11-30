"""Checksummed, serialized PostgreSQL schema migrations."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from time import monotonic
from typing import Any

from .errors import MigrationChecksumError, MigrationError, UnsupportedSchemaVersion

_LOCK_NAMESPACE = 0x534341
_LOCK_KEY = 5
_MIGRATION_DIR = Path(__file__).with_name("migrations")


@dataclass(frozen=True, slots=True)
class Migration:
    version: int
    description: str
    filename: str


@dataclass(frozen=True, slots=True)
class MigrationResult:
    supported_version: int
    applied: int
    skipped: int


MIGRATIONS = (
    Migration(1, "coala_memory_repositories", "V001__coala_memory_repositories.sql"),
    Migration(2, "planner_and_action_ledgers", "V002__planner_and_action_ledgers.sql"),
    Migration(3, "mechanism_state_and_evidence", "V003__mechanism_state_and_evidence.sql"),
    Migration(
        4,
        "b6_budget_leases_and_runtime_observations",
        "V004__b6_budget_leases_and_runtime_observations.sql",
    ),
    Migration(5, "b2_impasse_case_recovery", "V005__b2_impasse_case_recovery.sql"),
)


def split_sql_statements(script: str) -> tuple[str, ...]:
    """Split plain DDL/DML SQL while respecting quotes and SQL comments.

    Procedural dollar-quoted bodies are deliberately unsupported; repository migrations use plain
    DDL/DML. The splitter retains comment text attached to its statement, which PostgreSQL accepts.
    """
    statements: list[str] = []
    current: list[str] = []
    single = False
    double = False
    line_comment = False
    block_comment = False
    index = 0
    while index < len(script):
        char = script[index]
        nxt = script[index + 1] if index + 1 < len(script) else ""
        if line_comment:
            current.append(char)
            if char == "\n":
                line_comment = False
            index += 1
            continue
        if block_comment:
            current.append(char)
            if char == "*" and nxt == "/":
                current.append(nxt)
                block_comment = False
                index += 2
            else:
                index += 1
            continue
        if single:
            current.append(char)
            if char == "'":
                if nxt == "'":
                    current.append(nxt)
                    index += 2
                    continue
                single = False
            index += 1
            continue
        if double:
            current.append(char)
            if char == '"':
                if nxt == '"':
                    current.append(nxt)
                    index += 2
                    continue
                double = False
            index += 1
            continue
        if char == "-" and nxt == "-":
            current.extend((char, nxt))
            line_comment = True
            index += 2
            continue
        if char == "/" and nxt == "*":
            current.extend((char, nxt))
            block_comment = True
            index += 2
            continue
        if char == "'":
            single = True
            current.append(char)
            index += 1
            continue
        if char == '"':
            double = True
            current.append(char)
            index += 1
            continue
        if char == ";":
            command = "".join(current).strip()
            if command:
                statements.append(command)
            current.clear()
            index += 1
            continue
        current.append(char)
        index += 1
    if single or double or block_comment:
        raise MigrationError("unterminated SQL quote or block comment in migration")
    trailing = "".join(current).strip()
    if trailing:
        statements.append(trailing)
    return tuple(statements)


class PostgresMigrationRunner:
    """Applies repository migrations once, serially and transactionally.

    An advisory session lock serializes concurrent application starts. Each migration and its
    history row commit in the same transaction. Applied content is immutable by SHA-256 checksum.
    """

    def __init__(self, pool: Any) -> None:
        if pool is None or not callable(getattr(pool, "connection", None)):
            raise TypeError("a psycopg ConnectionPool-compatible object is required")
        self._pool = pool

    @staticmethod
    def latest_supported_version() -> int:
        return MIGRATIONS[-1].version

    def verify_current(self) -> MigrationResult:
        """Verify that every supported migration is installed without changing the schema."""
        with self._pool.connection() as connection, connection.cursor() as cursor:
            cursor.execute("SELECT to_regclass('public.agent_schema_history')")
            if cursor.fetchone()[0] is None:
                raise MigrationError(
                    "agent_schema_history is missing; apply migrations before opening repositories"
                )
            cursor.execute(
                "SELECT version,checksum_sha256 FROM agent_schema_history ORDER BY version"
            )
            history = {int(row[0]): str(row[1]).strip() for row in cursor.fetchall()}
        versions = sorted(history)
        if versions != list(range(1, self.latest_supported_version() + 1)):
            raise MigrationError(
                f"database schema is not current: found versions {versions}, "
                f"expected 1..{self.latest_supported_version()}"
            )
        for migration in MIGRATIONS:
            script = (_MIGRATION_DIR / migration.filename).read_text(encoding="utf-8")
            checksum = hashlib.sha256(script.encode("utf-8")).hexdigest()
            if history[migration.version] != checksum:
                raise MigrationChecksumError(
                    f"migration checksum mismatch for version {migration.version}"
                )
        return MigrationResult(self.latest_supported_version(), 0, len(MIGRATIONS))

    def migrate(self) -> MigrationResult:
        applied = skipped = 0
        with self._pool.connection() as connection:
            original_autocommit = connection.autocommit
            connection.autocommit = True
            locked = False
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_advisory_lock(%s, %s)", (_LOCK_NAMESPACE, _LOCK_KEY))
                    locked = True
                    cursor.execute(
                        """CREATE TABLE IF NOT EXISTS agent_schema_history (
                            version integer PRIMARY KEY,
                            description varchar(256) NOT NULL,
                            script varchar(512) NOT NULL,
                            checksum_sha256 char(64) NOT NULL,
                            installed_at timestamptz NOT NULL,
                            execution_ms bigint NOT NULL CHECK (execution_ms >= 0)
                        )"""
                    )
                    cursor.execute(
                        "SELECT version, checksum_sha256 FROM agent_schema_history ORDER BY version"
                    )
                    history = {int(row[0]): str(row[1]).strip() for row in cursor.fetchall()}
                if history:
                    versions = sorted(history)
                    if versions != list(range(1, versions[-1] + 1)):
                        raise MigrationError(
                            "schema history contains a missing or non-contiguous migration version"
                        )
                    if versions[-1] > self.latest_supported_version():
                        raise UnsupportedSchemaVersion(
                            f"database schema version {versions[-1]} is newer than "
                            f"supported version {self.latest_supported_version()}"
                        )
                for migration in MIGRATIONS:
                    script = (_MIGRATION_DIR / migration.filename).read_text(encoding="utf-8")
                    checksum = hashlib.sha256(script.encode("utf-8")).hexdigest()
                    previous = history.get(migration.version)
                    if previous is not None:
                        if previous != checksum:
                            raise MigrationChecksumError(
                                f"migration checksum mismatch for version {migration.version}"
                            )
                        skipped += 1
                        continue
                    if migration.version != max(history, default=0) + 1:
                        raise MigrationError("pending migration sequence is not contiguous")
                    started = monotonic()
                    try:
                        with connection.transaction(), connection.cursor() as cursor:
                            for command in split_sql_statements(script):
                                cursor.execute(command)
                            elapsed_ms = max(0, int((monotonic() - started) * 1000))
                            cursor.execute(
                                """INSERT INTO agent_schema_history
                                   (version, description, script, checksum_sha256,
                                    installed_at, execution_ms)
                                   VALUES (%s, %s, %s, %s, clock_timestamp(), %s)""",
                                (
                                    migration.version,
                                    migration.description,
                                    migration.filename,
                                    checksum,
                                    elapsed_ms,
                                ),
                            )
                    except Exception as exc:
                        raise MigrationError(
                            f"migration {migration.version} failed: {migration.filename}"
                        ) from exc
                    history[migration.version] = checksum
                    applied += 1
            finally:
                if locked:
                    try:
                        with connection.cursor() as cursor:
                            cursor.execute(
                                "SELECT pg_advisory_unlock(%s, %s)", (_LOCK_NAMESPACE, _LOCK_KEY)
                            )
                    finally:
                        connection.autocommit = original_autocommit
                else:
                    connection.autocommit = original_autocommit
        return MigrationResult(self.latest_supported_version(), applied, skipped)
