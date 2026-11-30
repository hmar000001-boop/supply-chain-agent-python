"""B2 typed impasse detection and parent-protected, bounded child resolution."""

from __future__ import annotations

import threading
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from ...memory.common import EvidenceReference, MemoryScopeId, require_aware, require_text
from ..common import MechanismTraceability, MechanismVersionConflict

B2_TRACE = MechanismTraceability(
    state=(
        "Typed impasse signals and versioned child cases bound to parent "
        "request, scope, working-memory version and objective fingerprint."
    ),
    control=(
        "The parent lifecycle and ImpasseResolutionService own case "
        "transitions; the child can return findings only."
    ),
    trigger=(
        "Typed validator signals open a bounded investigation with a "
        "deadline and child-action budget."
    ),
    persistence=(
        "Scope-bound compare-and-set case/draft repositories, durable "
        "PostgreSQL case/draft adapters and immutable content-addressed "
        "recovery artifacts; graph checkpoints remain separate."
    ),
    failure=(
        "Reject child write capabilities, scope or parent mismatch, stale "
        "parent version, expired cases and action-budget overruns; "
        "unresolved work escalates."
    ),
    learning=(
        "Verified child findings may produce typed recovery drafts that "
        "require independent approval, evidence/descriptor revalidation, "
        "separate procedural validation and third-party activation; drafts "
        "are staged as inactive procedural memory."
    ),
    resources=(
        "Child capabilities, maximum action count and investigation "
        "deadline; B6 can govern compute separately."
    ),
)


class ImpasseType(StrEnum):
    CONFLICTING_EVIDENCE = "CONFLICTING_EVIDENCE"
    MISSING_CONFIRMATION = "MISSING_CONFIRMATION"
    NO_FEASIBLE_CANDIDATE = "NO_FEASIBLE_CANDIDATE"
    MISSING_DEPENDENCY = "MISSING_DEPENDENCY"
    QUALIFICATION_MISMATCH = "QUALIFICATION_MISMATCH"
    STALE_ASSUMPTION = "STALE_ASSUMPTION"
    UNRESOLVED_PRECONDITION = "UNRESOLVED_PRECONDITION"


class ImpasseSeverity(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"

    @property
    def rank(self) -> int:
        return ("LOW", "MEDIUM", "HIGH", "CRITICAL").index(self.value)


class ImpasseCaseStatus(StrEnum):
    OPEN = "OPEN"
    INVESTIGATING = "INVESTIGATING"
    RESOLVED = "RESOLVED"
    REJECTED = "REJECTED"
    ESCALATED = "ESCALATED"
    EXPIRED = "EXPIRED"

    @property
    def terminal(self) -> bool:
        return self in {self.RESOLVED, self.REJECTED, self.ESCALATED, self.EXPIRED}


class ChildCapability(StrEnum):
    MEMORY_RETRIEVE = "MEMORY_RETRIEVE"
    REASONING_INVOKE = "REASONING_INVOKE"
    SUPPLIER_READ = "SUPPLIER_READ"
    INVENTORY_READ = "INVENTORY_READ"
    ORDER_READ = "ORDER_READ"
    SHIPMENT_READ = "SHIPMENT_READ"
    QUALITY_READ = "QUALITY_READ"


class ResolutionDisposition(StrEnum):
    EVIDENCE_CONFIRMED = "EVIDENCE_CONFIRMED"
    HYPOTHESIS_PROPOSED = "HYPOTHESIS_PROPOSED"
    UNRESOLVED = "UNRESOLVED"


@dataclass(frozen=True, slots=True)
class ImpasseSignal:
    type: ImpasseType
    severity: ImpasseSeverity
    subject_reference: str
    summary: str
    evidence: tuple[EvidenceReference, ...]
    detected_at: datetime

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "subject_reference", require_text(self.subject_reference, "subject_reference")
        )
        object.__setattr__(self, "summary", require_text(self.summary, "summary"))
        object.__setattr__(self, "evidence", tuple(dict.fromkeys(self.evidence)))
        require_aware(self.detected_at, "detected_at")

    @property
    def stable_key(self) -> str:
        return f"{self.type.value}:{self.subject_reference}"


