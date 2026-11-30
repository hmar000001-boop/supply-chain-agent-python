"""B6 uncertainty and computational-resource governance.

Only computational/execution units are governed here. Inventory, money, supplier capacity and other
business resources remain domain-owned. Uncertainty values in [0, 1] are heuristics unless an
independent, target- and scope-matched calibration profile has been validated and activated.
"""

from __future__ import annotations

import hashlib
import math
import threading
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from types import MappingProxyType

from ...memory.common import EvidenceReference, MemoryScopeId, require_aware, require_text
from ..common import MechanismTraceability

B6_TRACE = MechanismTraceability(
    state=(
        "Scoped uncertainty assessments, immutable compute budgets, "
        "consumed/reserved resource counters, reservations and "
        "calibration-profile lifecycle."
    ),
    control=(
        "MetaControlGovernor selects CONTINUE, REQUEST_EVIDENCE, "
        "REDUCE_COMPUTATION, INTERRUPT_FOR_HUMAN or STOP from uncertainty, "
        "deadline and declared next-step requirements."
    ),
    trigger=(
        "Before a planner/model/action step, on budget "
        "reserve/commit/release, and when independently labelled "
        "calibration data is trained or reviewed."
    ),
    persistence=(
        "Scope-bound PostgreSQL compute-budget reservations, leases, "
        "fencing-token recovery and calibration profiles are durable; "
        "in-memory adapters remain for unit tests."
    ),
    failure=(
        "Reject missing uncertainty dimensions, scope/target mismatch, "
        "stale or exhausted budgets, duplicate evidence, reused "
        "reservations and unvalidated calibration claims."
    ),
    learning=(
        "Calibration is trained from independently labelled outcomes, "
        "independently validated on disjoint holdout data, then activated "
        "by a third actor; shadow calibration never changes operational "
        "status."
    ),
    resources=(
        "Model calls, tokens, reasoning evaluations, search expansions, "
        "MCTS rollouts, external reads, verification calls and action "
        "dispatches only."
    ),
)

_MAX_LONG = 2**63 - 1


class ResourceUnit(StrEnum):
    MODEL_CALLS = "MODEL_CALLS"
    INPUT_TOKENS = "INPUT_TOKENS"
    OUTPUT_TOKENS = "OUTPUT_TOKENS"
    REASONING_EVALUATIONS = "REASONING_EVALUATIONS"
    SEARCH_EXPANSIONS = "SEARCH_EXPANSIONS"
    MCTS_ROLLOUTS = "MCTS_ROLLOUTS"
    EXTERNAL_READS = "EXTERNAL_READS"
    VERIFICATION_CALLS = "VERIFICATION_CALLS"
    ACTION_DISPATCHES = "ACTION_DISPATCHES"


class ReservationStatus(StrEnum):
    ACTIVE = "ACTIVE"
    COMMITTED = "COMMITTED"
    RELEASED = "RELEASED"


class UncertaintyDimension(StrEnum):
    EVIDENCE = "EVIDENCE"
    HYPOTHESIS = "HYPOTHESIS"
    PLAN = "PLAN"


class CalibrationStatus(StrEnum):
    NOT_CALIBRATED = "NOT_CALIBRATED"
    CALIBRATED = "CALIBRATED"


class CalibrationProfileStatus(StrEnum):
    TRAINED = "TRAINED"
    VALIDATED = "VALIDATED"
    ACTIVE = "ACTIVE"
    RETIRED = "RETIRED"


class MetaControlAction(StrEnum):
    CONTINUE = "CONTINUE"
    REQUEST_EVIDENCE = "REQUEST_EVIDENCE"
    REDUCE_COMPUTATION = "REDUCE_COMPUTATION"
    INTERRUPT_FOR_HUMAN = "INTERRUPT_FOR_HUMAN"
    STOP = "STOP"


class MetaControlReason(StrEnum):
    WITHIN_BUDGET_AND_UNCERTAINTY = "WITHIN_BUDGET_AND_UNCERTAINTY"
    DEADLINE_EXCEEDED = "DEADLINE_EXCEEDED"
    REQUIRED_RESOURCE_EXHAUSTED = "REQUIRED_RESOURCE_EXHAUSTED"
    RESOURCE_MARGIN_LOW = "RESOURCE_MARGIN_LOW"
    UNCERTAINTY_REQUIRES_EVIDENCE = "UNCERTAINTY_REQUIRES_EVIDENCE"
    UNCERTAINTY_REQUIRES_HUMAN_REVIEW = "UNCERTAINTY_REQUIRES_HUMAN_REVIEW"


class ResumeCondition(StrEnum):
    NEW_EVIDENCE = "NEW_EVIDENCE"
    HUMAN_DECISION = "HUMAN_DECISION"
    BUDGET_REPLENISHED = "BUDGET_REPLENISHED"
    DEADLINE_EXTENSION = "DEADLINE_EXTENSION"
    OPERATOR_RESUMPTION = "OPERATOR_RESUMPTION"
    NEVER = "NEVER"


@dataclass(frozen=True, slots=True)
class ResourceUsage:
    amounts: Mapping[ResourceUnit, int]

    def __post_init__(self) -> None:
        copy: dict[ResourceUnit, int] = {}
        for unit, amount in self.amounts.items():
            if (
                not isinstance(unit, ResourceUnit)
                or not isinstance(amount, int)
                or isinstance(amount, bool)
            ):
                raise ValueError("resource usage requires ResourceUnit keys and integer amounts")
            if amount < 0 or amount > _MAX_LONG:
                raise ValueError("resource usage amounts must be in [0, Long.MAX_VALUE]")
            copy[unit] = amount
        object.__setattr__(self, "amounts", MappingProxyType(copy))

    def amount(self, unit: ResourceUnit) -> int:
        return self.amounts.get(unit, 0)

    @classmethod
    def of(cls, unit: ResourceUnit, amount: int) -> ResourceUsage:
        return cls({unit: amount})

    @classmethod
    def zero(cls) -> ResourceUsage:
        return cls({})


@dataclass(frozen=True, slots=True)
class ResourceBudget:
    limits: Mapping[ResourceUnit, int]
    deadline: datetime

    def __post_init__(self) -> None:
        copy: dict[ResourceUnit, int] = {}
        for unit, limit in self.limits.items():
            if (
                not isinstance(unit, ResourceUnit)
                or not isinstance(limit, int)
                or isinstance(limit, bool)
            ):
                raise ValueError("resource limits require ResourceUnit keys and integer limits")
            if limit < 0 or limit > _MAX_LONG:
                raise ValueError("resource limits must be in [0, Long.MAX_VALUE]")
            copy[unit] = limit
        object.__setattr__(self, "limits", MappingProxyType(copy))
        require_aware(self.deadline, "budget deadline")

    def limit(self, unit: ResourceUnit) -> int:
        return self.limits.get(unit, _MAX_LONG)


@dataclass(frozen=True, slots=True)
class BudgetReservation:
    id: str
    execution_id: str
    reserved: ResourceUsage
    status: ReservationStatus
    created_at: datetime
    actual_usage: ResourceUsage | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "id", require_text(self.id, "reservation id"))
        object.__setattr__(self, "execution_id", require_text(self.execution_id, "execution_id"))
        require_aware(self.created_at, "created_at")
        if (self.status == ReservationStatus.COMMITTED) != (self.actual_usage is not None):
            raise ValueError("actual usage is required exactly for committed reservations")


@dataclass(frozen=True, slots=True)
class ResourceBudgetSnapshot:
    execution_id: str
    budget: ResourceBudget
    consumed: Mapping[ResourceUnit, int]
    reserved: Mapping[ResourceUnit, int]
    observed_at: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "execution_id", require_text(self.execution_id, "execution_id"))
        require_aware(self.observed_at, "observed_at")
        for name in ("consumed", "reserved"):
            copy: dict[ResourceUnit, int] = {}
            for unit, amount in getattr(self, name).items():
                if (
                    not isinstance(unit, ResourceUnit)
                    or not isinstance(amount, int)
                    or isinstance(amount, bool)
                    or amount < 0
                    or amount > _MAX_LONG
                ):
                    raise ValueError(f"{name} must contain amounts in [0, Long.MAX_VALUE]")
                copy[unit] = amount
            object.__setattr__(self, name, MappingProxyType(copy))

    def remaining(self, unit: ResourceUnit) -> int:
        limit = self.budget.limit(unit)
        if limit == _MAX_LONG:
            return _MAX_LONG
        used = self.consumed.get(unit, 0)
        held = self.reserved.get(unit, 0)
        return max(0, limit - min(limit, _saturated_add(used, held)))

    def deadline_exceeded(self) -> bool:
        return self.observed_at >= self.budget.deadline

    def over_budget(self) -> bool:
        for unit in ResourceUnit:
            limit = self.budget.limit(unit)
            if limit == _MAX_LONG:
                continue
            if _saturated_add(self.consumed.get(unit, 0), self.reserved.get(unit, 0)) > limit:
                return True
        return False

    def exhausted(self) -> bool:
        return any(
            self.budget.limit(unit) != _MAX_LONG and self.remaining(unit) == 0
            for unit in ResourceUnit
        )


