"""Versioned, expiring working memory with typed values and provisional hypotheses."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from threading import RLock
from types import MappingProxyType
from typing import Protocol
from uuid import uuid4

from .common import (
    EntityReference,
    EvidenceReference,
    MemoryNotFoundError,
    MemoryScopeId,
    MemoryVersionConflictError,
    require_aware,
    require_text,
    unique_preserving_order,
)


@dataclass(frozen=True, slots=True)
class MemoryText:
    value: str

    def __post_init__(self) -> None:
        if not isinstance(self.value, str):
            raise TypeError("working-memory text value must be a string")


@dataclass(frozen=True, slots=True)
class MemoryDecimal:
    value: Decimal

    def __post_init__(self) -> None:
        if not isinstance(self.value, Decimal):
            raise TypeError("working-memory decimal value must be Decimal")
        if not self.value.is_finite():
            raise ValueError("working-memory decimal must be finite")


@dataclass(frozen=True, slots=True)
class MemoryFlag:
    value: bool

    def __post_init__(self) -> None:
        if type(self.value) is not bool:
            raise TypeError("working-memory flag value must be boolean")


@dataclass(frozen=True, slots=True)
class MemoryTimestamp:
    value: datetime

    def __post_init__(self) -> None:
        require_aware(self.value, "memory timestamp")


@dataclass(frozen=True, slots=True)
class MemoryEntityLink:
    value: EntityReference

    def __post_init__(self) -> None:
        if not isinstance(self.value, EntityReference):
            raise TypeError("working-memory entity link must contain an EntityReference")


@dataclass(frozen=True, slots=True)
class MemoryTextList:
    values: tuple[str, ...]

    def __post_init__(self) -> None:
        if not all(isinstance(item, str) for item in self.values):
            raise TypeError("memory text-list values must be strings")
        object.__setattr__(self, "values", tuple(self.values))


MemoryValue = (
    MemoryText | MemoryDecimal | MemoryFlag | MemoryTimestamp | MemoryEntityLink | MemoryTextList
)


@dataclass(frozen=True, slots=True)
class WorkingMemoryEntry:
    value: MemoryValue
    evidence: tuple[EvidenceReference, ...]
    updated_at: datetime

    def __post_init__(self) -> None:
        if not isinstance(
            self.value,
            (
                MemoryText,
                MemoryDecimal,
                MemoryFlag,
                MemoryTimestamp,
                MemoryEntityLink,
                MemoryTextList,
            ),
        ):
            raise TypeError("working-memory entries require a supported typed MemoryValue")
        require_aware(self.updated_at, "updated_at")
        if any(not isinstance(item, EvidenceReference) for item in self.evidence):
            raise TypeError("working-memory evidence must contain EvidenceReference values")
        object.__setattr__(self, "evidence", unique_preserving_order(self.evidence))


class HypothesisStatus(StrEnum):
    PROPOSED = "PROPOSED"
    SUPPORTED = "SUPPORTED"
    REFUTED = "REFUTED"
    WITHDRAWN = "WITHDRAWN"


@dataclass(frozen=True, slots=True)
class Hypothesis:
    id: str
    statement: str
    status: HypothesisStatus
    confidence: float
    supporting_evidence: tuple[EvidenceReference, ...]
    contradicting_evidence: tuple[EvidenceReference, ...]
    created_at: datetime
    updated_at: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "id", require_text(self.id, "hypothesis id"))
        object.__setattr__(self, "statement", require_text(self.statement, "statement"))
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("hypothesis confidence must be in [0,1]")
        require_aware(self.created_at, "created_at")
        require_aware(self.updated_at, "updated_at")
        if self.updated_at < self.created_at:
            raise ValueError("updated_at precedes created_at")
        object.__setattr__(
            self, "supporting_evidence", unique_preserving_order(self.supporting_evidence)
        )
        object.__setattr__(
            self, "contradicting_evidence", unique_preserving_order(self.contradicting_evidence)
        )
        if self.status == HypothesisStatus.SUPPORTED and not self.supporting_evidence:
            raise ValueError("a supported hypothesis requires supporting evidence")
        if self.status == HypothesisStatus.REFUTED and not self.contradicting_evidence:
            raise ValueError("a refuted hypothesis requires contradicting evidence")

    @classmethod
    def proposed(cls, statement: str, confidence: float, at: datetime) -> Hypothesis:
        return cls(str(uuid4()), statement, HypothesisStatus.PROPOSED, confidence, (), (), at, at)

    def support(self, evidence: Sequence[EvidenceReference], at: datetime) -> Hypothesis:
        require_aware(at, "at")
        if at < self.updated_at:
            raise ValueError("hypothesis updates cannot move backwards in time")
        return Hypothesis(
            self.id,
            self.statement,
            HypothesisStatus.SUPPORTED,
            self.confidence,
            tuple(evidence),
            self.contradicting_evidence,
            self.created_at,
            at,
        )

    def refute(self, evidence: Sequence[EvidenceReference], at: datetime) -> Hypothesis:
        require_aware(at, "at")
        if at < self.updated_at:
            raise ValueError("hypothesis updates cannot move backwards in time")
        return Hypothesis(
            self.id,
            self.statement,
            HypothesisStatus.REFUTED,
            self.confidence,
            self.supporting_evidence,
            tuple(evidence),
            self.created_at,
            at,
        )

    def withdraw(self, at: datetime) -> Hypothesis:
        require_aware(at, "at")
        if at < self.updated_at:
            raise ValueError("hypothesis updates cannot move backwards in time")
        return Hypothesis(
            self.id,
            self.statement,
            HypothesisStatus.WITHDRAWN,
            self.confidence,
            self.supporting_evidence,
            self.contradicting_evidence,
            self.created_at,
            at,
        )


@dataclass(frozen=True, slots=True)
class WorkingMemorySnapshot:
    id: str
    scope_id: MemoryScopeId
    version: int
    created_at: datetime
    updated_at: datetime
    expires_at: datetime
    values: Mapping[str, WorkingMemoryEntry] = field(default_factory=dict)
    hypotheses: Mapping[str, Hypothesis] = field(default_factory=dict)
    source_evidence: tuple[EvidenceReference, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "id", require_text(self.id, "working memory id"))
        if self.version < 0:
            raise ValueError("working-memory version cannot be negative")
        for name in ("created_at", "updated_at", "expires_at"):
            require_aware(getattr(self, name), name)
        if self.updated_at < self.created_at or self.expires_at < self.updated_at:
            raise ValueError("working-memory timestamps are inconsistent")
        values = dict(self.values)
        hypotheses = dict(self.hypotheses)
        if any(not isinstance(key, str) or not key.strip() for key in values):
            raise ValueError("working-memory slot names must be non-empty strings")
        if any(not isinstance(value, WorkingMemoryEntry) for value in values.values()):
            raise TypeError("working-memory slots must contain WorkingMemoryEntry values")
        if any(not isinstance(value, Hypothesis) for value in hypotheses.values()):
            raise TypeError("working-memory hypotheses must contain Hypothesis values")
        if any(key != value.id for key, value in hypotheses.items()):
            raise ValueError("hypothesis map keys must match hypothesis identifiers")
        object.__setattr__(self, "values", MappingProxyType(values))
        object.__setattr__(self, "hypotheses", MappingProxyType(hypotheses))
        object.__setattr__(self, "source_evidence", unique_preserving_order(self.source_evidence))


class WorkingMemoryRepository(Protocol):
    def find_by_id(self, memory_id: str) -> WorkingMemorySnapshot | None: ...
    def insert(self, snapshot: WorkingMemorySnapshot) -> None: ...
    def compare_and_set(self, snapshot: WorkingMemorySnapshot, expected_version: int) -> None: ...
    def delete_expired(self, at: datetime) -> int: ...


class InMemoryWorkingMemoryRepository:
    def __init__(self) -> None:
        self._items: dict[str, WorkingMemorySnapshot] = {}
        self._lock = RLock()

    def find_by_id(self, memory_id: str) -> WorkingMemorySnapshot | None:
        with self._lock:
            return self._items.get(memory_id)

    def insert(self, snapshot: WorkingMemorySnapshot) -> None:
        with self._lock:
            if snapshot.id in self._items:
                raise MemoryVersionConflictError("working-memory identifier already exists")
            if snapshot.version != 0:
                raise ValueError("new working memory must start at version zero")
            self._items[snapshot.id] = snapshot

    def compare_and_set(self, snapshot: WorkingMemorySnapshot, expected_version: int) -> None:
        with self._lock:
            current = self._items.get(snapshot.id)
            if current is None:
                raise MemoryNotFoundError(f"working memory not found: {snapshot.id}")
            if current.version != expected_version:
                raise MemoryVersionConflictError(
                    f"working-memory version is {current.version}, expected {expected_version}"
                )
            if snapshot.version != expected_version + 1:
                raise ValueError("working-memory update must advance exactly one version")
            self._items[snapshot.id] = snapshot

    def delete_expired(self, at: datetime) -> int:
        require_aware(at, "at")
        with self._lock:
            expired = [key for key, item in self._items.items() if item.expires_at <= at]
            for key in expired:
                del self._items[key]
            return len(expired)


class WorkingMemoryService:
    def __init__(self, repository: WorkingMemoryRepository, retention: timedelta) -> None:
        if retention <= timedelta(0):
            raise ValueError("working-memory retention must be positive")
        self._repository = repository
        self._retention = retention

    def open(self, scope_id: MemoryScopeId, at: datetime) -> WorkingMemorySnapshot:
        require_aware(at, "at")
        snapshot = WorkingMemorySnapshot(str(uuid4()), scope_id, 0, at, at, at + self._retention)
        self._repository.insert(snapshot)
        return snapshot

    def load(self, memory_id: str) -> WorkingMemorySnapshot:
        snapshot = self._repository.find_by_id(memory_id)
        if snapshot is None:
            raise MemoryNotFoundError(f"working memory not found: {memory_id}")
        return snapshot

    def put(
        self,
        memory_id: str,
        expected_version: int,
        key: str,
        value: MemoryValue,
        evidence: Sequence[EvidenceReference],
        at: datetime,
    ) -> WorkingMemorySnapshot:
        key = require_text(key, "working-memory key")
        return self._update(
            memory_id,
            expected_version,
            at,
            lambda current: {
                **current.values,
                key: WorkingMemoryEntry(value, tuple(evidence), at),
            },
            lambda current: current.hypotheses,
        )

    def remove(
        self, memory_id: str, expected_version: int, key: str, at: datetime
    ) -> WorkingMemorySnapshot:
        key = require_text(key, "working-memory key")

        def values(current: WorkingMemorySnapshot) -> dict[str, WorkingMemoryEntry]:
            result = dict(current.values)
            result.pop(key, None)
            return result

        return self._update(
            memory_id, expected_version, at, values, lambda current: current.hypotheses
        )

    def put_hypothesis(
        self, memory_id: str, expected_version: int, hypothesis: Hypothesis, at: datetime
    ) -> WorkingMemorySnapshot:
        if hypothesis.updated_at != at:
            raise ValueError("hypothesis update timestamp must equal the memory write timestamp")

        def hypotheses(current: WorkingMemorySnapshot) -> dict[str, Hypothesis]:
            result = dict(current.hypotheses)
            result[hypothesis.id] = hypothesis
            return result

        return self._update(
            memory_id, expected_version, at, lambda current: current.values, hypotheses
        )

    def _update(self, memory_id, expected_version, at, values_fn, hypotheses_fn):
        require_aware(at, "at")
        current = self.load(memory_id)
        if current.version != expected_version:
            raise MemoryVersionConflictError(
                f"working-memory version is {current.version}, expected {expected_version}"
            )
        if current.expires_at <= at:
            raise RuntimeError("expired working memory cannot be revived")
        if at < current.updated_at:
            raise ValueError("working-memory updates cannot move backwards in time")
        values = values_fn(current)
        hypotheses = hypotheses_fn(current)
        evidence: list[EvidenceReference] = []
        for entry in values.values():
            evidence.extend(entry.evidence)
        for hypothesis in hypotheses.values():
            evidence.extend(hypothesis.supporting_evidence)
            evidence.extend(hypothesis.contradicting_evidence)
        updated = WorkingMemorySnapshot(
            current.id,
            current.scope_id,
            current.version + 1,
            current.created_at,
            at,
            current.expires_at,
            values,
            hypotheses,
            unique_preserving_order(evidence),
        )
        self._repository.compare_and_set(updated, expected_version)
        return updated