class DeterministicImpasseDetector:
    """Consolidate typed validator output; never infer authoritative facts from free text."""

    def consolidate(self, signals: Iterable[ImpasseSignal]) -> tuple[ImpasseSignal, ...]:
        grouped: dict[str, ImpasseSignal] = {}
        for signal in signals:
            previous = grouped.get(signal.stable_key)
            if previous is None:
                grouped[signal.stable_key] = signal
                continue
            chosen = signal if signal.severity.rank > previous.severity.rank else previous
            evidence = tuple(dict.fromkeys((*previous.evidence, *signal.evidence)))
            grouped[signal.stable_key] = ImpasseSignal(
                chosen.type,
                chosen.severity,
                chosen.subject_reference,
                chosen.summary,
                evidence,
                max(previous.detected_at, signal.detected_at),
            )
        return tuple(
            sorted(
                grouped.values(),
                key=lambda item: (-item.severity.rank, item.type.value, item.subject_reference),
            )
        )


@dataclass(frozen=True, slots=True)
class ParentContextSnapshot:
    scope_id: MemoryScopeId
    request_id: str
    working_memory_version: int
    objective_fingerprint: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "request_id", require_text(self.request_id, "request_id"))
        object.__setattr__(
            self,
            "objective_fingerprint",
            require_text(self.objective_fingerprint, "objective_fingerprint"),
        )
        if self.working_memory_version < 0:
            raise ValueError("working_memory_version cannot be negative")


@dataclass(frozen=True, slots=True)
class ResolutionFinding:
    statement: str
    evidence: tuple[EvidenceReference, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "statement", require_text(self.statement, "statement"))
        object.__setattr__(self, "evidence", tuple(dict.fromkeys(self.evidence)))
        if not self.evidence:
            raise ValueError("a resolution finding requires evidence")


@dataclass(frozen=True, slots=True)
class ChildResolutionResult:
    case_id: str
    parent_request_id: str
    parent_working_memory_version: int
    objective_fingerprint: str
    disposition: ResolutionDisposition
    findings: tuple[ResolutionFinding, ...]
    assumptions: tuple[str, ...]
    produced_at: datetime

    def __post_init__(self) -> None:
        for name in ("case_id", "parent_request_id", "objective_fingerprint"):
            object.__setattr__(self, name, require_text(getattr(self, name), name))
        if self.parent_working_memory_version < 0:
            raise ValueError("parent_working_memory_version cannot be negative")
        object.__setattr__(self, "findings", tuple(self.findings))
        object.__setattr__(
            self,
            "assumptions",
            tuple(require_text(item, "assumption") for item in self.assumptions),
        )
        require_aware(self.produced_at, "produced_at")
        if self.disposition == ResolutionDisposition.UNRESOLVED and self.findings:
            raise ValueError("unresolved child result cannot claim findings")
        if self.disposition != ResolutionDisposition.UNRESOLVED and not self.findings:
            raise ValueError("resolved child result requires evidence-backed findings")


