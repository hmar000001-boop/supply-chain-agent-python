"""Typed records for planner recovery and durable host-owned runtime state."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from ..memory.common import MemoryScopeId, require_aware, require_text

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _fingerprint(value: str, name: str) -> str:
    normalized = value.lower().strip() if isinstance(value, str) else ""
    if not _SHA256.fullmatch(normalized):
        raise ValueError(f"{name} must be a lowercase SHA-256 fingerprint")
    return normalized


class PlannerSessionStatus(StrEnum):
    ACTIVE = "ACTIVE"
    PAUSED = "PAUSED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


@dataclass(frozen=True, slots=True)
class PlannerSessionCheckpoint:
    scope_id: MemoryScopeId
    session_id: str
    planner_id: str
    request_fingerprint: str
    algorithm_fingerprint: str
    revision: int
    status: PlannerSessionStatus
    counters: Mapping[str, int]
    state: Mapping[str, Any]
    created_at: datetime
    updated_at: datetime

    def __post_init__(self) -> None:
        for name in ("session_id", "planner_id"):
            object.__setattr__(self, name, require_text(getattr(self, name), name))
        object.__setattr__(
            self,
            "request_fingerprint",
            _fingerprint(self.request_fingerprint, "request_fingerprint"),
        )
        object.__setattr__(
            self,
            "algorithm_fingerprint",
            _fingerprint(self.algorithm_fingerprint, "algorithm_fingerprint"),
        )
        if (
            not isinstance(self.revision, int)
            or isinstance(self.revision, bool)
            or self.revision < 0
        ):
            raise ValueError("planner checkpoint revision cannot be negative")
        if not isinstance(self.status, PlannerSessionStatus):
            raise TypeError("status must be a PlannerSessionStatus")
        counters: dict[str, int] = {}
        for key, count in self.counters.items():
            normalized = require_text(key, "counter name")
            if not isinstance(count, int) or isinstance(count, bool) or count < 0:
                raise ValueError("planner counters must be non-negative integers")
            counters[normalized] = count
        object.__setattr__(self, "counters", MappingProxyType(counters))
        if not isinstance(self.state, Mapping):
            raise TypeError("planner checkpoint state must be a mapping")
        object.__setattr__(self, "state", MappingProxyType(dict(self.state)))
        require_aware(self.created_at, "created_at")
        require_aware(self.updated_at, "updated_at")
        if self.updated_at < self.created_at:
            raise ValueError("planner checkpoint updated_at precedes created_at")


class ApprovalStatus(StrEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    DENIED = "DENIED"
    EXPIRED = "EXPIRED"
    REVOKED = "REVOKED"


@dataclass(frozen=True, slots=True)
class PersistedApproval:
    scope_id: MemoryScopeId
    approval_id: str
    execution_id: str
    candidate_set_id: str
    candidate_id: str
    intention_id: str
    intention_version: int
    status: ApprovalStatus
    revision: int
    expires_at: datetime
    created_at: datetime
    decided_at: datetime | None = None
    decided_by: str = ""
    evidence_reference: str = ""
    reason: str = ""

    def __post_init__(self) -> None:
        for name in (
            "approval_id",
            "execution_id",
            "candidate_set_id",
            "candidate_id",
            "intention_id",
        ):
            object.__setattr__(self, name, require_text(getattr(self, name), name))
        if min(self.intention_version, self.revision) < 0:
            raise ValueError("approval versions cannot be negative")
        if not isinstance(self.status, ApprovalStatus):
            raise TypeError("status must be an ApprovalStatus")
        require_aware(self.expires_at, "expires_at")
        require_aware(self.created_at, "created_at")
        if self.expires_at <= self.created_at:
            raise ValueError("approval expiry must follow creation")
        if self.status == ApprovalStatus.PENDING:
            if self.decided_at is not None or self.decided_by or self.evidence_reference:
                raise ValueError("pending approval cannot contain decision metadata")
        else:
            require_aware(self.decided_at, "decided_at")
            object.__setattr__(self, "decided_by", require_text(self.decided_by, "decided_by"))
            object.__setattr__(self, "reason", require_text(self.reason, "reason"))
            if self.status == ApprovalStatus.APPROVED:
                object.__setattr__(
                    self,
                    "evidence_reference",
                    require_text(self.evidence_reference, "evidence_reference"),
                )
            if self.decided_at < self.created_at:
                raise ValueError("approval decision precedes creation")


@dataclass(frozen=True, slots=True)
class ObservationRecord:
    scope_id: MemoryScopeId
    execution_id: str
    observation_id: str
    fingerprint: str
    observed_at: datetime
    observation: Any

    def __post_init__(self) -> None:
        for name in ("execution_id", "observation_id"):
            object.__setattr__(self, name, require_text(getattr(self, name), name))
        object.__setattr__(self, "fingerprint", _fingerprint(self.fingerprint, "fingerprint"))
        require_aware(self.observed_at, "observed_at")


@dataclass(frozen=True, slots=True)
class ExecutionArtifactRecord:
    scope_id: MemoryScopeId
    artifact_id: str
    execution_id: str
    kind: str
    fingerprint: str
    created_at: datetime
    payload: Any

    def __post_init__(self) -> None:
        for name in ("artifact_id", "execution_id", "kind"):
            object.__setattr__(self, name, require_text(getattr(self, name), name))
        object.__setattr__(self, "fingerprint", _fingerprint(self.fingerprint, "fingerprint"))
        require_aware(self.created_at, "created_at")