def _saturated_add(left: int, right: int) -> int:
    return min(_MAX_LONG, left + right)


class ResourceBudgetError(RuntimeError):
    """Resource budget, reservation lifecycle or lease ownership violation."""


class BudgetReservationInUseError(ResourceBudgetError):
    """A reservation is still owned by a live worker."""


class BudgetReservationRecovery(StrEnum):
    NONE = "NONE"
    EXPIRED_BEFORE_START = "EXPIRED_BEFORE_START"
    EXPIRED_AFTER_START_CONSERVATIVELY_CHARGED = "EXPIRED_AFTER_START_CONSERVATIVELY_CHARGED"
    EXPLICITLY_RELEASED = "EXPLICITLY_RELEASED"


@dataclass(frozen=True, slots=True)
class BudgetReservationLease:
    """Fenced ownership view of a compute-budget reservation.

    A lease is not permission to repeat work. `operation_started_at` must be written before
    invoking a provider; if that lease expires, recovery conservatively charges the unknown work.
    """

    reservation_id: str
    execution_id: str
    reserved: ResourceUsage
    created_at: datetime
    owner_id: str = ""
    fencing_token: int = 0
    lease_expires_at: datetime | None = None
    operation_started_at: datetime | None = None
    status: ReservationStatus = ReservationStatus.ACTIVE
    actual_usage: ResourceUsage | None = None
    recovery: BudgetReservationRecovery = BudgetReservationRecovery.NONE

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "reservation_id", require_text(self.reservation_id, "reservation_id")
        )
        object.__setattr__(self, "execution_id", require_text(self.execution_id, "execution_id"))
        require_aware(self.created_at, "created_at")
        owner = self.owner_id.strip() if isinstance(self.owner_id, str) else ""
        object.__setattr__(self, "owner_id", owner)
        if (
            not isinstance(self.fencing_token, int)
            or isinstance(self.fencing_token, bool)
            or self.fencing_token < 0
        ):
            raise ValueError("fencing_token cannot be negative")
        if (not owner) != (self.lease_expires_at is None):
            raise ValueError("owner and lease expiry must either both be present or both be absent")
        if owner and self.fencing_token < 1:
            raise ValueError("owned reservations require a positive fencing token")
        if self.lease_expires_at is not None:
            require_aware(self.lease_expires_at, "lease_expires_at")
        if self.operation_started_at is not None:
            require_aware(self.operation_started_at, "operation_started_at")
            if not owner:
                raise ValueError("only an owned reservation can have an operation-start marker")
        if not isinstance(self.status, ReservationStatus):
            raise ValueError("invalid reservation status")
        if not isinstance(self.recovery, BudgetReservationRecovery):
            raise ValueError("invalid reservation recovery outcome")
        if (
            self.status == ReservationStatus.ACTIVE
            and self.recovery != BudgetReservationRecovery.NONE
        ):
            raise ValueError("active reservations cannot carry a terminal recovery outcome")
        if (self.status == ReservationStatus.COMMITTED) != (self.actual_usage is not None):
            raise ValueError("actual usage is required exactly for committed reservations")
        if (
            self.recovery == BudgetReservationRecovery.EXPIRED_AFTER_START_CONSERVATIVELY_CHARGED
            and (
                self.status != ReservationStatus.COMMITTED
                or self.operation_started_at is None
                or not owner
            )
        ):
            raise ValueError(
                "conservative expiry recovery requires committed, owned, started work"
            )
        if (
            self.recovery == BudgetReservationRecovery.EXPIRED_BEFORE_START
            and (
                self.status != ReservationStatus.RELEASED
                or self.operation_started_at is not None
                or not owner
            )
        ):
            raise ValueError(
                "pre-start expiry recovery requires released, owned, unstarted work"
            )
        if (
            self.recovery == BudgetReservationRecovery.EXPLICITLY_RELEASED
            and (
                self.status != ReservationStatus.RELEASED
                or self.operation_started_at is not None
            )
        ):
            raise ValueError("explicit release requires released work that never started")

    @property
    def operation_started(self) -> bool:
        return self.operation_started_at is not None


class LeasedResourceBudgetLedger:
    """Protocol-like base for reservation ledgers with owner and fencing semantics."""

    def acquire_lease(
        self,
        execution_id: str,
        reservation_id: str,
        owner_id: str,
        requested: ResourceUsage,
        lease_expires_at: datetime,
        at: datetime,
    ) -> BudgetReservationLease:
        raise NotImplementedError

    def mark_operation_started(
        self,
        execution_id: str,
        reservation_id: str,
        owner_id: str,
        fencing_token: int,
        at: datetime,
    ) -> BudgetReservationLease:
        raise NotImplementedError

    def renew_lease(
        self,
        execution_id: str,
        reservation_id: str,
        owner_id: str,
        fencing_token: int,
        lease_expires_at: datetime,
        at: datetime,
    ) -> BudgetReservationLease:
        raise NotImplementedError

    def commit_owned(
        self,
        execution_id: str,
        reservation_id: str,
        owner_id: str,
        fencing_token: int,
        actual: ResourceUsage,
        at: datetime,
    ) -> ResourceBudgetSnapshot:
        raise NotImplementedError

    def release_owned_before_start(
        self,
        execution_id: str,
        reservation_id: str,
        owner_id: str,
        fencing_token: int,
        at: datetime,
    ) -> ResourceBudgetSnapshot:
        raise NotImplementedError

    def recover_expired_reservations(self, execution_id: str, at: datetime, maximum: int) -> int:
        raise NotImplementedError

    def find_lease(self, execution_id: str, reservation_id: str) -> BudgetReservationLease | None:
        raise NotImplementedError