@dataclass(frozen=True, slots=True)
class ImpasseResolutionCase:
    id: str
    scope_id: MemoryScopeId
    execution_id: str
    parent_request_id: str
    parent_working_memory_version: int
    objective_fingerprint: str
    impasse: ImpasseSignal
    child_capabilities: frozenset[ChildCapability]
    opened_at: datetime
    deadline: datetime
    maximum_child_actions: int
    child_actions_used: int = 0
    status: ImpasseCaseStatus = ImpasseCaseStatus.OPEN
    version: int = 0
    result: ChildResolutionResult | None = None
    terminal_reason: str | None = None

    def __post_init__(self) -> None:
        for name in ("id", "execution_id", "parent_request_id", "objective_fingerprint"):
            object.__setattr__(self, name, require_text(getattr(self, name), name))
        if (
            self.parent_working_memory_version < 0
            or self.version < 0
            or self.child_actions_used < 0
        ):
            raise ValueError("B2 versions and action count cannot be negative")
        allowed = frozenset(ChildCapability)
        if not self.child_capabilities or not self.child_capabilities.issubset(allowed):
            raise PermissionError(
                "B2 child capability set is empty or contains a write/unknown capability"
            )
        require_aware(self.opened_at, "opened_at")
        require_aware(self.deadline, "deadline")
        if self.deadline <= self.opened_at:
            raise ValueError("B2 deadline must follow opened_at")
        if self.maximum_child_actions < 1 or self.child_actions_used > self.maximum_child_actions:
            raise ValueError("invalid B2 child action budget")
        if self.status == ImpasseCaseStatus.RESOLVED and (
            self.result is None or self.result.disposition == ResolutionDisposition.UNRESOLVED
        ):
            raise ValueError("resolved B2 case requires a positive child result")
        if self.result is not None and self.status not in {
            ImpasseCaseStatus.RESOLVED,
            ImpasseCaseStatus.ESCALATED,
        }:
            raise ValueError("only resolved/escalated cases may retain a child result")
        if (
            self.status.terminal
            and self.status != ImpasseCaseStatus.RESOLVED
            and not self.terminal_reason
        ):
            raise ValueError("terminal B2 case requires a reason")

    @classmethod
    def open(
        cls,
        case_id: str,
        scope_id: MemoryScopeId,
        execution_id: str,
        parent: ParentContextSnapshot,
        signal: ImpasseSignal,
        parent_capabilities: Iterable[ChildCapability],
        child_capabilities: Iterable[ChildCapability],
        now: datetime,
        deadline: datetime,
        maximum_child_actions: int,
    ) -> ImpasseResolutionCase:
        parent_grants = frozenset(parent_capabilities)
        child_grants = frozenset(child_capabilities)
        if scope_id != parent.scope_id:
            raise PermissionError("B2 child scope must match parent scope")
        if not child_grants.issubset(parent_grants):
            raise PermissionError("B2 child capabilities exceed the parent grant")
        return cls(
            case_id,
            scope_id,
            execution_id,
            parent.request_id,
            parent.working_memory_version,
            parent.objective_fingerprint,
            signal,
            child_grants,
            now,
            deadline,
            maximum_child_actions,
        )

    def _require_live(self, now: datetime) -> None:
        require_aware(now, "now")
        if now < self.opened_at:
            raise ValueError("B2 transition cannot predate case opening")
        if now >= self.deadline:
            raise MechanismVersionConflict("B2 resolution deadline exceeded")
        if self.status.terminal:
            raise MechanismVersionConflict("terminal B2 case cannot be reopened")

    def start(self, now: datetime) -> ImpasseResolutionCase:
        self._require_live(now)
        if self.status != ImpasseCaseStatus.OPEN:
            raise MechanismVersionConflict("only an OPEN B2 case can start")
        return replace(self, status=ImpasseCaseStatus.INVESTIGATING, version=self.version + 1)

    def record_child_action(
        self, capability: ChildCapability, now: datetime
    ) -> ImpasseResolutionCase:
        self._require_live(now)
        if self.status != ImpasseCaseStatus.INVESTIGATING:
            raise MechanismVersionConflict("B2 case is not investigating")
        if capability not in self.child_capabilities:
            raise PermissionError("B2 child action exceeds delegated capabilities")
        if self.child_actions_used >= self.maximum_child_actions:
            raise MechanismVersionConflict("B2 child action budget exhausted")
        return replace(
            self, child_actions_used=self.child_actions_used + 1, version=self.version + 1
        )

    def resolve(
        self,
        child_result: ChildResolutionResult,
        current_parent: ParentContextSnapshot,
        now: datetime,
    ) -> ImpasseResolutionCase:
        self._require_live(now)
        if self.status != ImpasseCaseStatus.INVESTIGATING:
            raise MechanismVersionConflict("B2 case is not investigating")
        parent_matches = (
            self.scope_id == current_parent.scope_id
            and self.parent_request_id == current_parent.request_id
            and self.parent_working_memory_version == current_parent.working_memory_version
            and self.objective_fingerprint == current_parent.objective_fingerprint
        )
        if not parent_matches:
            raise MechanismVersionConflict(
                "parent changed while B2 child was running; result must not be applied"
            )
        result_matches = (
            child_result.case_id == self.id
            and child_result.parent_request_id == self.parent_request_id
            and child_result.parent_working_memory_version == self.parent_working_memory_version
            and child_result.objective_fingerprint == self.objective_fingerprint
        )
        if not result_matches:
            raise PermissionError("B2 child result does not match protected parent snapshot")
        if child_result.produced_at < self.opened_at or child_result.produced_at > now:
            raise ValueError("B2 child result timestamp is outside the case interval")
        next_status = (
            ImpasseCaseStatus.ESCALATED
            if child_result.disposition == ResolutionDisposition.UNRESOLVED
            else ImpasseCaseStatus.RESOLVED
        )
        reason = (
            "child could not resolve impasse"
            if next_status == ImpasseCaseStatus.ESCALATED
            else None
        )
        return replace(
            self,
            status=next_status,
            result=child_result,
            terminal_reason=reason,
            version=self.version + 1,
        )

    def reject(self, reason: str, now: datetime) -> ImpasseResolutionCase:
        self._require_live(now)
        return replace(
            self,
            status=ImpasseCaseStatus.REJECTED,
            terminal_reason=require_text(reason, "reason"),
            version=self.version + 1,
        )

    def escalate(self, reason: str, now: datetime) -> ImpasseResolutionCase:
        self._require_live(now)
        return replace(
            self,
            status=ImpasseCaseStatus.ESCALATED,
            terminal_reason=require_text(reason, "reason"),
            version=self.version + 1,
        )

    def expire(self, now: datetime) -> ImpasseResolutionCase:
        require_aware(now, "now")
        if now < self.deadline:
            raise MechanismVersionConflict("B2 case has not expired")
        if self.status.terminal:
            return self
        return replace(
            self,
            status=ImpasseCaseStatus.EXPIRED,
            terminal_reason="resolution deadline exceeded",
            version=self.version + 1,
        )


