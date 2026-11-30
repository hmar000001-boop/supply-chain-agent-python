"""Governed creation and promotion of reusable B2 recovery procedures.

Only host-authored opaque keys and registered action descriptors are stored. Child-generated
narrative remains evidence, never executable instructions or action arguments.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from threading import RLock
from typing import Protocol

from ...actions.contracts import ActionDescriptor, ActionEffect, ActionId, Capability
from ...actions.dispatcher import ActionRegistry
from ...memory.common import (
    EvidenceReference,
    MemoryConflictError,
    MemoryScopeId,
    Provenance,
    ProvenanceSource,
    require_aware,
    require_text,
)
from ...memory.procedural import (
    ProceduralMemoryService,
    ProcedureArtifactReference,
    ProcedureKind,
    ProcedureStatus,
    ProcedureVersion,
)
from . import (
    ImpasseCaseStatus,
    ImpasseResolutionService,
    ParentContextSnapshot,
    ResolutionDisposition,
)


class RecoveryProcedureStatus(StrEnum):
    DRAFT = "DRAFT"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"


def _opaque_key(value: str, field: str) -> str:
    result = require_text(value, field)
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,159}", result) is None:
        raise ValueError(f"{field} must be a registered opaque key, not free-form instructions")
    return result


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _unique_keys(values: Iterable[str], field: str) -> tuple[str, ...]:
    result = tuple(dict.fromkeys(_opaque_key(value, field) for value in values))
    return result


@dataclass(frozen=True, slots=True)
class RecoveryProcedureDraftRequest:
    draft_id: str
    impasse_case_id: str
    expected_case_version: int
    scope_id: MemoryScopeId
    current_parent: ParentContextSnapshot
    condition_key: str
    action_ids: tuple[ActionId, ...]
    precondition_keys: tuple[str, ...]
    expected_postcondition_keys: tuple[str, ...]
    failure_condition_keys: tuple[str, ...]
    expires_at: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "draft_id", require_text(self.draft_id, "draft_id"))
        object.__setattr__(
            self, "impasse_case_id", require_text(self.impasse_case_id, "impasse_case_id")
        )
        if self.expected_case_version < 0:
            raise ValueError("expected_case_version cannot be negative")
        if self.scope_id != self.current_parent.scope_id:
            raise PermissionError("draft request scope differs from parent scope")
        object.__setattr__(self, "condition_key", _opaque_key(self.condition_key, "condition_key"))
        action_ids = tuple(self.action_ids)
        if not action_ids or any(not isinstance(item, ActionId) for item in action_ids):
            raise ValueError("registered action identifiers are required")
        if len(set(action_ids)) != len(action_ids):
            raise ValueError("duplicate action identifiers are not allowed")
        object.__setattr__(self, "action_ids", action_ids)
        for name in ("precondition_keys", "expected_postcondition_keys", "failure_condition_keys"):
            values = _unique_keys(getattr(self, name), name)
            if not values:
                raise ValueError(f"{name} must contain at least one registered key")
            object.__setattr__(self, name, values)
        require_aware(self.expires_at, "expires_at")


@dataclass(frozen=True, slots=True)
class RegisteredRecoveryActionReference:
    action_id: str
    required_capability: Capability
    effect: ActionEffect
    descriptor_fingerprint: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "action_id", require_text(self.action_id, "action_id"))
        if not isinstance(self.required_capability, Capability) or not isinstance(
            self.effect, ActionEffect
        ):
            raise ValueError("registered recovery action must preserve typed capability and effect")
        fingerprint = self.descriptor_fingerprint.lower().strip()
        if re.fullmatch(r"[0-9a-f]{64}", fingerprint) is None:
            raise ValueError("descriptor_fingerprint must be SHA-256")
        object.__setattr__(self, "descriptor_fingerprint", fingerprint)


@dataclass(frozen=True, slots=True)
class RecoveryProcedureDraft:
    id: str
    scope_id: MemoryScopeId
    execution_id: str
    impasse_case_id: str
    parent_request_id: str
    parent_working_memory_version: int
    objective_fingerprint: str
    condition_key: str
    actions: tuple[RegisteredRecoveryActionReference, ...]
    precondition_keys: tuple[str, ...]
    expected_postcondition_keys: tuple[str, ...]
    failure_condition_keys: tuple[str, ...]
    evidence: tuple[EvidenceReference, ...]
    source_fingerprint: str
    version: int
    status: RecoveryProcedureStatus
    created_at: datetime
    updated_at: datetime
    expires_at: datetime
    approved_by: str | None = None
    approval_reference: str | None = None
    approved_at: datetime | None = None

    def __post_init__(self) -> None:
        for name in (
            "id",
            "execution_id",
            "impasse_case_id",
            "parent_request_id",
            "objective_fingerprint",
        ):
            object.__setattr__(self, name, require_text(getattr(self, name), name))
        if self.parent_working_memory_version < 0 or self.version < 0:
            raise ValueError("versions cannot be negative")
        object.__setattr__(self, "condition_key", _opaque_key(self.condition_key, "condition_key"))
        actions = tuple(self.actions)
        if not actions or any(
            not isinstance(item, RegisteredRecoveryActionReference) for item in actions
        ):
            raise ValueError("a recovery draft must reference registered actions")
        if len({item.action_id for item in actions}) != len(actions):
            raise ValueError("duplicate recovery action reference")
        object.__setattr__(self, "actions", actions)
        for name in ("precondition_keys", "expected_postcondition_keys", "failure_condition_keys"):
            values = _unique_keys(getattr(self, name), name)
            if not values:
                raise ValueError(f"{name} are required")
            object.__setattr__(self, name, values)
        evidence = tuple(dict.fromkeys(self.evidence))
        if not evidence:
            raise ValueError("verified source evidence is required")
        object.__setattr__(self, "evidence", evidence)
        fingerprint = self.source_fingerprint.lower().strip()
        if re.fullmatch(r"[0-9a-f]{64}", fingerprint) is None:
            raise ValueError("source_fingerprint must be SHA-256")
        object.__setattr__(self, "source_fingerprint", fingerprint)
        if not isinstance(self.status, RecoveryProcedureStatus):
            raise ValueError("invalid recovery draft status")
        for name in ("created_at", "updated_at", "expires_at"):
            require_aware(getattr(self, name), name)
        if self.updated_at < self.created_at or self.expires_at <= self.created_at:
            raise ValueError("recovery draft timestamps are inconsistent")
        if self.status == RecoveryProcedureStatus.EXPIRED:
            if self.updated_at < self.expires_at:
                raise ValueError("expired draft update time cannot precede its expiry")
        elif self.updated_at > self.expires_at:
            raise ValueError("live draft update time cannot follow its expiry")
        if self.status == RecoveryProcedureStatus.APPROVED:
            object.__setattr__(self, "approved_by", require_text(self.approved_by, "approved_by"))
            object.__setattr__(
                self,
                "approval_reference",
                require_text(self.approval_reference, "approval_reference"),
            )
            require_aware(self.approved_at, "approved_at")
            if self.approved_at < self.created_at or self.approved_at >= self.expires_at:
                raise ValueError("approval timestamp outside draft validity interval")
        elif any(
            value is not None
            for value in (self.approved_by, self.approval_reference, self.approved_at)
        ):
            raise ValueError("approval metadata is valid only for APPROVED drafts")

    def approve(self, approver: str, reference: str, at: datetime) -> RecoveryProcedureDraft:
        self._require_live_draft(at)
        return self._revise(
            status=RecoveryProcedureStatus.APPROVED,
            updated_at=at,
            approved_by=require_text(approver, "approver"),
            approval_reference=require_text(reference, "approval_reference"),
            approved_at=at,
        )

    def reject(self, at: datetime) -> RecoveryProcedureDraft:
        self._require_live_draft(at)
        return self._revise(status=RecoveryProcedureStatus.REJECTED, updated_at=at)

    def expire(self, at: datetime) -> RecoveryProcedureDraft:
        require_aware(at, "at")
        if at < self.expires_at:
            raise RuntimeError("recovery draft has not expired")
        if self.status != RecoveryProcedureStatus.DRAFT:
            return self
        return self._revise(status=RecoveryProcedureStatus.EXPIRED, updated_at=at)

    def same_source(self, other: RecoveryProcedureDraft) -> bool:
        return (
            other is not None
            and self.id == other.id
            and self.scope_id == other.scope_id
            and self.source_fingerprint == other.source_fingerprint
        )

    def _require_live_draft(self, at: datetime) -> None:
        require_aware(at, "at")
        if self.status != RecoveryProcedureStatus.DRAFT:
            raise RuntimeError("only a DRAFT procedure can transition")
        if at < self.created_at or at >= self.expires_at:
            raise RuntimeError("recovery draft is outside its validity interval")

    def _revise(self, **changes: object) -> RecoveryProcedureDraft:
        return replace(self, version=self.version + 1, **changes)


@dataclass(frozen=True, slots=True)
class RecoveryProcedureApproval:
    approver_id: str
    approval_reference: str
    approved_at: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "approver_id", require_text(self.approver_id, "approver_id"))
        object.__setattr__(
            self, "approval_reference", require_text(self.approval_reference, "approval_reference")
        )
        require_aware(self.approved_at, "approved_at")


@dataclass(frozen=True, slots=True)
class RecoveryProcedureArtifact:
    format_version: int
    source_draft_id: str
    scope_id: MemoryScopeId
    condition_key: str
    objective_fingerprint: str
    actions: tuple[RegisteredRecoveryActionReference, ...]
    precondition_keys: tuple[str, ...]
    expected_postcondition_keys: tuple[str, ...]
    failure_condition_keys: tuple[str, ...]
    evidence: tuple[EvidenceReference, ...]
    source_fingerprint: str
    approved_by: str
    approval_reference: str
    approved_at: datetime

    def __post_init__(self) -> None:
        if self.format_version != 1:
            raise ValueError("unsupported recovery procedure artifact format")
        object.__setattr__(
            self, "source_draft_id", require_text(self.source_draft_id, "source_draft_id")
        )
        object.__setattr__(self, "condition_key", _opaque_key(self.condition_key, "condition_key"))
        for name in ("objective_fingerprint", "source_fingerprint"):
            digest = getattr(self, name).lower().strip()
            if re.fullmatch(r"[0-9a-f]{64}", digest) is None:
                raise ValueError(f"{name} must be SHA-256")
            object.__setattr__(self, name, digest)
        actions = tuple(sorted(self.actions, key=lambda value: value.action_id))
        if not actions or len({item.action_id for item in actions}) != len(actions):
            raise ValueError("artifact requires unique registered actions")
        object.__setattr__(self, "actions", actions)
        for name in ("precondition_keys", "expected_postcondition_keys", "failure_condition_keys"):
            raw = tuple(getattr(self, name))
            values = tuple(sorted(_unique_keys(raw, name)))
            if not values or len(values) != len(raw):
                raise ValueError(f"{name} must contain unique registered keys")
            object.__setattr__(self, name, values)
        evidence = tuple(
            sorted(set(self.evidence), key=lambda item: (item.evidence_type, item.evidence_id))
        )
        if not evidence or len(evidence) != len(self.evidence):
            raise ValueError("artifact requires unique evidence references")
        object.__setattr__(self, "evidence", evidence)
        object.__setattr__(self, "approved_by", require_text(self.approved_by, "approved_by"))
        object.__setattr__(
            self, "approval_reference", require_text(self.approval_reference, "approval_reference")
        )
        require_aware(self.approved_at, "approved_at")

    @classmethod
    def from_draft(cls, draft: RecoveryProcedureDraft) -> RecoveryProcedureArtifact:
        if draft.status != RecoveryProcedureStatus.APPROVED:
            raise RuntimeError("only approved B2 drafts can become procedural artifacts")
        return cls(
            1,
            draft.id,
            draft.scope_id,
            draft.condition_key,
            draft.objective_fingerprint,
            draft.actions,
            draft.precondition_keys,
            draft.expected_postcondition_keys,
            draft.failure_condition_keys,
            draft.evidence,
            draft.source_fingerprint,
            draft.approved_by,
            draft.approval_reference,
            draft.approved_at,
        )

    def canonical_bytes(self) -> bytes:
        data = {
            "formatVersion": self.format_version,
            "sourceDraftId": self.source_draft_id,
            "scopeId": self.scope_id.value,
            "conditionKey": self.condition_key,
            "objectiveFingerprint": self.objective_fingerprint,
            "actions": [
                {
                    "actionId": item.action_id,
                    "requiredCapability": item.required_capability.value,
                    "effect": item.effect.value,
                    "descriptorFingerprint": item.descriptor_fingerprint,
                }
                for item in self.actions
            ],
            "preconditionKeys": self.precondition_keys,
            "expectedPostconditionKeys": self.expected_postcondition_keys,
            "failureConditionKeys": self.failure_condition_keys,
            "evidence": [[item.evidence_type, item.evidence_id] for item in self.evidence],
            "sourceFingerprint": self.source_fingerprint,
            "approvedBy": self.approved_by,
            "approvalReference": self.approval_reference,
            "approvedAt": self.approved_at.isoformat(),
        }
        return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
            "utf-8"
        )


class RecoveryDraftEvidenceVerifier(Protocol):
    def verify(
        self, scope_id: MemoryScopeId, evidence: tuple[EvidenceReference, ...], at: datetime
    ) -> bool: ...


class RecoveryProcedureApprovalAuthority(Protocol):
    def is_authorized(
        self, draft: RecoveryProcedureDraft, approver_id: str, approval_reference: str, at: datetime
    ) -> bool: ...


class RecoveryProcedureDraftRepository(Protocol):
    def save_new(self, draft: RecoveryProcedureDraft) -> None: ...
    def find_by_id(self, draft_id: str) -> RecoveryProcedureDraft | None: ...
    def compare_and_set(
        self, draft_id: str, expected_version: int, replacement: RecoveryProcedureDraft
    ) -> bool: ...


class InMemoryRecoveryProcedureDraftRepository:
    def __init__(self) -> None:
        self._items: dict[str, RecoveryProcedureDraft] = {}
        self._lock = RLock()

    def save_new(self, draft: RecoveryProcedureDraft) -> None:
        with self._lock:
            if draft.id in self._items:
                raise ValueError(f"recovery procedure draft already exists: {draft.id}")
            self._items[draft.id] = draft

    def find_by_id(self, draft_id: str) -> RecoveryProcedureDraft | None:
        with self._lock:
            return self._items.get(draft_id)

    def compare_and_set(
        self, draft_id: str, expected_version: int, replacement: RecoveryProcedureDraft
    ) -> bool:
        with self._lock:
            current = self._items.get(draft_id)
            if current is None or current.version != expected_version:
                return False
            if replacement.id != draft_id or replacement.version != expected_version + 1:
                raise ValueError(
                    "recovery draft CAS must preserve identity and advance one version"
                )
            self._items[draft_id] = replacement
            return True


class RecoveryProcedureActionReferences:
    @staticmethod
    def current(registry: ActionRegistry, action_id: ActionId) -> RegisteredRecoveryActionReference:
        descriptor: ActionDescriptor = registry.require(action_id).descriptor
        canonical = "|".join(
            (
                descriptor.id.value,
                descriptor.name,
                descriptor.description,
                descriptor.category.value,
                descriptor.effect.value,
                descriptor.required_capability.value,
                str(descriptor.idempotency_required).lower(),
            )
        )
        return RegisteredRecoveryActionReference(
            descriptor.id.value,
            descriptor.required_capability,
            descriptor.effect,
            _sha256(canonical),
        )


class RecoveryProcedureDraftService:
    def __init__(
        self,
        impasses: ImpasseResolutionService,
        actions: ActionRegistry,
        repository: RecoveryProcedureDraftRepository,
        evidence_verifier: RecoveryDraftEvidenceVerifier,
        approval_authority: RecoveryProcedureApprovalAuthority,
    ) -> None:
        self._impasses = impasses
        self._actions = actions
        self._repository = repository
        self._evidence_verifier = evidence_verifier
        self._approval_authority = approval_authority

    def create_draft(
        self, request: RecoveryProcedureDraftRequest, now: datetime
    ) -> RecoveryProcedureDraft:
        case = self._impasses.get(request.impasse_case_id)
        if case.version != request.expected_case_version:
            raise RuntimeError("impasse case version changed")
        if (
            case.status != ImpasseCaseStatus.RESOLVED
            or case.result is None
            or case.result.disposition == ResolutionDisposition.UNRESOLVED
        ):
            raise RuntimeError("only a verified resolved child case can produce a procedure draft")
        self._require_parent(
            case.scope_id,
            case.parent_request_id,
            case.parent_working_memory_version,
            case.objective_fingerprint,
            request.scope_id,
            request.current_parent,
        )
        require_aware(now, "now")
        if now < case.opened_at or now >= request.expires_at or request.expires_at > case.deadline:
            raise ValueError("draft time/expiry is outside the resolved case interval")
        evidence = tuple(
            dict.fromkeys(item for finding in case.result.findings for item in finding.evidence)
        )
        if not evidence or not self._evidence_verifier.verify(request.scope_id, evidence, now):
            raise PermissionError(
                "child findings contain evidence that is missing, stale or outside scope"
            )
        action_refs = tuple(
            RecoveryProcedureActionReferences.current(self._actions, item)
            for item in request.action_ids
        )
        fingerprint = self._source_fingerprint(case, request, action_refs, evidence)
        draft = RecoveryProcedureDraft(
            request.draft_id,
            request.scope_id,
            case.execution_id,
            case.id,
            case.parent_request_id,
            case.parent_working_memory_version,
            case.objective_fingerprint,
            request.condition_key,
            action_refs,
            request.precondition_keys,
            request.expected_postcondition_keys,
            request.failure_condition_keys,
            evidence,
            fingerprint,
            0,
            RecoveryProcedureStatus.DRAFT,
            now,
            now,
            request.expires_at,
        )
        existing = self._repository.find_by_id(draft.id)
        if existing is not None:
            if existing.same_source(draft):
                return existing
            raise PermissionError("draft ID is already bound to a different source or proposal")
        try:
            self._repository.save_new(draft)
            return draft
        except ValueError as concurrent:
            raced = self._repository.find_by_id(draft.id)
            if raced is not None and raced.same_source(draft):
                return raced
            raise PermissionError("draft ID raced with a different proposal") from concurrent

    def approve(
        self,
        draft_id: str,
        expected_version: int,
        current_parent: ParentContextSnapshot,
        approval: RecoveryProcedureApproval,
        now: datetime,
    ) -> RecoveryProcedureDraft:
        current = self.get(draft_id)
        if current.version != expected_version:
            raise RuntimeError("recovery draft version conflict")
        self._require_draft_parent(current, current_parent)
        if not self._evidence_verifier.verify(current.scope_id, current.evidence, now):
            raise PermissionError("draft evidence is no longer valid")
        self._verify_action_descriptors(current.actions)
        if approval.approved_at > now:
            raise ValueError("approval timestamp cannot be in the future")
        if not self._approval_authority.is_authorized(
            current,
            approval.approver_id,
            approval.approval_reference,
            now,
        ):
            raise PermissionError("recovery procedure approval is not authorized")
        replacement = current.approve(
            approval.approver_id, approval.approval_reference, approval.approved_at
        )
        if not self._repository.compare_and_set(draft_id, expected_version, replacement):
            raise RuntimeError("recovery draft changed concurrently")
        return replacement

    def reject(self, draft_id: str, expected_version: int, at: datetime) -> RecoveryProcedureDraft:
        current = self.get(draft_id)
        if current.version != expected_version:
            raise RuntimeError("recovery draft version conflict")
        replacement = current.reject(at)
        if not self._repository.compare_and_set(draft_id, expected_version, replacement):
            raise RuntimeError("recovery draft changed concurrently")
        return replacement

    def expire(self, draft_id: str, expected_version: int, at: datetime) -> RecoveryProcedureDraft:
        current = self.get(draft_id)
        if current.version != expected_version:
            raise RuntimeError("recovery draft version conflict")
        replacement = current.expire(at)
        if replacement is current:
            return current
        if not self._repository.compare_and_set(draft_id, expected_version, replacement):
            raise RuntimeError("recovery draft changed concurrently")
        return replacement

    def get(self, draft_id: str) -> RecoveryProcedureDraft:
        value = self._repository.find_by_id(draft_id)
        if value is None:
            raise KeyError(f"unknown recovery procedure draft: {draft_id}")
        return value

    def verify_artifact(self, artifact: RecoveryProcedureArtifact, at: datetime) -> None:
        if not self._evidence_verifier.verify(artifact.scope_id, artifact.evidence, at):
            raise PermissionError("recovery procedure evidence is stale, missing or outside scope")
        self._verify_action_descriptors(artifact.actions)

    def _verify_action_descriptors(
        self, references: tuple[RegisteredRecoveryActionReference, ...]
    ) -> None:
        for reference in references:
            current = RecoveryProcedureActionReferences.current(
                self._actions, ActionId(reference.action_id)
            )
            if current != reference:
                raise PermissionError(
                    f"registered recovery action changed after approval: {reference.action_id}"
                )

    @staticmethod
    def _require_parent(
        scope_id: MemoryScopeId,
        request_id: str,
        working_version: int,
        objective_fingerprint: str,
        current_scope: MemoryScopeId,
        parent: ParentContextSnapshot,
    ) -> None:
        if (
            scope_id != current_scope
            or scope_id != parent.scope_id
            or request_id != parent.request_id
            or working_version != parent.working_memory_version
            or objective_fingerprint != parent.objective_fingerprint
        ):
            raise PermissionError(
                "parent scope, request, version or objective changed since child resolution"
            )

    @classmethod
    def _require_draft_parent(
        cls, draft: RecoveryProcedureDraft, parent: ParentContextSnapshot
    ) -> None:
        cls._require_parent(
            draft.scope_id,
            draft.parent_request_id,
            draft.parent_working_memory_version,
            draft.objective_fingerprint,
            parent.scope_id,
            parent,
        )

    @staticmethod
    def _source_fingerprint(
        case,
        request: RecoveryProcedureDraftRequest,
        actions: tuple[RegisteredRecoveryActionReference, ...],
        evidence: tuple[EvidenceReference, ...],
    ) -> str:
        payload = {
            "case": [
                case.id,
                case.scope_id.value,
                case.execution_id,
                case.parent_request_id,
                case.parent_working_memory_version,
                case.objective_fingerprint,
            ],
            "condition": request.condition_key,
            "actions": [
                [
                    item.action_id,
                    item.required_capability.value,
                    item.effect.value,
                    item.descriptor_fingerprint,
                ]
                for item in actions
            ],
            "preconditions": request.precondition_keys,
            "postconditions": request.expected_postcondition_keys,
            "failures": request.failure_condition_keys,
            "evidence": sorted([[item.evidence_type, item.evidence_id] for item in evidence]),
            "expiresAt": request.expires_at.isoformat(),
        }
        return _sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        )


class RecoveryProcedureArtifactStore(Protocol):
    def publish(self, artifact: RecoveryProcedureArtifact) -> ProcedureArtifactReference: ...
    def retrieve(
        self, reference: ProcedureArtifactReference, expected_scope: MemoryScopeId
    ) -> RecoveryProcedureArtifact | None: ...


class InMemoryRecoveryProcedureArtifactStore:
    """Immutable content-addressed artifact store; durable adapter is an M5 concern."""

    def __init__(self) -> None:
        self._items: dict[str, RecoveryProcedureArtifact] = {}
        self._lock = RLock()

    def publish(self, artifact: RecoveryProcedureArtifact) -> ProcedureArtifactReference:
        payload = artifact.canonical_bytes()
        digest = hashlib.sha256(payload).hexdigest()
        with self._lock:
            existing = self._items.get(digest)
            if existing is not None and existing != artifact:
                raise RuntimeError("content-address collision for recovery procedure artifact")
            self._items[digest] = artifact
        return ProcedureArtifactReference(f"memory://b2-recovery/{digest}", digest)

    def retrieve(
        self, reference: ProcedureArtifactReference, expected_scope: MemoryScopeId
    ) -> RecoveryProcedureArtifact | None:
        with self._lock:
            artifact = self._items.get(reference.sha256)
        if artifact is None:
            return None
        if artifact.scope_id != expected_scope:
            raise PermissionError("recovery artifact belongs to a different memory scope")
        if hashlib.sha256(artifact.canonical_bytes()).hexdigest() != reference.sha256:
            raise RuntimeError("recovery artifact content hash mismatch")
        return artifact


@dataclass(frozen=True, slots=True)
class ReusableRecoveryProcedure:
    procedure: ProcedureVersion
    artifact: RecoveryProcedureArtifact

    def __post_init__(self) -> None:
        if self.procedure.scope_id != self.artifact.scope_id:
            raise PermissionError("procedure/artifact scope mismatch")
        if (
            self.procedure.provenance.source_id != self.artifact.source_draft_id
            or self.procedure.provenance.source_version != self.artifact.source_fingerprint
        ):
            raise PermissionError("procedure provenance does not match recovery artifact")


class RecoveryProcedurePromotionService:
    MAX_STAGE_ATTEMPTS = 4

    def __init__(
        self,
        drafts: RecoveryProcedureDraftService,
        procedural_memory: ProceduralMemoryService,
        artifacts: RecoveryProcedureArtifactStore,
        actions: ActionRegistry,
        evidence_verifier: RecoveryDraftEvidenceVerifier,
    ) -> None:
        self._drafts = drafts
        self._procedural_memory = procedural_memory
        self._artifacts = artifacts
        self._actions = actions
        self._evidence_verifier = evidence_verifier

    def stage_approved_draft(
        self,
        draft_id: str,
        expected_draft_version: int,
        requested_scope: MemoryScopeId,
        now: datetime,
    ) -> ProcedureVersion:
        draft = self._drafts.get(draft_id)
        self._require_approved_source(draft, expected_draft_version, requested_scope, now)
        artifact = RecoveryProcedureArtifact.from_draft(draft)
        self._verify_evidence_and_descriptors(artifact, now)
        artifact_reference = self._artifacts.publish(artifact)
        key = self.procedure_key(draft.condition_key)

        for attempt in range(self.MAX_STAGE_ATTEMPTS):
            versions = self._procedural_memory.versions(requested_scope, key)
            promoted = next(
                (item for item in versions if item.provenance.source_id == draft.id), None
            )
            if promoted is not None:
                if (
                    promoted.provenance.source_version != draft.source_fingerprint
                    or promoted.artifact != artifact_reference
                    or promoted.kind != ProcedureKind.RUNBOOK
                ):
                    raise PermissionError(
                        "B2 draft is already bound to a different procedural-memory artifact"
                    )
                return promoted
            latest = max(versions, key=lambda item: item.version_number, default=None)
            next_version = 1 if latest is None else latest.version_number + 1
            provenance = Provenance(
                ProvenanceSource.HUMAN_VERIFIED,
                draft.id,
                draft.approved_at,
                now,
                draft.source_fingerprint,
            )
            staged = ProcedureVersion.draft(
                requested_scope,
                key,
                next_version,
                ProcedureKind.RUNBOOK,
                f"Approved B2 recovery procedure for condition {draft.condition_key}",
                artifact_reference,
                provenance,
                now,
                draft.approved_by,
                None if latest is None else latest.id,
            )
            try:
                return self._procedural_memory.stage(staged)
            except MemoryConflictError:
                if attempt == self.MAX_STAGE_ATTEMPTS - 1:
                    raise
        raise RuntimeError("recovery procedure could not be appended after bounded retries")

    def validate(
        self, procedure_id: str, expected_revision: int, reviewer: str, at: datetime
    ) -> ProcedureVersion:
        current = self._procedural_memory.load(procedure_id)
        self._require_recovery_runbook(current)
        self._require_independent_actor(
            reviewer,
            current.created_by,
            "procedural reviewer must be independent of the B2 draft approver",
        )
        return self._procedural_memory.validate(procedure_id, expected_revision, reviewer, at)

    def activate(
        self, procedure_id: str, expected_revision: int, approver: str, at: datetime
    ) -> ProcedureVersion:
        current = self._procedural_memory.load(procedure_id)
        self._require_recovery_runbook(current)
        if current.status != ProcedureStatus.VALIDATED:
            raise RuntimeError("recovery procedure must be separately validated before activation")
        self._require_independent_actor(
            approver,
            current.created_by,
            "procedural approver must be independent of the B2 draft approver",
        )
        self._require_independent_actor(
            approver,
            current.validated_by,
            "procedural approver must be independent of the procedural reviewer",
        )
        return self._procedural_memory.activate(procedure_id, expected_revision, approver, at)

    def reject(
        self, procedure_id: str, expected_revision: int, reviewer: str, at: datetime
    ) -> ProcedureVersion:
        current = self._procedural_memory.load(procedure_id)
        self._require_recovery_runbook(current)
        self._require_independent_actor(
            reviewer,
            current.created_by,
            "procedural reviewer must be independent of the B2 draft approver",
        )
        return self._procedural_memory.reject(procedure_id, expected_revision, reviewer, at)

    def retrieve_active(
        self, scope: MemoryScopeId, condition_key: str, at: datetime
    ) -> ReusableRecoveryProcedure | None:
        require_aware(at, "at")
        key = self.procedure_key(condition_key)
        procedure = self._procedural_memory.active(scope, key)
        if procedure is None:
            return None
        self._require_recovery_runbook(procedure)
        artifact = self._artifacts.retrieve(procedure.artifact, scope)
        if artifact is None:
            raise RuntimeError("active recovery procedure references a missing artifact")
        if (
            artifact.scope_id != scope
            or artifact.condition_key != condition_key
            or artifact.source_draft_id != procedure.provenance.source_id
            or artifact.source_fingerprint != procedure.provenance.source_version
            or artifact.approved_by != procedure.created_by
        ):
            raise PermissionError(
                "active recovery procedure metadata does not match its artifact and provenance"
            )
        self._verify_evidence_and_descriptors(artifact, at)
        return ReusableRecoveryProcedure(procedure, artifact)

    def _verify_evidence_and_descriptors(
        self, artifact: RecoveryProcedureArtifact, at: datetime
    ) -> None:
        if not self._evidence_verifier.verify(artifact.scope_id, artifact.evidence, at):
            raise PermissionError("recovery procedure evidence is stale, missing or outside scope")
        for reference in artifact.actions:
            current = RecoveryProcedureActionReferences.current(
                self._actions, ActionId(reference.action_id)
            )
            if current != reference:
                raise PermissionError(
                    f"registered recovery action changed after approval: {reference.action_id}"
                )

    @staticmethod
    def procedure_key(condition_key: str) -> str:
        return f"b2.recovery.{_opaque_key(condition_key, "condition_key")}"

    @staticmethod
    def _require_approved_source(
        draft: RecoveryProcedureDraft,
        expected_version: int,
        requested_scope: MemoryScopeId,
        now: datetime,
    ) -> None:
        require_aware(now, "now")
        if draft.version != expected_version:
            raise RuntimeError("recovery draft version conflict")
        if draft.status != RecoveryProcedureStatus.APPROVED:
            raise RuntimeError("only an approved B2 draft can be promoted")
        if draft.scope_id != requested_scope:
            raise PermissionError("recovery draft scope does not match promotion scope")
        if now < draft.approved_at or now >= draft.expires_at:
            raise RuntimeError("approved B2 draft is outside its promotion validity interval")

    @staticmethod
    def _require_independent_actor(actor: str, other: str, message: str) -> None:
        value = require_text(actor, "actor")
        if value == other:
            raise PermissionError(message)

    @staticmethod
    def _require_recovery_runbook(procedure: ProcedureVersion) -> None:
        if (
            procedure.kind != ProcedureKind.RUNBOOK
            or not procedure.procedure_key.startswith("b2.recovery.")
            or procedure.provenance.source != ProvenanceSource.HUMAN_VERIFIED
        ):
            raise PermissionError("procedural item is not a governed B2 recovery runbook")