class InMemoryResourceBudgetLedger(LeasedResourceBudgetLedger):
    """Synchronized in-memory reference ledger with idempotency, leases and fencing.

    This adapter mirrors the Java mechanism's concurrency and recovery contract. M5 will provide
    a durable PostgreSQL implementation; process-restart persistence is not claimed here.
    """

    @dataclass
    class _Account:
        budget: ResourceBudget
        consumed: dict[ResourceUnit, int]
        reservations: dict[str, BudgetReservationLease]

    def __init__(self) -> None:
        self._accounts: dict[str, InMemoryResourceBudgetLedger._Account] = {}
        self._lock = threading.RLock()

    def register(self, execution_id: str, budget: ResourceBudget) -> None:
        normalized = require_text(execution_id, "execution_id")
        with self._lock:
            if normalized in self._accounts:
                raise ResourceBudgetError("budget already registered")
            self._accounts[normalized] = self._Account(budget, {}, {})

    def ensure_registered(self, execution_id: str, budget: ResourceBudget) -> None:
        try:
            self.register(execution_id, budget)
        except ResourceBudgetError as err:
            existing = self.snapshot(execution_id, datetime.now(UTC))
            if existing.budget != budget:
                raise PermissionError(
                    "execution is already bound to a different resource budget"
                ) from err

    def reserve(
        self, execution_id: str, reservation_id: str, requested: ResourceUsage, at: datetime
    ) -> BudgetReservation:
        account = self._account(execution_id)
        key = require_text(reservation_id, "reservation_id")
        require_aware(at, "at")
        with self._lock:
            self._require_before_deadline(account, at)
            existing = account.reservations.get(key)
            if existing is not None:
                if existing.reserved != requested:
                    raise PermissionError("reservation ID reused with different amounts")
                if existing.owner_id:
                    raise PermissionError("owned reservation requires its fencing token")
                if existing.status == ReservationStatus.RELEASED:
                    raise ResourceBudgetError("released reservation ID cannot be reused")
                return self._legacy(existing)
            self._ensure_available(account, requested)
            created = BudgetReservationLease(key, execution_id, requested, at)
            account.reservations[key] = created
            return self._legacy(created)

    def commit(
        self, execution_id: str, reservation_id: str, actual: ResourceUsage, at: datetime
    ) -> ResourceBudgetSnapshot:
        account = self._account(execution_id)
        key = require_text(reservation_id, "reservation_id")
        require_aware(at, "at")
        with self._lock:
            current = self._require_reservation(account, key)
            if current.owner_id:
                raise PermissionError("owned reservation requires its fencing token")
            return self._commit_locked(
                execution_id, account, current, actual, at, BudgetReservationRecovery.NONE
            )

    def release(
        self, execution_id: str, reservation_id: str, at: datetime
    ) -> ResourceBudgetSnapshot:
        account = self._account(execution_id)
        key = require_text(reservation_id, "reservation_id")
        require_aware(at, "at")
        with self._lock:
            current = self._require_reservation(account, key)
            if current.owner_id:
                raise PermissionError("owned reservation requires its fencing token")
            if current.status == ReservationStatus.RELEASED:
                return self._snapshot(execution_id, account, at)
            if current.status != ReservationStatus.ACTIVE:
                raise ResourceBudgetError("committed reservation cannot be released")
            account.reservations[key] = self._copy(
                current,
                status=ReservationStatus.RELEASED,
                recovery=BudgetReservationRecovery.EXPLICITLY_RELEASED,
            )
            return self._snapshot(execution_id, account, at)

    def reservation(self, execution_id: str, reservation_id: str) -> BudgetReservation | None:
        account = self._account(execution_id)
        with self._lock:
            value = account.reservations.get(reservation_id)
            return self._legacy(value) if value is not None else None

    def snapshot(self, execution_id: str, at: datetime) -> ResourceBudgetSnapshot:
        account = self._account(execution_id)
        require_aware(at, "at")
        with self._lock:
            self._recover_expired_locked(execution_id, account, at, 2**31 - 1)
            return self._snapshot(execution_id, account, at)

    def acquire_lease(
        self,
        execution_id: str,
        reservation_id: str,
        owner_id: str,
        requested: ResourceUsage,
        lease_expires_at: datetime,
        at: datetime,
    ) -> BudgetReservationLease:
        execution = require_text(execution_id, "execution_id")
        key = require_text(reservation_id, "reservation_id")
        owner = require_text(owner_id, "owner_id")
        require_aware(lease_expires_at, "lease_expires_at")
        require_aware(at, "at")
        with self._lock:
            account = self._account(execution)
            self._require_before_deadline(account, at)
            if not lease_expires_at > at:
                raise ValueError("lease must expire after acquisition time")
            self._recover_expired_locked(execution, account, at, 2**31 - 1)
            existing = account.reservations.get(key)
            if existing is not None:
                if existing.reserved != requested:
                    raise PermissionError(
                        "reservation identity reused with a different resource amount"
                    )
                if existing.status == ReservationStatus.COMMITTED:
                    return existing
                if existing.status == ReservationStatus.ACTIVE:
                    raise BudgetReservationInUseError(
                        f"reservation is still owned by {existing.owner_id or "an unowned worker"}"
                    )
                if (
                    existing.recovery != BudgetReservationRecovery.EXPIRED_BEFORE_START
                    or existing.operation_started
                ):
                    raise ResourceBudgetError(
                        "released reservation is not eligible for safe lease reclamation"
                    )
                reclaimed = self._copy(
                    existing,
                    owner_id=owner,
                    fencing_token=existing.fencing_token + 1,
                    lease_expires_at=lease_expires_at,
                    operation_started_at=None,
                    status=ReservationStatus.ACTIVE,
                    actual_usage=None,
                    recovery=BudgetReservationRecovery.NONE,
                )
                account.reservations[key] = reclaimed
                return reclaimed
            self._ensure_available(account, requested)
            created = BudgetReservationLease(
                key,
                execution,
                requested,
                at,
                owner,
                1,
                lease_expires_at,
            )
            account.reservations[key] = created
            return created

    def mark_operation_started(
        self,
        execution_id: str,
        reservation_id: str,
        owner_id: str,
        fencing_token: int,
        at: datetime,
    ) -> BudgetReservationLease:
        account = self._account(execution_id)
        with self._lock:
            current = self._require_owned(account, reservation_id, owner_id, fencing_token, at)
            if current.status != ReservationStatus.ACTIVE or current.operation_started:
                raise PermissionError("reservation operation start is not a valid first transition")
            started = self._copy(current, operation_started_at=at)
            account.reservations[reservation_id] = started
            return started

    def renew_lease(
        self,
        execution_id: str,
        reservation_id: str,
        owner_id: str,
        fencing_token: int,
        lease_expires_at: datetime,
        at: datetime,
    ) -> BudgetReservationLease:
        account = self._account(execution_id)
        require_aware(lease_expires_at, "lease_expires_at")
        with self._lock:
            current = self._require_owned(account, reservation_id, owner_id, fencing_token, at)
            if current.status != ReservationStatus.ACTIVE or not current.operation_started:
                raise PermissionError("only a started active reservation can renew its lease")
            if not lease_expires_at > at or not lease_expires_at > current.lease_expires_at:
                raise ValueError("renewed lease must extend beyond the current lease")
            renewed = self._copy(current, lease_expires_at=lease_expires_at)
            account.reservations[reservation_id] = renewed
            return renewed

    def commit_owned(
        self,
        execution_id: str,
        reservation_id: str,
        owner_id: str,
        fencing_token: int,
        actual: ResourceUsage,
        at: datetime,
    ) -> ResourceBudgetSnapshot:
        account = self._account(execution_id)
        with self._lock:
            current = self._require_owned(account, reservation_id, owner_id, fencing_token, at)
            if not current.operation_started:
                raise PermissionError("cannot commit a reservation before operation start")
            return self._commit_locked(
                execution_id, account, current, actual, at, BudgetReservationRecovery.NONE
            )

    def release_owned_before_start(
        self,
        execution_id: str,
        reservation_id: str,
        owner_id: str,
        fencing_token: int,
        at: datetime,
    ) -> ResourceBudgetSnapshot:
        account = self._account(execution_id)
        with self._lock:
            current = self._require_owned(account, reservation_id, owner_id, fencing_token, at)
            if current.operation_started:
                raise PermissionError("started work cannot be released")
            account.reservations[reservation_id] = self._copy(
                current,
                fencing_token=current.fencing_token + 1,
                status=ReservationStatus.RELEASED,
                recovery=BudgetReservationRecovery.EXPLICITLY_RELEASED,
            )
            return self._snapshot(execution_id, account, at)

    def recover_expired_reservations(self, execution_id: str, at: datetime, maximum: int) -> int:
        if not isinstance(maximum, int) or isinstance(maximum, bool) or maximum < 1:
            raise ValueError("maximum must be positive")
        account = self._account(execution_id)
        with self._lock:
            return self._recover_expired_locked(execution_id, account, at, maximum)

    def find_lease(self, execution_id: str, reservation_id: str) -> BudgetReservationLease | None:
        account = self._account(execution_id)
        with self._lock:
            return account.reservations.get(reservation_id)

    def _recover_expired_locked(
        self, execution_id: str, account: _Account, at: datetime, maximum: int
    ) -> int:
        require_aware(at, "at")
        expired = sorted(
            account.reservations.items(),
            key=lambda item: (
                item[1].operation_started,
                item[1].lease_expires_at or datetime.max.replace(tzinfo=UTC),
                item[0],
            ),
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
                replacement_value = self._copy(
                    current,
                    fencing_token=current.fencing_token + 1,
                    status=ReservationStatus.RELEASED,
                    recovery=BudgetReservationRecovery.EXPIRED_BEFORE_START,
                )
            else:
                conservative = self._conservative_charge(account, current)
                self._add_consumed(account, conservative)
                replacement_value = self._copy(
                    current,
                    fencing_token=current.fencing_token + 1,
                    status=ReservationStatus.COMMITTED,
                    actual_usage=conservative,
                    recovery=BudgetReservationRecovery.EXPIRED_AFTER_START_CONSERVATIVELY_CHARGED,
                )
            account.reservations[key] = replacement_value
            recovered += 1
        return recovered

    def _conservative_charge(
        self, account: _Account, recovering: BudgetReservationLease
    ) -> ResourceUsage:
        charge: dict[ResourceUnit, int] = {}
        for unit in ResourceUnit:
            limit = account.budget.limit(unit)
            if limit == _MAX_LONG:
                charge[unit] = recovering.reserved.amount(unit)
                continue
            consumed = account.consumed.get(unit, 0)
            other_held = max(
                0, self._reserved_for(account, unit) - recovering.reserved.amount(unit)
            )
            used_and_other_held = _saturated_add(consumed, other_held)
            charge[unit] = max(0, limit - min(limit, used_and_other_held))
        return ResourceUsage(charge)

    def _commit_locked(
        self,
        execution_id: str,
        account: _Account,
        current: BudgetReservationLease,
        actual: ResourceUsage,
        at: datetime,
        recovery: BudgetReservationRecovery,
    ) -> ResourceBudgetSnapshot:
        if current.status == ReservationStatus.COMMITTED:
            if current.actual_usage != actual:
                raise ResourceBudgetError(
                    "committed reservation cannot be charged with different actual usage"
                )
            return self._snapshot(execution_id, account, at)
        if current.status != ReservationStatus.ACTIVE:
            raise ResourceBudgetError("released reservation cannot be committed")
        self._add_consumed(account, actual)
        account.reservations[current.reservation_id] = self._copy(
            current,
            status=ReservationStatus.COMMITTED,
            actual_usage=actual,
            recovery=recovery,
        )
        return self._snapshot(execution_id, account, at)

    @staticmethod
    def _add_consumed(account: _Account, actual: ResourceUsage) -> None:
        for unit in ResourceUnit:
            account.consumed[unit] = _saturated_add(
                account.consumed.get(unit, 0), actual.amount(unit)
            )

    @staticmethod
    def _ensure_available(account: _Account, requested: ResourceUsage) -> None:
        for unit in ResourceUnit:
            limit = account.budget.limit(unit)
            if limit == _MAX_LONG:
                continue
            consumed = account.consumed.get(unit, 0)
            if consumed > limit:
                raise ResourceBudgetError(f"resource budget already exceeded for {unit.value}")
            held = InMemoryResourceBudgetLedger._reserved_for(account, unit)
            available = limit - consumed
            if held > available or requested.amount(unit) > available - held:
                raise ResourceBudgetError(f"resource budget exceeded for {unit.value}")

    @staticmethod
    def _reserved_for(account: _Account, unit: ResourceUnit) -> int:
        total = 0
        for reservation in account.reservations.values():
            if reservation.status == ReservationStatus.ACTIVE:
                total = _saturated_add(total, reservation.reserved.amount(unit))
        return total

    @staticmethod
    def _snapshot(execution_id: str, account: _Account, at: datetime) -> ResourceBudgetSnapshot:
        reserved = {unit: 0 for unit in ResourceUnit}
        for reservation in account.reservations.values():
            if reservation.status != ReservationStatus.ACTIVE:
                continue
            for unit in ResourceUnit:
                reserved[unit] = _saturated_add(
                    reserved[unit],
                    reservation.reserved.amount(unit),
                )
        return ResourceBudgetSnapshot(
            execution_id, account.budget, dict(account.consumed), reserved, at
        )

    @staticmethod
    def _require_owned(
        account: _Account, reservation_id: str, owner_id: str, fencing_token: int, at: datetime
    ) -> BudgetReservationLease:
        require_aware(at, "at")
        current = InMemoryResourceBudgetLedger._require_reservation(account, reservation_id)
        if (
            current.status != ReservationStatus.ACTIVE
            or current.owner_id != owner_id
            or current.fencing_token != fencing_token
            or current.lease_expires_at is None
            or current.lease_expires_at <= at
        ):
            raise PermissionError("budget reservation owner or fencing token is stale")
        return current

    @staticmethod
    def _require_reservation(account: _Account, reservation_id: str) -> BudgetReservationLease:
        value = account.reservations.get(reservation_id)
        if value is None:
            raise KeyError(f"unknown budget reservation: {reservation_id}")
        return value

    @staticmethod
    def _copy(source: BudgetReservationLease, **changes: object) -> BudgetReservationLease:
        return replace(source, **changes)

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

    @staticmethod
    def _require_before_deadline(account: _Account, at: datetime) -> None:
        if at >= account.budget.deadline:
            raise ResourceBudgetError("execution deadline exceeded")

    def _account(self, execution_id: str) -> _Account:
        key = require_text(execution_id, "execution_id")
        with self._lock:
            account = self._accounts.get(key)
        if account is None:
            raise KeyError(f"unknown resource budget execution: {key}")
        return account


@dataclass(frozen=True, slots=True)
class UncertaintySignal:
    dimension: UncertaintyDimension
    uncertainty: float
    rationale: str
    evidence_count: int

    def __post_init__(self) -> None:
        if not math.isfinite(self.uncertainty) or not 0 <= self.uncertainty <= 1:
            raise ValueError("uncertainty must be in [0,1]")
        object.__setattr__(self, "rationale", require_text(self.rationale, "rationale"))
        if self.evidence_count < 0:
            raise ValueError("evidence_count cannot be negative")


@dataclass(frozen=True, slots=True)
class UncertaintyReference:
    assessment_id: str
    version: int
    execution_id: str
    memory_scope_id: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "assessment_id", require_text(self.assessment_id, "assessment_id"))
        object.__setattr__(self, "execution_id", require_text(self.execution_id, "execution_id"))
        object.__setattr__(
            self, "memory_scope_id", require_text(self.memory_scope_id, "memory_scope_id")
        )
        if self.version < 1:
            raise ValueError("uncertainty assessment version must be positive")