class ImpasseCaseRepository(Protocol):
    """Repository contract for scope-qualified, versioned B2 child cases."""

    def save_new(self, case: ImpasseResolutionCase) -> None: ...
    def find_by_id(self, case_id: str) -> ImpasseResolutionCase | None: ...
    def compare_and_set(
        self, case_id: str, expected_version: int, replacement: ImpasseResolutionCase
    ) -> bool: ...


class InMemoryImpasseCaseRepository:
    def __init__(self) -> None:
        self._cases: dict[str, ImpasseResolutionCase] = {}
        self._lock = threading.RLock()

    def save_new(self, case: ImpasseResolutionCase) -> None:
        with self._lock:
            if case.id in self._cases:
                raise ValueError(f"B2 case already exists: {case.id}")
            self._cases[case.id] = case

    def find_by_id(self, case_id: str) -> ImpasseResolutionCase | None:
        with self._lock:
            return self._cases.get(case_id)

    def compare_and_set(
        self, case_id: str, expected_version: int, replacement: ImpasseResolutionCase
    ) -> bool:
        with self._lock:
            current = self._cases.get(case_id)
            if current is None or current.version != expected_version:
                return False
            if replacement.id != case_id or replacement.version != expected_version + 1:
                raise ValueError(
                    "B2 CAS replacement must preserve identity and advance one version"
                )
            self._cases[case_id] = replacement
            return True


