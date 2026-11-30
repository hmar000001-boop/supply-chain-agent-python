"""Durable action-operation and B6 resource-budget ledgers."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from ..actions.contracts import (
    ActionFailure,
    ActionLedgerKey,
    ActionReceipt,
    LedgerEntry,
    LedgerInspection,
    LedgerState,
)
from ..mechanisms.b6 import (
    _MAX_LONG,
    BudgetReservation,
    BudgetReservationInUseError,
    BudgetReservationLease,
    BudgetReservationRecovery,
    ReservationStatus,
    ResourceBudget,
    ResourceBudgetError,
    ResourceBudgetSnapshot,
    ResourceUnit,
    ResourceUsage,
    _saturated_add,
)
from ..memory.common import MemoryScopeId
from .codec import dumps, loads
from .errors import ActionLedgerConflict, ScopeMismatchError

def _resource_map(value: dict[ResourceUnit, int]) -> str:
    return dumps(value)


def _decode_resource_map(value: Any) -> dict[ResourceUnit, int]:
    decoded = loads(value)
    return dict(decoded)


class PostgresActionExecutionLedger:
    """Scope-qualified idempotency ledger used by ``ActionDispatcher``.

    An IN_PROGRESS row survives process death and is intentionally not reclaimed automatically:
    the operation may have crossed its external-effect boundary. UNKNOWN_OUTCOME is likewise
    terminal until a separate observation/reconciliation flow resolves it.
    """

    def __init__(self, pool: Any, scope_id: MemoryScopeId, clock=None) -> None:
        self._pool = pool
        self._scope = scope_id.value
        self._clock = clock or (lambda: datetime.now(UTC))

    def inspect(self, key: ActionLedgerKey, fingerprint: str) -> LedgerInspection | None:
        with self._pool.connection() as connection, connection.cursor() as cursor:
            cursor.execute(
                """SELECT request_fingerprint,operation_id,state,started_at,receipt_payload,
    failure_payload
                   FROM action_operation_ledger
                   WHERE scope_id=%s AND principal_id=%s AND action_id=%s AND idempotency_key=%s""",
                self._key_parameters(key),
            )
            row = cursor.fetchone()
        if row is None:
            return None
        entry = self._entry(row)
        if entry.fingerprint != fingerprint:
            return LedgerInspection("KEY_REUSED", entry)
        if entry.state == LedgerState.FAILED and entry.failure and entry.failure.retryable:
            return None
        return LedgerInspection(entry.state.value, entry)

    def claim(
        self, key: ActionLedgerKey, fingerprint: str, started_at: datetime
    ) -> LedgerInspection:
        if len(fingerprint) != 64 or any(ch not in "0123456789abcdef" for ch in fingerprint):
            raise ValueError("action request fingerprint must be lowercase SHA-256")
        if started_at.tzinfo is None or started_at.utcoffset() is None:
            raise ValueError("action claim time must be timezone-aware")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            params = self._key_parameters(key)
            cursor.execute(
                """INSERT INTO action_operation_ledger
                   (scope_id,principal_id,action_id,idempotency_key,operation_id,
                   request_fingerprint,
                    state,started_at,revision)
                   VALUES (%s,%s,%s,%s,gen_random_uuid()::text,%s,'IN_PROGRESS',%s,0)
                   ON CONFLICT DO NOTHING RETURNING request_fingerprint,operation_id,state,
                   started_at,
                     receipt_payload,failure_payload""",
                (*params, fingerprint, started_at),
            )
            row = cursor.fetchone()
            if row is not None:
                return LedgerInspection("ACQUIRED", self._entry(row))
            cursor.execute(
                """SELECT request_fingerprint,operation_id,state,started_at,receipt_payload,
    failure_payload
                   FROM action_operation_ledger
                   WHERE scope_id=%s AND principal_id=%s AND action_id=%s AND idempotency_key=%s
                   FOR UPDATE""",
                params,
            )
            row = cursor.fetchone()
            if row is None:
                raise ActionLedgerConflict("action ledger claim conflicted without a visible row")
            current = self._entry(row)
            if current.fingerprint != fingerprint:
                return LedgerInspection("KEY_REUSED", current)
            if (
                current.state == LedgerState.FAILED
                and current.failure
                and current.failure.retryable
            ):
                cursor.execute(
                    """UPDATE action_operation_ledger
                       SET state='IN_PROGRESS',started_at=%s,completed_at=NULL,receipt_payload=NULL,
                           failure_payload=NULL,revision=revision+1
                       WHERE scope_id=%s AND principal_id=%s AND action_id=%s AND idempotency_key=%s
                       RETURNING request_fingerprint,operation_id,state,started_at,
                       receipt_payload,failure_payload""",
                    (started_at, *params),
                )
                updated = cursor.fetchone()
                if updated is None:
                    raise ActionLedgerConflict("retryable action claim was concurrently changed")
                return LedgerInspection("ACQUIRED", self._entry(updated))
            return LedgerInspection(current.state.value, current)

    def complete(self, key: ActionLedgerKey, receipt: ActionReceipt) -> None:
        if receipt.action_id != key.action_id or receipt.principal_id != key.principal_id:
            raise ScopeMismatchError("action receipt does not match its idempotency key")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                """UPDATE action_operation_ledger
                   SET state='COMPLETED',completed_at=%s,receipt_payload=%s::jsonb,
                       failure_payload=NULL,revision=revision+1
                   WHERE scope_id=%s AND principal_id=%s AND action_id=%s AND idempotency_key=%s
                     AND state='IN_PROGRESS' AND operation_id=%s AND started_at=%s
                   RETURNING operation_id""",
                (
                    receipt.completed_at,
                    dumps(receipt),
                    *self._key_parameters(key),
                    receipt.operation_id,
                    receipt.started_at,
                ),
            )
            if cursor.fetchone() is None:
                raise ActionLedgerConflict(
                    "action completion has no matching IN_PROGRESS operation"
                )

    def reconcile_applied(
        self, key: ActionLedgerKey, operation_id: str, receipt: ActionReceipt
    ) -> None:
        """Resolve an unknown/in-progress ledger row only with exact provider observation evidence.

        This does not execute or replay an action. The caller must have independently
        reconciled the provider/system-of-record outcome and supply the receipt for the
        original operation identity.
        """
        if receipt.action_id != key.action_id or receipt.principal_id != key.principal_id:
            raise ScopeMismatchError("reconciled receipt does not match its idempotency key")
        if receipt.operation_id != operation_id:
            raise ActionLedgerConflict(
                "reconciliation receipt does not match the original operation ID"
            )
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                """UPDATE action_operation_ledger
                   SET state='COMPLETED',completed_at=%s,receipt_payload=%s::jsonb,
                       failure_payload=NULL,revision=revision+1
                   WHERE scope_id=%s AND principal_id=%s AND action_id=%s AND idempotency_key=%s
                     AND operation_id=%s AND state IN ('IN_PROGRESS','UNKNOWN_OUTCOME')
                     AND started_at=%s RETURNING operation_id""",
                (
                    receipt.completed_at,
                    dumps(receipt),
                    *self._key_parameters(key),
                    operation_id,
                    receipt.started_at,
                ),
            )
            if cursor.fetchone() is not None:
                return
            cursor.execute(
                "SELECT state,receipt_payload FROM action_operation_ledger"
                " WHERE scope_id=%s AND principal_id=%s AND action_id=%s AND idempotency_key=%s",
                self._key_parameters(key),
            )
            row = cursor.fetchone()
            if row is None or row[0] != LedgerState.COMPLETED.value or loads(row[1]) != receipt:
                raise ActionLedgerConflict(
                    "action outcome cannot be reconciled against the current ledger row"
                )

    def reconcile_not_applied(
        self, key: ActionLedgerKey, operation_id: str, failure: ActionFailure
    ) -> None:
        (
            "Mark a provider-confirmed non-effect as retryable; no automatic replay is performed "
            "here."
        )
        if failure.outcome_unknown or not failure.retryable:
            raise ValueError("not-applied reconciliation requires a known, retryable failure")
        completed_at = self._clock()
        if completed_at.tzinfo is None or completed_at.utcoffset() is None:
            raise ValueError("action ledger clock must return an aware datetime")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                """UPDATE action_operation_ledger
                   SET state='FAILED',completed_at=%s,failure_payload=%s::jsonb,
                       receipt_payload=NULL,revision=revision+1
                   WHERE scope_id=%s AND principal_id=%s AND action_id=%s AND idempotency_key=%s
                     AND operation_id=%s AND state='UNKNOWN_OUTCOME'
                   RETURNING operation_id""",
                (completed_at, dumps(failure), *self._key_parameters(key), operation_id),
            )
            if cursor.fetchone() is None:
                raise ActionLedgerConflict(
                    "not-applied reconciliation requires the matching unknown operation"
                )

    def fail(self, key: ActionLedgerKey, failure: ActionFailure) -> None:
        completed_at = self._clock()
        if completed_at.tzinfo is None or completed_at.utcoffset() is None:
            raise ValueError("action ledger clock must return an aware datetime")
        state = LedgerState.UNKNOWN_OUTCOME if failure.outcome_unknown else LedgerState.FAILED
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                """UPDATE action_operation_ledger
                   SET state=%s,completed_at=%s,failure_payload=%s::jsonb,receipt_payload=NULL,
                       revision=revision+1
                   WHERE scope_id=%s AND principal_id=%s AND action_id=%s AND idempotency_key=%s
                     AND state='IN_PROGRESS'
                   RETURNING operation_id""",
                (state.value, completed_at, dumps(failure), *self._key_parameters(key)),
            )
            if cursor.fetchone() is None:
                raise ActionLedgerConflict("action failure has no matching IN_PROGRESS operation")

    @staticmethod
    def _entry(row: Any) -> LedgerEntry:
        return LedgerEntry(
            fingerprint=str(row[0]).strip(),
            operation_id=str(row[1]),
            state=LedgerState(row[2]),
            started_at=row[3],
            receipt=loads(row[4]) if row[4] is not None else None,
            failure=loads(row[5]) if row[5] is not None else None,
        )

    def _key_parameters(self, key: ActionLedgerKey) -> tuple[str, str, str, str]:
        return self._scope, key.principal_id, key.action_id.value, key.idempotency_key


class PostgresResourceBudgetLedger:
    """Durable B6 compute-budget ledger with reservations, leases and fencing tokens.

    Every account mutation locks its scope-qualified budget row before reading reservations. This
    makes capacity checks, lease recovery and consumed-counter updates serializable across workers.
    An expired started reservation is conservatively charged and cannot be replayed.
    """

    def __init__(self, pool: Any, scope_id: MemoryScopeId) -> None:
        self._pool = pool
        self._scope = scope_id.value

    def register(self, execution_id: str, budget: ResourceBudget) -> None:
        execution = _text(execution_id, "execution_id")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                """INSERT INTO b6_resource_budget
                   (scope_id,execution_id,deadline,budget_payload,consumed_payload,created_at,
                   updated_at)
                   VALUES (%s,%s,%s,%s::jsonb,%s::jsonb,clock_timestamp(),clock_timestamp())
                   ON CONFLICT DO NOTHING RETURNING execution_id""",
                (self._scope, execution, budget.deadline, dumps(budget), _resource_map({})),
            )
            if cursor.fetchone() is None:
                raise ResourceBudgetError("budget already registered")

    def ensure_registered(self, execution_id: str, budget: ResourceBudget) -> None:
        execution = _text(execution_id, "execution_id")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                """INSERT INTO b6_resource_budget
                   (scope_id,execution_id,deadline,budget_payload,consumed_payload,created_at,
                   updated_at)
                   VALUES (%s,%s,%s,%s::jsonb,%s::jsonb,clock_timestamp(),clock_timestamp())
                   ON CONFLICT DO NOTHING""",
                (self._scope, execution, budget.deadline, dumps(budget), _resource_map({})),
            )
            account = self._load_account(cursor, execution, lock=True)
            if account[0] != budget:
                raise PermissionError("execution is already bound to a different resource budget")

    def reserve(
        self, execution_id: str, reservation_id: str, requested: ResourceUsage, at: datetime
    ) -> BudgetReservation:
        execution, key = (
            _text(execution_id, "execution_id"),
            _text(reservation_id, "reservation_id"),
        )
        _aware(at, "at")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            budget, consumed, leases = self._load_account(cursor, execution, lock=True)
            self._require_before_deadline(budget, at)
            self._recover_locked(cursor, execution, budget, consumed, leases, at, 2**31 - 1)
            self._save_consumed(cursor, execution, consumed)
            existing = leases.get(key)
            if existing is not None:
                if existing.reserved != requested:
                    raise PermissionError("reservation ID reused with different amounts")
                if existing.owner_id:
                    raise PermissionError("owned reservation requires its fencing token")
                if existing.status == ReservationStatus.RELEASED:
                    raise ResourceBudgetError("released reservation ID cannot be reused")
                return self._legacy(existing)
            self._ensure_available(budget, consumed, leases, requested)
            created = BudgetReservationLease(key, execution, requested, at)
            self._write_lease(cursor, created)
            return self._legacy(created)

    def commit(
        self, execution_id: str, reservation_id: str, actual: ResourceUsage, at: datetime
    ) -> ResourceBudgetSnapshot:
        execution, key = (
            _text(execution_id, "execution_id"),
            _text(reservation_id, "reservation_id"),
        )
        _aware(at, "at")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            budget, consumed, leases = self._load_account(cursor, execution, lock=True)
            current = self._require_lease(leases, key)
            if current.owner_id:
                raise PermissionError("owned reservation requires its fencing token")
            snapshot = self._commit_locked(
                cursor, execution, budget, consumed, leases, current, actual, at
            )
            return snapshot

    def release(
        self, execution_id: str, reservation_id: str, at: datetime
    ) -> ResourceBudgetSnapshot:
        execution, key = (
            _text(execution_id, "execution_id"),
            _text(reservation_id, "reservation_id"),
        )
        _aware(at, "at")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            budget, consumed, leases = self._load_account(cursor, execution, lock=True)
            current = self._require_lease(leases, key)
            if current.owner_id:
                raise PermissionError("owned reservation requires its fencing token")
            if current.status == ReservationStatus.RELEASED:
                return self._snapshot(execution, budget, consumed, leases, at)
            if current.status != ReservationStatus.ACTIVE:
                raise ResourceBudgetError("committed reservation cannot be released")
            replacement = replace(
                current,
                status=ReservationStatus.RELEASED,
                recovery=BudgetReservationRecovery.EXPLICITLY_RELEASED,
            )
            self._write_lease(cursor, replacement)
            leases[key] = replacement
            return self._snapshot(execution, budget, consumed, leases, at)

    def reservation(self, execution_id: str, reservation_id: str) -> BudgetReservation | None:
        lease = self.find_lease(execution_id, reservation_id)
        return self._legacy(lease) if lease is not None else None

    def snapshot(self, execution_id: str, at: datetime) -> ResourceBudgetSnapshot:
        execution = _text(execution_id, "execution_id")
        _aware(at, "at")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            budget, consumed, leases = self._load_account(cursor, execution, lock=True)
            self._recover_locked(cursor, execution, budget, consumed, leases, at, 2**31 - 1)
            self._save_consumed(cursor, execution, consumed)
            return self._snapshot(execution, budget, consumed, leases, at)

    def acquire_lease(
        self,
        execution_id: str,
        reservation_id: str,
        owner_id: str,
        requested: ResourceUsage,
        lease_expires_at: datetime,
        at: datetime,
    ) -> BudgetReservationLease:
        execution = _text(execution_id, "execution_id")
        key = _text(reservation_id, "reservation_id")
        owner = _text(owner_id, "owner_id")
        _aware(at, "at")
        _aware(lease_expires_at, "lease_expires_at")
        if lease_expires_at <= at:
            raise ValueError("lease must expire after acquisition time")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            budget, consumed, leases = self._load_account(cursor, execution, lock=True)
            self._require_before_deadline(budget, at)
            self._recover_locked(cursor, execution, budget, consumed, leases, at, 2**31 - 1)
            self._save_consumed(cursor, execution, consumed)
            existing = leases.get(key)
            if existing is not None:
                if existing.reserved != requested:
                    raise PermissionError(
                        "reservation identity reused with a different resource amount"
                    )
                if existing.status == ReservationStatus.COMMITTED:
                    return existing
                if existing.status == ReservationStatus.ACTIVE:
                    raise BudgetReservationInUseError(
                        f"reservation is still owned by {existing.owner_id or 'an unowned worker'}"
                    )
                if (
                    existing.recovery != BudgetReservationRecovery.EXPIRED_BEFORE_START
                    or existing.operation_started
                ):
                    raise ResourceBudgetError(
                        "released reservation is not eligible for safe lease reclamation"
                    )
                replacement = replace(
                    existing,
                    owner_id=owner,
                    fencing_token=existing.fencing_token + 1,
                    lease_expires_at=lease_expires_at,
                    operation_started_at=None,
                    status=ReservationStatus.ACTIVE,
                    actual_usage=None,
                    recovery=BudgetReservationRecovery.NONE,
                )
            else:
                self._ensure_available(budget, consumed, leases, requested)
                replacement = BudgetReservationLease(
                    key, execution, requested, at, owner, 1, lease_expires_at
                )
            self._write_lease(cursor, replacement)
            leases[key] = replacement
            self._save_consumed(cursor, execution, consumed)
            return replacement

    def mark_operation_started(
        self,
        execution_id: str,
        reservation_id: str,
        owner_id: str,
        fencing_token: int,
        at: datetime,
    ) -> BudgetReservationLease:
        execution, key = (
            _text(execution_id, "execution_id"),
            _text(reservation_id, "reservation_id"),
        )
        _aware(at, "at")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            budget, consumed, leases = self._load_account(cursor, execution, lock=True)
            current = self._require_owned(leases, key, owner_id, fencing_token, at)
            if current.status != ReservationStatus.ACTIVE or current.operation_started:
                raise PermissionError("reservation operation start is not a valid first transition")
            replacement = replace(current, operation_started_at=at)
            self._write_lease(cursor, replacement)
            return replacement

    def renew_lease(
        self,
        execution_id: str,
        reservation_id: str,
        owner_id: str,
        fencing_token: int,
        lease_expires_at: datetime,
        at: datetime,
    ) -> BudgetReservationLease:
        execution, key = (
            _text(execution_id, "execution_id"),
            _text(reservation_id, "reservation_id"),
        )
        _aware(at, "at")
        _aware(lease_expires_at, "lease_expires_at")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            budget, consumed, leases = self._load_account(cursor, execution, lock=True)
            current = self._require_owned(leases, key, owner_id, fencing_token, at)
            if current.status != ReservationStatus.ACTIVE or not current.operation_started:
                raise PermissionError("only a started active reservation can renew its lease")
            if lease_expires_at <= at or lease_expires_at <= current.lease_expires_at:
                raise ValueError("renewed lease must extend beyond the current lease")
            replacement = replace(current, lease_expires_at=lease_expires_at)
            self._write_lease(cursor, replacement)
            return replacement

    def commit_owned(
        self,
        execution_id: str,
        reservation_id: str,
        owner_id: str,
        fencing_token: int,
        actual: ResourceUsage,
        at: datetime,
    ) -> ResourceBudgetSnapshot:
        execution, key = (
            _text(execution_id, "execution_id"),
            _text(reservation_id, "reservation_id"),
        )
        _aware(at, "at")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            budget, consumed, leases = self._load_account(cursor, execution, lock=True)
            current = self._require_owned(leases, key, owner_id, fencing_token, at)
            if not current.operation_started:
                raise PermissionError("cannot commit a reservation before operation start")
            return self._commit_locked(
                cursor, execution, budget, consumed, leases, current, actual, at
            )

    def release_owned_before_start(
        self,
        execution_id: str,
        reservation_id: str,
        owner_id: str,
        fencing_token: int,
        at: datetime,
    ) -> ResourceBudgetSnapshot:
        execution, key = (
            _text(execution_id, "execution_id"),
            _text(reservation_id, "reservation_id"),
        )
        _aware(at, "at")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            budget, consumed, leases = self._load_account(cursor, execution, lock=True)
            current = self._require_owned(leases, key, owner_id, fencing_token, at)
            if current.operation_started:
                raise PermissionError("started work cannot be released")
            replacement = replace(
                current,
                fencing_token=current.fencing_token + 1,
                status=ReservationStatus.RELEASED,
                recovery=BudgetReservationRecovery.EXPLICITLY_RELEASED,
            )
            self._write_lease(cursor, replacement)
            leases[key] = replacement
            return self._snapshot(execution, budget, consumed, leases, at)

    def recover_expired_reservations(self, execution_id: str, at: datetime, maximum: int) -> int:
        execution = _text(execution_id, "execution_id")
        _aware(at, "at")
        if not isinstance(maximum, int) or isinstance(maximum, bool) or maximum < 1:
            raise ValueError("maximum must be positive")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            budget, consumed, leases = self._load_account(cursor, execution, lock=True)
            count = self._recover_locked(cursor, execution, budget, consumed, leases, at, maximum)
            self._save_consumed(cursor, execution, consumed)
            return count

    def find_lease(self, execution_id: str, reservation_id: str) -> BudgetReservationLease | None:
        execution, key = (
            _text(execution_id, "execution_id"),
            _text(reservation_id, "reservation_id"),
        )
        with self._pool.connection() as connection, connection.cursor() as cursor:
            cursor.execute(
                (
                    "SELECT payload FROM b6_resource_budget_reservation WHERE scope_id=%s AND "
                    "execution_id=%s AND reservation_id=%s"
                ),
                (self._scope, execution, key),
            )
            row = cursor.fetchone()
        return loads(row[0]) if row else None

    def _load_account(
        self, cursor: Any, execution_id: str, *, lock: bool
    ) -> tuple[ResourceBudget, dict[ResourceUnit, int], dict[str, BudgetReservationLease]]:
        cursor.execute(
            "SELECT budget_payload,consumed_payload FROM b6_resource_budget "
            "WHERE scope_id=%s AND execution_id=%s" + (" FOR UPDATE" if lock else ""),
            (self._scope, execution_id),
        )
        row = cursor.fetchone()
        if row is None:
            raise KeyError(f"unknown resource budget execution: {execution_id}")
        budget = loads(row[0])
        consumed = _decode_resource_map(row[1])
        cursor.execute(
            (
                "SELECT payload FROM b6_resource_budget_reservation WHERE scope_id=%s AND "
                "execution_id=%s"
            )
            + (" FOR UPDATE" if lock else ""),
            (self._scope, execution_id),
        )
        leases = {
            lease.reservation_id: lease for lease in (loads(item[0]) for item in cursor.fetchall())
        }
        return budget, consumed, leases

    def _write_lease(self, cursor: Any, lease: BudgetReservationLease) -> None:
        cursor.execute(
            """INSERT INTO b6_resource_budget_reservation
               (scope_id,execution_id,reservation_id,status,owner_id,lease_expires_at,fencing_token,
                operation_started_at,reserved_payload,actual_payload,recovery,payload,created_at,
                updated_at)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb,%s,%s::jsonb,%s,
               clock_timestamp())
               ON CONFLICT (scope_id,execution_id,reservation_id) DO UPDATE SET
                 status=EXCLUDED.status,owner_id=EXCLUDED.owner_id,
                 lease_expires_at=EXCLUDED.lease_expires_at,
                 fencing_token=EXCLUDED.fencing_token,
                 operation_started_at=EXCLUDED.operation_started_at,
                 reserved_payload=EXCLUDED.reserved_payload,actual_payload=EXCLUDED.actual_payload,
                 recovery=EXCLUDED.recovery,payload=EXCLUDED.payload,
                 updated_at=clock_timestamp()""",
            (
                self._scope,
                lease.execution_id,
                lease.reservation_id,
                lease.status.value,
                lease.owner_id or None,
                lease.lease_expires_at,
                lease.fencing_token,
                lease.operation_started_at,
                dumps(lease.reserved),
                dumps(lease.actual_usage) if lease.actual_usage is not None else None,
                lease.recovery.value,
                dumps(lease),
                lease.created_at,
            ),
        )

    def _save_consumed(
        self, cursor: Any, execution_id: str, consumed: dict[ResourceUnit, int]
    ) -> None:
        cursor.execute(
            "UPDATE b6_resource_budget SET consumed_payload=%s::jsonb,updated_at=clock_timestamp() "
            "WHERE scope_id=%s AND execution_id=%s",
            (_resource_map(consumed), self._scope, execution_id),
        )

    def _recover_locked(
        self,
        cursor: Any,
        execution_id: str,
        budget: ResourceBudget,
        consumed: dict[ResourceUnit, int],
        leases: dict[str, BudgetReservationLease],
        at: datetime,
        maximum: int,
    ) -> int:
        expired = sorted(
            leases.items(),
            key=lambda item: (item[1].operation_started, item[1].lease_expires_at or at, item[0]),
        )
        recovered = 0
        for key, current in expired:
            if recovered >= maximum:
                break
            if (
                current.status != ReservationStatus.ACTIVE
                or current.lease_expires_at is None
                or current.lease_expires_at > at
            ):
                continue
            if not current.operation_started:
                replacement = replace(
                    current,
                    fencing_token=current.fencing_token + 1,
                    status=ReservationStatus.RELEASED,
                    recovery=BudgetReservationRecovery.EXPIRED_BEFORE_START,
                )
            else:
                actual = self._conservative_charge(budget, consumed, leases, current)
                self._add_consumed(consumed, actual)
                replacement = replace(
                    current,
                    fencing_token=current.fencing_token + 1,
                    status=ReservationStatus.COMMITTED,
                    actual_usage=actual,
                    recovery=BudgetReservationRecovery.EXPIRED_AFTER_START_CONSERVATIVELY_CHARGED,
                )
            self._write_lease(cursor, replacement)
            leases[key] = replacement
            recovered += 1
        return recovered

    @staticmethod
    def _conservative_charge(
        budget: ResourceBudget,
        consumed: dict[ResourceUnit, int],
        leases: dict[str, BudgetReservationLease],
        recovering: BudgetReservationLease,
    ) -> ResourceUsage:
        charge: dict[ResourceUnit, int] = {}
        for unit in ResourceUnit:
            limit = budget.limit(unit)
            if limit == _MAX_LONG:
                charge[unit] = recovering.reserved.amount(unit)
                continue
            already = consumed.get(unit, 0)
            held_by_others = 0
            for lease in leases.values():
                if (
                    lease.status == ReservationStatus.ACTIVE
                    and lease.reservation_id != recovering.reservation_id
                ):
                    held_by_others = _saturated_add(held_by_others, lease.reserved.amount(unit))
            used_and_held = _saturated_add(already, held_by_others)
            charge[unit] = max(0, limit - min(limit, used_and_held))
        return ResourceUsage(charge)

    def _commit_locked(
        self,
        cursor: Any,
        execution_id: str,
        budget: ResourceBudget,
        consumed: dict[ResourceUnit, int],
        leases: dict[str, BudgetReservationLease],
        current: BudgetReservationLease,
        actual: ResourceUsage,
        at: datetime,
    ) -> ResourceBudgetSnapshot:
        if current.status == ReservationStatus.COMMITTED:
            if current.actual_usage != actual:
                raise ResourceBudgetError(
                    "committed reservation cannot be charged with different actual usage"
                )
            return self._snapshot(execution_id, budget, consumed, leases, at)
        if current.status != ReservationStatus.ACTIVE:
            raise ResourceBudgetError("released reservation cannot be committed")
        for unit in ResourceUnit:
            if actual.amount(unit) > current.reserved.amount(unit):
                limit = budget.limit(unit)
                if limit != _MAX_LONG and actual.amount(unit) > max(
                    0, limit - consumed.get(unit, 0)
                ):
                    raise ResourceBudgetError(
                        f"actual usage exceeds remaining budget for {unit.value}"
                    )
        self._add_consumed(consumed, actual)
        replacement = replace(current, status=ReservationStatus.COMMITTED, actual_usage=actual)
        self._write_lease(cursor, replacement)
        leases[current.reservation_id] = replacement
        self._save_consumed(cursor, execution_id, consumed)
        return self._snapshot(execution_id, budget, consumed, leases, at)

    @staticmethod
    def _add_consumed(consumed: dict[ResourceUnit, int], actual: ResourceUsage) -> None:
        for unit in ResourceUnit:
            consumed[unit] = _saturated_add(consumed.get(unit, 0), actual.amount(unit))

    @staticmethod
    def _ensure_available(
        budget: ResourceBudget,
        consumed: dict[ResourceUnit, int],
        leases: dict[str, BudgetReservationLease],
        requested: ResourceUsage,
    ) -> None:
        for unit in ResourceUnit:
            limit = budget.limit(unit)
            if limit == _MAX_LONG:
                continue
            held = sum(
                item.reserved.amount(unit)
                for item in leases.values()
                if item.status == ReservationStatus.ACTIVE
            )
            used = consumed.get(unit, 0)
            if used > limit or held > limit - used or requested.amount(unit) > limit - used - held:
                raise ResourceBudgetError(f"resource budget exceeded for {unit.value}")

    @staticmethod
    def _snapshot(
        execution_id: str,
        budget: ResourceBudget,
        consumed: dict[ResourceUnit, int],
        leases: dict[str, BudgetReservationLease],
        at: datetime,
    ) -> ResourceBudgetSnapshot:
        reserved = {unit: 0 for unit in ResourceUnit}
        for lease in leases.values():
            if lease.status == ReservationStatus.ACTIVE:
                for unit in ResourceUnit:
                    reserved[unit] = _saturated_add(reserved[unit], lease.reserved.amount(unit))
        return ResourceBudgetSnapshot(execution_id, budget, consumed, reserved, at)

    @staticmethod
    def _require_before_deadline(budget: ResourceBudget, at: datetime) -> None:
        if at >= budget.deadline:
            raise ResourceBudgetError("execution deadline exceeded")

    @staticmethod
    def _require_lease(
        leases: dict[str, BudgetReservationLease], key: str
    ) -> BudgetReservationLease:
        current = leases.get(key)
        if current is None:
            raise KeyError(f"unknown budget reservation: {key}")
        return current

    @staticmethod
    def _require_owned(
        leases: dict[str, BudgetReservationLease], key: str, owner: str, fence: int, at: datetime
    ) -> BudgetReservationLease:
        current = PostgresResourceBudgetLedger._require_lease(leases, key)
        if (
            current.status != ReservationStatus.ACTIVE
            or current.owner_id != owner
            or current.fencing_token != fence
            or current.lease_expires_at is None
            or current.lease_expires_at <= at
        ):
            raise PermissionError("budget reservation owner or fencing token is stale")
        return current

    @staticmethod
    def _legacy(lease: BudgetReservationLease) -> BudgetReservation:
        return BudgetReservation(
            lease.reservation_id,
            lease.execution_id,
            lease.reserved,
            lease.status,
            lease.created_at,
            lease.actual_usage,
        )


def _text(value: str, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} cannot be blank")
    return value.strip()


def _aware(value: datetime, label: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{label} must be timezone-aware")