@dataclass(frozen=True, slots=True)
class CalibrationMetadata:
    status: CalibrationStatus = CalibrationStatus.NOT_CALIBRATED
    profile_id: str = ""
    target_id: str = ""
    profile_version: int = 0
    validation_evidence_reference: str = ""
    validation_sample_count: int = 0

    def __post_init__(self) -> None:
        for field_name in ("profile_id", "target_id", "validation_evidence_reference"):
            object.__setattr__(self, field_name, getattr(self, field_name).strip())
        if self.profile_version < 0 or self.validation_sample_count < 0:
            raise ValueError("calibration counters cannot be negative")
        if self.status == CalibrationStatus.CALIBRATED:
            if (
                not self.profile_id
                or not self.target_id
                or self.profile_version < 1
                or not self.validation_evidence_reference
                or self.validation_sample_count < 1
            ):
                raise ValueError(
                    "calibrated status requires exact profile and independent validation evidence"
                )
        elif (
            self.profile_id
            or self.target_id
            or self.profile_version
            or self.validation_evidence_reference
            or self.validation_sample_count
        ):
            raise ValueError("uncalibrated status cannot carry calibration evidence")

    @classmethod
    def not_calibrated(cls) -> CalibrationMetadata:
        return cls()


@dataclass(frozen=True, slots=True)
class UncertaintyAssessment:
    reference: UncertaintyReference
    assessed_at: datetime
    valid_until: datetime
    provenance_reference: str
    calibration: CalibrationMetadata
    signals: Mapping[UncertaintyDimension, UncertaintySignal]

    def __post_init__(self) -> None:
        require_aware(self.assessed_at, "assessed_at")
        require_aware(self.valid_until, "valid_until")
        if self.valid_until <= self.assessed_at:
            raise ValueError("uncertainty validity must end after assessment")
        object.__setattr__(
            self,
            "provenance_reference",
            require_text(self.provenance_reference, "provenance_reference"),
        )
        copy = dict(self.signals)
        if set(copy) != set(UncertaintyDimension):
            raise ValueError(
                "assessment must contain exactly EVIDENCE, HYPOTHESIS and PLAN uncertainty"
            )
        for dimension, signal in copy.items():
            if signal.dimension != dimension:
                raise ValueError("uncertainty map key does not match signal dimension")
        object.__setattr__(self, "signals", MappingProxyType(copy))

    def maximum_uncertainty(self) -> float:
        return max(signal.uncertainty for signal in self.signals.values())

    def is_current_for(self, execution_id: str, memory_scope_id: str, now: datetime) -> bool:
        require_aware(now, "now")
        return (
            self.reference.execution_id == execution_id
            and self.reference.memory_scope_id == memory_scope_id
            and self.assessed_at <= now < self.valid_until
        )

    def calibrated_by(self, profile: UncertaintyCalibrationProfile) -> UncertaintyAssessment:
        if (
            profile.scope_id.value != self.reference.memory_scope_id
            or profile.status != CalibrationProfileStatus.ACTIVE
        ):
            raise PermissionError("calibration profile must be active and match assessment scope")
        transformed = {
            dimension: replace(
                signal,
                uncertainty=profile.calibrate(dimension, signal.uncertainty),
                rationale=f"{signal.rationale} [calibrated-profile={profile.id}]",
            )
            for dimension, signal in self.signals.items()
        }
        metadata = CalibrationMetadata(
            CalibrationStatus.CALIBRATED,
            profile.id,
            profile.target_id,
            profile.version,
            profile.validation_dataset_fingerprint,
            profile.validation_sample_count,
        )
        return replace(self, calibration=metadata, signals=transformed)

    def shadow_calibrated_by(self, profile: UncertaintyCalibrationProfile) -> UncertaintyAssessment:
        if (
            profile.status != CalibrationProfileStatus.TRAINED
            or profile.scope_id.value != self.reference.memory_scope_id
        ):
            raise PermissionError(
                "shadow calibration requires a TRAINED profile matching assessment scope"
            )
        transformed = {
            dimension: replace(
                signal,
                uncertainty=profile.calibrate(dimension, signal.uncertainty),
                rationale=f"{signal.rationale} [SHADOW calibration profile={profile.id}]",
            )
            for dimension, signal in self.signals.items()
        }
        return replace(
            self,
            provenance_reference=(
                f"{self.provenance_reference}|shadow-profile={profile.id}:"
                f"{profile.version}"
            ),
            calibration=CalibrationMetadata.not_calibrated(),
            signals=transformed,
        )


