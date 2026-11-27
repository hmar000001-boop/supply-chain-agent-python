"""Shared, framework-neutral contracts for the four CoALA memory stores."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class ProvenanceSource(StrEnum):
    AUTHORITATIVE_SYSTEM = "AUTHORITATIVE_SYSTEM"
    HUMAN_VERIFIED = "HUMAN_VERIFIED"
    VERIFIED_DOCUMENT = "VERIFIED_DOCUMENT"
    VERIFIED_EPISODE = "VERIFIED_EPISODE"
    SIMULATOR = "SIMULATOR"
    UNVERIFIED_DOCUMENT = "UNVERIFIED_DOCUMENT"
    MODEL_DERIVED = "MODEL_DERIVED"


class MemoryErrorBase(Exception):
    """Base class for memory lifecycle and repository failures."""


class MemoryNotFoundError(MemoryErrorBase):
    pass


class MemoryConflictError(MemoryErrorBase):
    pass


class MemoryVersionConflictError(MemoryConflictError):
    pass


def require_text(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} cannot be blank")
    return value.strip()


def require_aware(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value


def require_interval(start: datetime, end: datetime | None, field: str = "interval") -> None:
    require_aware(start, f"{field}.start")
    if end is not None:
        require_aware(end, f"{field}.end")
        if end <= start:
            raise ValueError(f"{field}.end must be later than {field}.start")


@dataclass(frozen=True, slots=True)
class MemoryScopeId:
    value: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "value", require_text(self.value, "scope value"))


@dataclass(frozen=True, slots=True)
class EntityReference:
    entity_type: str
    entity_id: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "entity_type", require_text(self.entity_type, "entity_type"))
        object.__setattr__(self, "entity_id", require_text(self.entity_id, "entity_id"))


@dataclass(frozen=True, slots=True)
class EvidenceReference:
    evidence_type: str
    evidence_id: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "evidence_type", require_text(self.evidence_type, "evidence_type"))
        object.__setattr__(self, "evidence_id", require_text(self.evidence_id, "evidence_id"))


@dataclass(frozen=True, slots=True)
class Provenance:
    source: ProvenanceSource
    source_id: str
    observed_at: datetime
    recorded_at: datetime
    source_version: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "source_id", require_text(self.source_id, "source_id"))
        require_aware(self.observed_at, "observed_at")
        require_aware(self.recorded_at, "recorded_at")
        if self.recorded_at < self.observed_at:
            raise ValueError("recorded_at cannot precede observed_at")
        if self.source_version is not None:
            normalized = self.source_version.strip()
            object.__setattr__(self, "source_version", normalized or None)

    @property
    def is_model_derived(self) -> bool:
        return self.source == ProvenanceSource.MODEL_DERIVED


def unique_preserving_order[T](values: tuple[T, ...] | list[T]) -> tuple[T, ...]:
    return tuple(dict.fromkeys(values))