class ImpasseResolutionService:
    def __init__(
        self,
        repository: ImpasseCaseRepository,
        detector: DeterministicImpasseDetector | None = None,
    ) -> None:
        self._repository = repository
        self._detector = detector or DeterministicImpasseDetector()

    def detect(self, signals: Iterable[ImpasseSignal]) -> tuple[ImpasseSignal, ...]:
        return self._detector.consolidate(signals)

    def open(
        self,
        case_id: str,
        scope_id: MemoryScopeId,
        execution_id: str,
        parent: ParentContextSnapshot,
        signal: ImpasseSignal,
        parent_capabilities: Iterable[ChildCapability],
        child_capabilities: Iterable[ChildCapability],
        now: datetime,
        deadline: datetime,
        maximum_child_actions: int,
    ) -> ImpasseResolutionCase:
        case = ImpasseResolutionCase.open(
            case_id,
            scope_id,
            execution_id,
            parent,
            signal,
            parent_capabilities,
            child_capabilities,
            now,
            deadline,
            maximum_child_actions,
        )
        self._repository.save_new(case)
        return case

    def get(self, case_id: str) -> ImpasseResolutionCase:
        value = self._repository.find_by_id(case_id)
        if value is None:
            raise KeyError(f"unknown B2 case: {case_id}")
        return value

    def _update(self, case_id: str, expected_version: int, transition) -> ImpasseResolutionCase:
        current = self.get(case_id)
        if current.version != expected_version:
            raise MechanismVersionConflict("B2 case version conflict")
        replacement = transition(current)
        if replacement is current:
            return current
        if not self._repository.compare_and_set(case_id, expected_version, replacement):
            raise MechanismVersionConflict("B2 case changed concurrently")
        return replacement

    def start(self, case_id: str, expected_version: int, now: datetime) -> ImpasseResolutionCase:
        return self._update(case_id, expected_version, lambda item: item.start(now))

    def record_child_action(
        self, case_id: str, expected_version: int, capability: ChildCapability, now: datetime
    ) -> ImpasseResolutionCase:
        return self._update(
            case_id, expected_version, lambda item: item.record_child_action(capability, now)
        )

    def resolve(
        self,
        case_id: str,
        expected_version: int,
        result: ChildResolutionResult,
        current_parent: ParentContextSnapshot,
        now: datetime,
    ) -> ImpasseResolutionCase:
        return self._update(
            case_id, expected_version, lambda item: item.resolve(result, current_parent, now)
        )

    def reject(
        self, case_id: str, expected_version: int, reason: str, now: datetime
    ) -> ImpasseResolutionCase:
        return self._update(case_id, expected_version, lambda item: item.reject(reason, now))

    def escalate(
        self, case_id: str, expected_version: int, reason: str, now: datetime
    ) -> ImpasseResolutionCase:
        return self._update(case_id, expected_version, lambda item: item.escalate(reason, now))

    def expire(self, case_id: str, expected_version: int, now: datetime) -> ImpasseResolutionCase:
        return self._update(case_id, expected_version, lambda item: item.expire(now))


__all__ = [
    "B2_TRACE",
    "ChildCapability",
    "ChildResolutionResult",
    "DeterministicImpasseDetector",
    "ImpasseCaseRepository",
    "ImpasseCaseStatus",
    "ImpasseResolutionCase",
    "ImpasseResolutionService",
    "ImpasseSeverity",
    "ImpasseSignal",
    "ImpasseType",
    "InMemoryImpasseCaseRepository",
    "ParentContextSnapshot",
    "ResolutionDisposition",
    "ResolutionFinding",
]


from .procedures import (  # noqa: E402
    InMemoryRecoveryProcedureArtifactStore,
    InMemoryRecoveryProcedureDraftRepository,
    RecoveryProcedureApproval,
    RecoveryProcedureApprovalAuthority,
    RecoveryProcedureArtifact,
    RecoveryProcedureDraft,
    RecoveryProcedureDraftRequest,
    RecoveryProcedureDraftService,
    RecoveryProcedurePromotionService,
    RecoveryProcedureStatus,
    ReusableRecoveryProcedure,
)

__all__ += [
    "InMemoryRecoveryProcedureArtifactStore",
    "InMemoryRecoveryProcedureDraftRepository",
    "RecoveryProcedureApproval",
    "RecoveryProcedureApprovalAuthority",
    "RecoveryProcedureArtifact",
    "RecoveryProcedureDraft",
    "RecoveryProcedureDraftRequest",
    "RecoveryProcedureDraftService",
    "RecoveryProcedurePromotionService",
    "RecoveryProcedureStatus",
    "ReusableRecoveryProcedure",
]