@dataclass(frozen=True, slots=True)
class PlannerBudgetDownshift:
    reduction_percent: int = 50
    policy_id: str = "b6-resource-margin-downshift-v1"

    def __post_init__(self) -> None:
        if not 1 <= self.reduction_percent <= 90:
            raise ValueError("planner budget reduction must be between 1 and 90 percent")
        object.__setattr__(self, "policy_id", require_text(self.policy_id, "policy_id"))


@dataclass(frozen=True, slots=True)
class MetaControlDecision:
    action: MetaControlAction
    reason: MetaControlReason
    resume_condition: ResumeCondition | None
    explanation: str
    maximum_uncertainty: float
    planner_budget_downshift: PlannerBudgetDownshift | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "explanation", require_text(self.explanation, "explanation"))
        if not math.isfinite(self.maximum_uncertainty) or not 0 <= self.maximum_uncertainty <= 1:
            raise ValueError("maximum uncertainty must be in [0,1]")
        expected = {
            MetaControlAction.REQUEST_EVIDENCE: {ResumeCondition.NEW_EVIDENCE},
            MetaControlAction.INTERRUPT_FOR_HUMAN: {
                ResumeCondition.HUMAN_DECISION,
                ResumeCondition.BUDGET_REPLENISHED,
            },
            MetaControlAction.STOP: {ResumeCondition.NEVER},
            MetaControlAction.CONTINUE: {None},
            MetaControlAction.REDUCE_COMPUTATION: {None},
        }
        if self.resume_condition not in expected[self.action]:
            raise ValueError("invalid resume condition for meta-control action")
        if (self.action == MetaControlAction.REDUCE_COMPUTATION) != (
            self.planner_budget_downshift is not None
        ):
            raise ValueError("planner downshift must exist exactly for REDUCE_COMPUTATION")


@dataclass(frozen=True, slots=True)
class MetaControlPolicy:
    evidence_request_uncertainty: float
    human_review_uncertainty: float
    low_resource_remaining_fraction: float
    planner_budget_reduction_percent: int = 50

    def __post_init__(self) -> None:
        values = (
            self.evidence_request_uncertainty,
            self.human_review_uncertainty,
            self.low_resource_remaining_fraction,
        )
        if any(not math.isfinite(value) or not 0 <= value <= 1 for value in values):
            raise ValueError("meta-control thresholds must be in [0,1]")
        if self.human_review_uncertainty < self.evidence_request_uncertainty:
            raise ValueError("human-review threshold cannot be lower than evidence threshold")
        if not 1 <= self.planner_budget_reduction_percent <= 90:
            raise ValueError("planner budget reduction must be in [1,90]")


class MetaControlGovernor:
    def __init__(self, policy: MetaControlPolicy) -> None:
        self._policy = policy

    def evaluate(
        self,
        budget: ResourceBudgetSnapshot,
        uncertainty: UncertaintyAssessment,
        required_for_next_step: ResourceUsage,
        now: datetime,
    ) -> MetaControlDecision:
        require_aware(now, "now")
        maximum = uncertainty.maximum_uncertainty()
        if budget.over_budget():
            return self._decision(
                MetaControlAction.STOP,
                MetaControlReason.REQUIRED_RESOURCE_EXHAUSTED,
                ResumeCondition.NEVER,
                "actual resource consumption exceeded its configured limit",
                maximum,
            )
        if now >= budget.budget.deadline:
            return self._decision(
                MetaControlAction.STOP,
                MetaControlReason.DEADLINE_EXCEEDED,
                ResumeCondition.NEVER,
                "execution deadline has passed",
                maximum,
            )
        blocked = any(
            required_for_next_step.amount(unit) > budget.remaining(unit) for unit in ResourceUnit
        )
        if blocked:
            return self._decision(
                MetaControlAction.INTERRUPT_FOR_HUMAN,
                MetaControlReason.REQUIRED_RESOURCE_EXHAUSTED,
                ResumeCondition.BUDGET_REPLENISHED,
                (
                    "the next step cannot fit the remaining resource budget; wait for "
                    "authorized replenishment"
                ),
                maximum,
            )
        if maximum >= self._policy.human_review_uncertainty:
            return self._decision(
                MetaControlAction.INTERRUPT_FOR_HUMAN,
                MetaControlReason.UNCERTAINTY_REQUIRES_HUMAN_REVIEW,
                ResumeCondition.HUMAN_DECISION,
                "uncertainty exceeds the human-review threshold",
                maximum,
            )
        if maximum >= self._policy.evidence_request_uncertainty:
            return self._decision(
                MetaControlAction.REQUEST_EVIDENCE,
                MetaControlReason.UNCERTAINTY_REQUIRES_EVIDENCE,
                ResumeCondition.NEW_EVIDENCE,
                "additional evidence is required before continuing",
                maximum,
            )
        low_margin = any(
            required_for_next_step.amount(unit) > 0
            and budget.budget.limit(unit) != _MAX_LONG
            and budget.budget.limit(unit) > 0
            and budget.remaining(unit) / budget.budget.limit(unit)
            <= self._policy.low_resource_remaining_fraction
            for unit in ResourceUnit
        )
        if low_margin:
            return MetaControlDecision(
                MetaControlAction.REDUCE_COMPUTATION,
                MetaControlReason.RESOURCE_MARGIN_LOW,
                None,
                (
                    "resource margin for the next step is low; reduce the next planner "
                    "call compute limits"
                ),
                maximum,
                PlannerBudgetDownshift(self._policy.planner_budget_reduction_percent),
            )
        return self._decision(
            MetaControlAction.CONTINUE,
            MetaControlReason.WITHIN_BUDGET_AND_UNCERTAINTY,
            None,
            "uncertainty and declared next-step resource requirements are within policy",
            maximum,
        )

    @staticmethod
    def _decision(
        action: MetaControlAction,
        reason: MetaControlReason,
        resume: ResumeCondition | None,
        explanation: str,
        uncertainty: float,
    ) -> MetaControlDecision:
        return MetaControlDecision(action, reason, resume, explanation, uncertainty)


@dataclass(frozen=True, slots=True)
class UncertaintyGovernanceDirective:
    assessment_reference: UncertaintyReference
    calibration_status: CalibrationStatus
    calibration_profile_id: str
    calibration_target_id: str
    calibration_profile_version: int
    evidence_uncertainty: float
    hypothesis_uncertainty: float
    plan_uncertainty: float
    minimum_distinct_memory_kinds: int
    minimum_distinct_workspace_kinds: int
    require_alternative_hypothesis_review: bool
    require_independent_plan_verification: bool

    BROADER_EVIDENCE_THRESHOLD = 0.65
    ALTERNATIVE_HYPOTHESIS_THRESHOLD = 0.70
    INDEPENDENT_PLAN_VERIFICATION_THRESHOLD = 0.70

    def __post_init__(self) -> None:
        object.__setattr__(self, "calibration_profile_id", self.calibration_profile_id.strip())
        object.__setattr__(self, "calibration_target_id", self.calibration_target_id.strip())
        for value in (
            self.evidence_uncertainty,
            self.hypothesis_uncertainty,
            self.plan_uncertainty,
        ):
            if not math.isfinite(value) or not 0 <= value <= 1:
                raise ValueError("uncertainty values must be in [0,1]")
        if (
            not 1 <= self.minimum_distinct_memory_kinds <= 4
            or not 1 <= self.minimum_distinct_workspace_kinds <= 6
        ):
            raise ValueError("diversity requirements outside supported bounds")
        if self.calibration_status == CalibrationStatus.NOT_CALIBRATED:
            if (
                self.calibration_profile_id
                or self.calibration_target_id
                or self.calibration_profile_version
                or self.minimum_distinct_memory_kinds != 1
                or self.minimum_distinct_workspace_kinds != 1
                or self.require_alternative_hypothesis_review
                or self.require_independent_plan_verification
            ):
                raise PermissionError(
                    "uncalibrated uncertainty cannot activate calibrated governance thresholds"
                )
        elif (
            not self.calibration_profile_id
            or not self.calibration_target_id
            or self.calibration_profile_version < 1
        ):
            raise ValueError("calibrated governance requires exact profile identity and version")

    @classmethod
    def from_assessment(cls, assessment: UncertaintyAssessment) -> UncertaintyGovernanceDirective:
        calibrated = assessment.calibration.status == CalibrationStatus.CALIBRATED
        evidence = assessment.signals[UncertaintyDimension.EVIDENCE].uncertainty
        hypothesis = assessment.signals[UncertaintyDimension.HYPOTHESIS].uncertainty
        plan = assessment.signals[UncertaintyDimension.PLAN].uncertainty
        if not calibrated:
            return cls(
                assessment.reference,
                CalibrationStatus.NOT_CALIBRATED,
                "",
                "",
                0,
                evidence,
                hypothesis,
                plan,
                1,
                1,
                False,
                False,
            )
        return cls(
            assessment.reference,
            CalibrationStatus.CALIBRATED,
            assessment.calibration.profile_id,
            assessment.calibration.target_id,
            assessment.calibration.profile_version,
            evidence,
            hypothesis,
            plan,
            2 if evidence >= cls.BROADER_EVIDENCE_THRESHOLD else 1,
            2 if evidence >= cls.BROADER_EVIDENCE_THRESHOLD else 1,
            hypothesis >= cls.ALTERNATIVE_HYPOTHESIS_THRESHOLD,
            plan >= cls.INDEPENDENT_PLAN_VERIFICATION_THRESHOLD,
        )

    @property
    def calibrated(self) -> bool:
        return self.calibration_status == CalibrationStatus.CALIBRATED


@dataclass(frozen=True, slots=True)
class UncertaintyCalibrationObservation:
    sample_id: str
    scope_id: MemoryScopeId
    target_id: str
    dimension: UncertaintyDimension
    predicted_uncertainty: float
    realized_error: bool
    label_evidence: EvidenceReference
    observed_at: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "sample_id", require_text(self.sample_id, "sample_id"))
        object.__setattr__(self, "target_id", require_text(self.target_id, "target_id"))
        if (
            not math.isfinite(self.predicted_uncertainty)
            or not 0 <= self.predicted_uncertainty <= 1
        ):
            raise ValueError("predicted uncertainty must be in [0,1]")
        require_aware(self.observed_at, "observed_at")


@dataclass(frozen=True, slots=True)
class UncertaintyCalibrationBin:
    index: int
    sample_count: int
    mean_predicted_uncertainty: float
    realized_errors: int
    calibrated_uncertainty: float

    def __post_init__(self) -> None:
        if (
            not 0 <= self.index < 10
            or self.sample_count < 0
            or not 0 <= self.realized_errors <= self.sample_count
        ):
            raise ValueError("invalid calibration bin counters")
        if any(
            not math.isfinite(value) or not 0 <= value <= 1
            for value in (self.mean_predicted_uncertainty, self.calibrated_uncertainty)
        ):
            raise ValueError("calibration bin values must be in [0,1]")
        if self.sample_count == 0 and (
            self.mean_predicted_uncertainty or self.realized_errors or self.calibrated_uncertainty
        ):
            raise ValueError("empty calibration bin cannot contain values")


@dataclass(frozen=True, slots=True)
class UncertaintyCalibrationProfile:
    id: str
    scope_id: MemoryScopeId
    target_id: str
    version: int
    bins: Mapping[UncertaintyDimension, tuple[UncertaintyCalibrationBin, ...]]
    training_dataset_fingerprint: str
    validation_dataset_fingerprint: str
    training_sample_count: int
    validation_sample_count: int
    validation_expected_calibration_error: float
    trained_by: str
    reviewed_by: str | None
    activated_by: str | None
    status: CalibrationProfileStatus
    created_at: datetime
    validated_at: datetime | None
    activated_at: datetime | None
    training_sample_id_hashes: frozenset[str]
    training_evidence_hashes: frozenset[str]
    validation_sample_id_hashes: frozenset[str]
    validation_evidence_hashes: frozenset[str]

    def __post_init__(self) -> None:
        object.__setattr__(self, "id", require_text(self.id, "profile id"))
        object.__setattr__(self, "target_id", require_text(self.target_id, "target_id"))
        object.__setattr__(self, "trained_by", require_text(self.trained_by, "trained_by"))
        if self.version < 1 or self.training_sample_count < 1 or self.validation_sample_count < 0:
            raise ValueError("invalid calibration profile counters")
        if set(self.bins) != set(UncertaintyDimension):
            raise ValueError("calibration profile must contain every uncertainty dimension")
        stable_bins = {dimension: tuple(values) for dimension, values in self.bins.items()}
        for values in stable_bins.values():
            if len(values) != 10 or tuple(item.index for item in values) != tuple(range(10)):
                raise ValueError("each calibration dimension requires ten ordered bins")
        object.__setattr__(self, "bins", MappingProxyType(stable_bins))
        for field_name in (
            "training_sample_id_hashes",
            "training_evidence_hashes",
            "validation_sample_id_hashes",
            "validation_evidence_hashes",
        ):
            hashes = frozenset(getattr(self, field_name))
            if any(not _is_sha256(item) for item in hashes):
                raise ValueError(f"{field_name} must contain SHA-256 hashes")
            object.__setattr__(self, field_name, hashes)
        if (
            len(self.training_sample_id_hashes) != self.training_sample_count
            or len(self.training_evidence_hashes) != self.training_sample_count
        ):
            raise ValueError("training hashes must identify every unique training observation")
        if (
            self.training_sample_id_hashes & self.validation_sample_id_hashes
            or self.training_evidence_hashes & self.validation_evidence_hashes
        ):
            raise PermissionError("training and validation datasets must be disjoint")
        if not _is_sha256(self.training_dataset_fingerprint):
            raise ValueError("training dataset fingerprint must be SHA-256")
        if self.validation_dataset_fingerprint and not _is_sha256(
            self.validation_dataset_fingerprint
        ):
            raise ValueError("validation dataset fingerprint must be empty or SHA-256")
        if self.validation_dataset_fingerprint == self.training_dataset_fingerprint:
            raise PermissionError("training and validation datasets must be independent")
        if (
            not math.isfinite(self.validation_expected_calibration_error)
            or not 0 <= self.validation_expected_calibration_error <= 1
        ):
            raise ValueError("validation ECE must be in [0,1]")
        require_aware(self.created_at, "created_at")
        if self.status == CalibrationProfileStatus.TRAINED:
            if (
                self.reviewed_by
                or self.validated_at
                or self.activated_by
                or self.activated_at
                or self.validation_dataset_fingerprint
                or self.validation_sample_count
                or self.validation_sample_id_hashes
                or self.validation_evidence_hashes
            ):
                raise ValueError("TRAINED profile cannot contain review or activation data")
        elif (
            not self.reviewed_by
            or self.validated_at is None
            or not self.validation_dataset_fingerprint
            or self.validation_sample_count < 1
            or len(self.validation_sample_id_hashes) != self.validation_sample_count
            or len(self.validation_evidence_hashes) != self.validation_sample_count
        ):
            raise ValueError(
                "validated profile requires independent validation provenance and reviewer"
            )
        if self.validated_at is not None:
            require_aware(self.validated_at, "validated_at")
        if self.status == CalibrationProfileStatus.ACTIVE and (
            not self.activated_by or self.activated_at is None
        ):
            raise ValueError("ACTIVE profile requires an approver and activation time")
        if self.activated_at is not None:
            require_aware(self.activated_at, "activated_at")

    def calibrate(self, dimension: UncertaintyDimension, predicted: float) -> float:
        if not math.isfinite(predicted) or not 0 <= predicted <= 1:
            raise ValueError("predicted uncertainty must be in [0,1]")
        index = min(9, int(math.floor(predicted * 10.0)))
        selected = self.bins[dimension][index]
        return predicted if selected.sample_count == 0 else selected.calibrated_uncertainty

    def validated(
        self,
        reviewer: str,
        validation_fingerprint: str,
        validation_count: int,
        ece: float,
        at: datetime,
        sample_hashes: frozenset[str],
        evidence_hashes: frozenset[str],
    ) -> UncertaintyCalibrationProfile:
        if self.status != CalibrationProfileStatus.TRAINED:
            raise RuntimeError("only TRAINED calibration profiles can be validated")
        actor = require_text(reviewer, "reviewer")
        if actor == self.trained_by:
            raise PermissionError("trainer cannot independently validate its profile")
        if at < self.created_at:
            raise ValueError("validation cannot predate training")
        return replace(
            self,
            version=self.version + 1,
            validation_dataset_fingerprint=validation_fingerprint,
            validation_sample_count=validation_count,
            validation_expected_calibration_error=ece,
            reviewed_by=actor,
            status=CalibrationProfileStatus.VALIDATED,
            validated_at=at,
            validation_sample_id_hashes=sample_hashes,
            validation_evidence_hashes=evidence_hashes,
        )

    def activate(self, approver: str, at: datetime) -> UncertaintyCalibrationProfile:
        if self.status != CalibrationProfileStatus.VALIDATED:
            raise RuntimeError("only VALIDATED calibration profiles can be activated")
        actor = require_text(approver, "approver")
        if actor in (self.trained_by, self.reviewed_by):
            raise PermissionError("activation requires a third independent actor")
        if at < self.validated_at:  # type: ignore[operator]
            raise ValueError("activation cannot precede validation")
        return replace(
            self,
            version=self.version + 1,
            activated_by=actor,
            status=CalibrationProfileStatus.ACTIVE,
            activated_at=at,
        )

    def retire(self, at: datetime) -> UncertaintyCalibrationProfile:
        if self.status != CalibrationProfileStatus.ACTIVE:
            raise RuntimeError("only ACTIVE profiles can be retired")
        if at < self.activated_at:  # type: ignore[operator]
            raise ValueError("retirement cannot precede activation")
        return replace(self, version=self.version + 1, status=CalibrationProfileStatus.RETIRED)


def _is_sha256(value: str) -> bool:
    return len(value) == 64 and all(character in "0123456789abcdef" for character in value)


def _java_double_hex(value: float) -> str:
    """Normalize Python's hexadecimal float spelling to Java Double.toHexString()."""
    mantissa, exponent = value.hex().split("p", 1)
    if "." in mantissa:
        integer, fraction = mantissa.split(".", 1)
        fraction = fraction.rstrip("0") or "0"
        mantissa = f"{integer}.{fraction}"
    else:
        mantissa += ".0"
    return f"{mantissa}p{int(exponent)}"


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _instant_text(value: datetime) -> str:
    normalized = value.astimezone(UTC)
    rendered = normalized.strftime("%Y-%m-%dT%H:%M:%S")
    micros = normalized.microsecond
    if micros:
        digits = 3 if micros % 1_000 == 0 else 6
        fraction = f"{micros:06d}"[:digits]
        rendered += f".{fraction}"
    return rendered + "Z"


class UncertaintyCalibrationTrainer:
    MINIMUM_TRAINING_SAMPLES_PER_DIMENSION = 20
    MINIMUM_VALIDATION_SAMPLES_PER_DIMENSION = 20
    MAXIMUM_VALIDATION_ECE = 0.15

    def train(
        self,
        scope_id: MemoryScopeId,
        target_id: str,
        observations: tuple[UncertaintyCalibrationObservation, ...],
        trainer: str,
        at: datetime,
    ) -> UncertaintyCalibrationProfile:
        samples = self._checked(scope_id, target_id, observations)
        self._check_unique(samples)
        for dimension in UncertaintyDimension:
            if (
                sum(sample.dimension == dimension for sample in samples)
                < self.MINIMUM_TRAINING_SAMPLES_PER_DIMENSION
            ):
                raise ValueError(
                    f"insufficient training labels for {dimension.value}; minimum is 20"
                )
        bins = {
            dimension: self._build_bins(
                tuple(sample for sample in samples if sample.dimension == dimension)
            )
            for dimension in UncertaintyDimension
        }
        return UncertaintyCalibrationProfile(
            str(uuid.uuid4()),
            scope_id,
            target_id,
            1,
            bins,
            self.fingerprint(samples),
            "",
            len(samples),
            0,
            0.0,
            trainer,
            None,
            None,
            CalibrationProfileStatus.TRAINED,
            at,
            None,
            None,
            self._sample_hashes(samples),
            self._evidence_hashes(samples),
            frozenset(),
            frozenset(),
        )

    def validate(
        self,
        profile: UncertaintyCalibrationProfile,
        holdout: tuple[UncertaintyCalibrationObservation, ...],
        reviewer: str,
    ) -> tuple[UncertaintyCalibrationProfile, float]:
        samples = self._checked(profile.scope_id, profile.target_id, holdout)
        self._check_unique(samples)
        sample_hashes = self._sample_hashes(samples)
        evidence_hashes = self._evidence_hashes(samples)
        if (
            profile.training_sample_id_hashes & sample_hashes
            or profile.training_evidence_hashes & evidence_hashes
        ):
            raise PermissionError(
                "validation data reuses a training sample ID or labelled evidence"
            )
        fingerprint = self.fingerprint(samples)
        if fingerprint == profile.training_dataset_fingerprint:
            raise PermissionError("validation dataset must be independent")
        for dimension in UncertaintyDimension:
            if (
                sum(sample.dimension == dimension for sample in samples)
                < self.MINIMUM_VALIDATION_SAMPLES_PER_DIMENSION
            ):
                raise ValueError(
                    f"insufficient independent validation labels for {dimension.value}"
                )
        ece = self.expected_calibration_error(profile, samples)
        at = max(sample.observed_at for sample in samples)
        validated = profile.validated(
            reviewer, fingerprint, len(samples), ece, at, sample_hashes, evidence_hashes
        )
        if ece > self.MAXIMUM_VALIDATION_ECE:
            raise ValueError(f"calibration profile failed independent validation: ECE={ece:.6f}")
        return validated, ece

    def expected_calibration_error(
        self,
        profile: UncertaintyCalibrationProfile,
        observations: tuple[UncertaintyCalibrationObservation, ...],
    ) -> float:
        samples = self._checked(profile.scope_id, profile.target_id, observations)
        total_weighted_error = 0.0
        for dimension in UncertaintyDimension:
            subset = tuple(item for item in samples if item.dimension == dimension)
            for index in range(10):
                in_bin = tuple(
                    item
                    for item in subset
                    if min(9, int(math.floor(item.predicted_uncertainty * 10))) == index
                )
                if not in_bin:
                    continue
                observed = sum(item.realized_error for item in in_bin) / len(in_bin)
                mean_predicted = sum(item.predicted_uncertainty for item in in_bin) / len(in_bin)
                calibrated = profile.calibrate(dimension, mean_predicted)
                total_weighted_error += (len(in_bin) / len(samples)) * abs(observed - calibrated)
        return total_weighted_error

    @staticmethod
    def _checked(
        scope_id: MemoryScopeId,
        target_id: str,
        observations: tuple[UncertaintyCalibrationObservation, ...],
    ) -> tuple[UncertaintyCalibrationObservation, ...]:
        target = require_text(target_id, "target_id")
        samples = tuple(observations)
        if not samples:
            raise ValueError("calibration dataset cannot be empty")
        if any(sample.scope_id != scope_id or sample.target_id != target for sample in samples):
            raise PermissionError("calibration dataset mixes scopes or target tasks")
        return samples

    @staticmethod
    def _check_unique(samples: tuple[UncertaintyCalibrationObservation, ...]) -> None:
        ids = [sample.sample_id for sample in samples]
        evidence_ids = [
            (sample.label_evidence.evidence_type, sample.label_evidence.evidence_id)
            for sample in samples
        ]
        if len(set(ids)) != len(ids) or len(set(evidence_ids)) != len(evidence_ids):
            raise PermissionError("calibration sample IDs and labelled evidence must be unique")

    @staticmethod
    def _sample_hashes(samples: tuple[UncertaintyCalibrationObservation, ...]) -> frozenset[str]:
        return frozenset(_hash(f"sample:{sample.sample_id}") for sample in samples)

    @staticmethod
    def _evidence_hashes(samples: tuple[UncertaintyCalibrationObservation, ...]) -> frozenset[str]:
        return frozenset(
            _hash(
                (
                    f"evidence:{sample.label_evidence.evidence_type}:"
                    f"{sample.label_evidence.evidence_id}"
                )
            )
            for sample in samples
        )

    @staticmethod
    def _build_bins(
        samples: tuple[UncertaintyCalibrationObservation, ...],
    ) -> tuple[UncertaintyCalibrationBin, ...]:
        result: list[UncertaintyCalibrationBin] = []
        for index in range(10):
            selected = tuple(
                item
                for item in samples
                if min(9, int(math.floor(item.predicted_uncertainty * 10))) == index
            )
            count = len(selected)
            errors = sum(item.realized_error for item in selected)
            mean = sum(item.predicted_uncertainty for item in selected) / count if count else 0.0
            calibrated = (errors + 1.0) / (count + 2.0) if count else 0.0
            result.append(UncertaintyCalibrationBin(index, count, mean, errors, calibrated))
        return tuple(result)

    @staticmethod
    def fingerprint(samples: tuple[UncertaintyCalibrationObservation, ...]) -> str:
        ordered = sorted(samples, key=lambda item: item.sample_id)
        canonical = "\n".join(
            f"{item.sample_id}|{item.scope_id.value}|{item.target_id}|{item.dimension.value}|"
            f"{_java_double_hex(item.predicted_uncertainty)}|{str(item.realized_error).lower()}|"
            f"{item.label_evidence.evidence_type}:{item.label_evidence.evidence_id}|"
            f"{_instant_text(item.observed_at)}"
            for item in ordered
        )
        return _hash(canonical)


class InMemoryUncertaintyCalibrationRepository:
    def __init__(self) -> None:
        self._profiles: dict[str, UncertaintyCalibrationProfile] = {}
        self._lock = threading.RLock()

    def save_new(self, profile: UncertaintyCalibrationProfile) -> None:
        with self._lock:
            if profile.id in self._profiles:
                raise ValueError("calibration profile already exists")
            self._profiles[profile.id] = profile

    def find_by_id(self, profile_id: str) -> UncertaintyCalibrationProfile | None:
        with self._lock:
            return self._profiles.get(profile_id)

    def compare_and_set(
        self, profile_id: str, expected_version: int, replacement: UncertaintyCalibrationProfile
    ) -> bool:
        with self._lock:
            current = self._profiles.get(profile_id)
            if current is None:
                raise KeyError(f"unknown calibration profile: {profile_id}")
            if current.version != expected_version:
                return False
            if replacement.id != profile_id or replacement.version != expected_version + 1:
                raise ValueError("invalid calibration profile replacement")
            self._profiles[profile_id] = replacement
            return True

    def activate_replacing_active(
        self, profile_id: str, expected_version: int, replacement: UncertaintyCalibrationProfile
    ) -> bool:
        with self._lock:
            current = self._profiles.get(profile_id)
            if current is None or current.version != expected_version:
                return False
            for other_id, existing in tuple(self._profiles.items()):
                if (
                    other_id != profile_id
                    and existing.scope_id == replacement.scope_id
                    and existing.target_id == replacement.target_id
                    and existing.status == CalibrationProfileStatus.ACTIVE
                ):
                    self._profiles[other_id] = existing.retire(
                        replacement.activated_at  # type: ignore[arg-type]
                    )
            if (
                replacement.version != expected_version + 1
                or replacement.status != CalibrationProfileStatus.ACTIVE
            ):
                raise ValueError("activation replacement is not a valid ACTIVE next version")
            self._profiles[profile_id] = replacement
            return True

    def find_active(
        self, scope_id: MemoryScopeId, target_id: str
    ) -> UncertaintyCalibrationProfile | None:
        with self._lock:
            matches = [
                profile
                for profile in self._profiles.values()
                if profile.scope_id == scope_id
                and profile.target_id == target_id
                and profile.status == CalibrationProfileStatus.ACTIVE
            ]
            if len(matches) > 1:
                raise RuntimeError("multiple active calibration profiles for one scope/target")
            return matches[0] if matches else None


class UncertaintyCalibrationService:
    def __init__(
        self,
        repository: InMemoryUncertaintyCalibrationRepository,
        trainer: UncertaintyCalibrationTrainer | None = None,
        shadow_profile: UncertaintyCalibrationProfile | None = None,
    ) -> None:
        self._repository = repository
        self._trainer = trainer or UncertaintyCalibrationTrainer()
        self._shadow_profile = shadow_profile
        self._shadow_traces: dict[
            UncertaintyReference, tuple[UncertaintyAssessment, UncertaintyAssessment]
        ] = {}
        if shadow_profile is not None and shadow_profile.status != CalibrationProfileStatus.TRAINED:
            raise PermissionError(
                "shadow profile must remain TRAINED and cannot be operationally activated"
            )

    def train(
        self,
        scope_id: MemoryScopeId,
        target_id: str,
        observations: tuple[UncertaintyCalibrationObservation, ...],
        trainer_id: str,
        at: datetime,
    ) -> UncertaintyCalibrationProfile:
        profile = self._trainer.train(scope_id, target_id, observations, trainer_id, at)
        self._repository.save_new(profile)
        return profile

    def validate(
        self,
        profile_id: str,
        expected_version: int,
        holdout: tuple[UncertaintyCalibrationObservation, ...],
        reviewer_id: str,
    ) -> UncertaintyCalibrationProfile:
        current = self._get(profile_id, expected_version)
        validated, _ = self._trainer.validate(current, holdout, reviewer_id)
        if not self._repository.compare_and_set(profile_id, expected_version, validated):
            raise RuntimeError("calibration profile changed concurrently")
        return validated

    def activate(
        self, profile_id: str, expected_version: int, approver_id: str, at: datetime
    ) -> UncertaintyCalibrationProfile:
        current = self._get(profile_id, expected_version)
        active = current.activate(approver_id, at)
        if not self._repository.activate_replacing_active(profile_id, expected_version, active):
            raise RuntimeError("calibration profile or active target changed concurrently")
        return active

    def active(
        self, scope_id: MemoryScopeId, target_id: str
    ) -> UncertaintyCalibrationProfile | None:
        return self._repository.find_active(scope_id, require_text(target_id, "target_id"))

    def is_active_version(
        self, profile_id: str, version: int, scope_id: MemoryScopeId, target_id: str
    ) -> bool:
        profile = self._repository.find_by_id(require_text(profile_id, "profile_id"))
        return (
            profile is not None
            and profile.version == version
            and profile.status == CalibrationProfileStatus.ACTIVE
            and profile.scope_id == scope_id
            and profile.target_id == require_text(target_id, "target_id")
        )

    def calibrate(self, raw: UncertaintyAssessment, target_id: str) -> UncertaintyAssessment:
        scope = MemoryScopeId(raw.reference.memory_scope_id)
        profile = self._repository.find_active(scope, require_text(target_id, "target_id"))
        if profile is not None:
            return raw.calibrated_by(profile)
        if (
            self._shadow_profile is not None
            and self._shadow_profile.scope_id == scope
            and self._shadow_profile.target_id == target_id
        ):
            transformed = raw.shadow_calibrated_by(self._shadow_profile)
            self._shadow_traces[raw.reference] = (raw, transformed)
            return transformed
        return raw

    def shadow_trace(
        self, reference: UncertaintyReference
    ) -> tuple[UncertaintyAssessment, UncertaintyAssessment] | None:
        return self._shadow_traces.get(reference)

    def _get(self, profile_id: str, expected_version: int) -> UncertaintyCalibrationProfile:
        value = self._repository.find_by_id(profile_id)
        if value is None:
            raise KeyError(f"unknown calibration profile: {profile_id}")
        if value.version != expected_version:
            raise RuntimeError("calibration profile version conflict")
        return value


__all__ = [
    "B6_TRACE",
    "BudgetReservation",
    "CalibrationMetadata",
    "CalibrationProfileStatus",
    "CalibrationStatus",
    "InMemoryResourceBudgetLedger",
    "InMemoryUncertaintyCalibrationRepository",
    "MetaControlAction",
    "MetaControlDecision",
    "MetaControlGovernor",
    "MetaControlPolicy",
    "MetaControlReason",
    "PlannerBudgetDownshift",
    "ReservationStatus",
    "ResourceBudget",
    "ResourceBudgetError",
    "ResourceBudgetSnapshot",
    "ResourceUsage",
    "ResourceUnit",
    "ResumeCondition",
    "UncertaintyAssessment",
    "UncertaintyCalibrationBin",
    "UncertaintyCalibrationObservation",
    "UncertaintyCalibrationProfile",
    "UncertaintyCalibrationService",
    "UncertaintyCalibrationTrainer",
    "UncertaintyDimension",
    "UncertaintyGovernanceDirective",
    "UncertaintyReference",
    "UncertaintySignal",
]
