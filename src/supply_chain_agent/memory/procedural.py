"""Governed, immutable procedure versions; draft content is never an active capability."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from threading import RLock
from typing import Protocol
from urllib.parse import urlparse
from uuid import uuid4

from .common import (
    MemoryConflictError,
    MemoryNotFoundError,
    MemoryScopeId,
    MemoryVersionConflictError,
    Provenance,
    require_aware,
    require_text,
)


class ProcedureKind(StrEnum):
    RUNBOOK = "RUNBOOK"
    PLAYBOOK = "PLAYBOOK"
    POLICY = "POLICY"
    WORKFLOW = "WORKFLOW"


class ProcedureStatus(StrEnum):
    DRAFT = "DRAFT"
    VALIDATED = "VALIDATED"
    ACTIVE = "ACTIVE"
    RETIRED = "RETIRED"
    REJECTED = "REJECTED"


@dataclass(frozen=True, slots=True)
class ProcedureArtifactReference:
    uri: str
    sha256: str

    def __post_init__(self) -> None:
        uri = require_text(self.uri, "artifact uri")
        parsed = urlparse(uri)
        if not parsed.scheme:
            raise ValueError("procedure artifact URI must be absolute")
        digest = self.sha256.lower().strip()
        if re.fullmatch(r"[0-9a-f]{64}", digest) is None:
            raise ValueError("procedure artifact digest must be a SHA-256 hex value")
        object.__setattr__(self, "sha256", digest)


@dataclass(frozen=True, slots=True)
class ProcedureVersion:
    id: str
    scope_id: MemoryScopeId
    procedure_key: str
    version_number: int
    kind: ProcedureKind
    description: str
    artifact: ProcedureArtifactReference
    provenance: Provenance
    status: ProcedureStatus
    lifecycle_revision: int
    created_at: datetime
    created_by: str
    validated_at: datetime | None = None
    validated_by: str | None = None
    activated_at: datetime | None = None
    activated_by: str | None = None
    retired_at: datetime | None = None
    rejected_at: datetime | None = None
    rejected_by: str | None = None
    predecessor_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "id", require_text(self.id, "procedure version id"))
        object.__setattr__(self, "procedure_key", require_text(self.procedure_key, "procedure key"))
        object.__setattr__(self, "description", require_text(self.description, "description"))
        object.__setattr__(self, "created_by", require_text(self.created_by, "created_by"))
        if self.version_number < 1 or self.lifecycle_revision < 0:
            raise ValueError(
                "procedure version number must be positive and lifecycle revision non-negative"
            )
        require_aware(self.created_at, "created_at")
        if self.provenance.recorded_at != self.created_at:
            raise ValueError("procedure created_at must match provenance recorded_at")
        for name in ("validated_at", "activated_at", "retired_at", "rejected_at"):
            value = getattr(self, name)
            if value is not None:
                require_aware(value, name)
        for name in ("validated_by", "activated_by", "rejected_by", "predecessor_id"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, require_text(value, name))

        has_validation = self.validated_at is not None or self.validated_by is not None
        has_activation = self.activated_at is not None or self.activated_by is not None
        has_retirement = self.retired_at is not None
        has_rejection = self.rejected_at is not None or self.rejected_by is not None
        if self.status == ProcedureStatus.DRAFT and (
            has_validation or has_activation or has_retirement or has_rejection
        ):
            raise ValueError("draft procedure cannot contain lifecycle decision metadata")
        if self.status == ProcedureStatus.VALIDATED:
            if self.validated_at is None or self.validated_by is None:
                raise ValueError("validated procedure requires reviewer and time")
            if has_activation or has_retirement or has_rejection:
                raise ValueError("validated procedure cannot contain later lifecycle metadata")
        if self.status == ProcedureStatus.ACTIVE:
            if (
                self.validated_at is None
                or self.validated_by is None
                or self.activated_at is None
                or self.activated_by is None
            ):
                raise ValueError("active procedure requires validation and activation metadata")
            if has_retirement or has_rejection:
                raise ValueError("active procedure cannot contain retirement or rejection metadata")
        if self.status == ProcedureStatus.RETIRED:
            if (
                self.validated_at is None
                or self.validated_by is None
                or self.activated_at is None
                or self.activated_by is None
            ):
                raise ValueError("retired procedure requires validation and activation metadata")
            if self.retired_at is None or has_rejection:
                raise ValueError(
                    "retired procedure requires retirement time and cannot be rejected"
                )
        if self.status == ProcedureStatus.REJECTED:
            if self.rejected_at is None or self.rejected_by is None:
                raise ValueError("rejected procedure requires reviewer and time")
            if has_validation or has_activation or has_retirement:
                raise ValueError(
                    (
                        "rejected procedure cannot contain validation, activation or "
                        "retirement metadata"
                    )
                )

        if self.validated_at is not None and self.validated_at < self.created_at:
            raise ValueError("validation cannot precede creation")
        if self.activated_at is not None and (
            self.validated_at is None or self.activated_at < self.validated_at
        ):
            raise ValueError("activation cannot precede validation")
        if self.retired_at is not None and (
            self.activated_at is None or self.retired_at < self.activated_at
        ):
            raise ValueError("retirement cannot precede activation")
        if self.rejected_at is not None and self.rejected_at < self.created_at:
            raise ValueError("rejection cannot precede creation")

    @classmethod
    def draft(
        cls,
        scope_id: MemoryScopeId,
        key: str,
        version_number: int,
        kind: ProcedureKind,
        description: str,
        artifact: ProcedureArtifactReference,
        provenance: Provenance,
        at: datetime,
        author: str,
        predecessor_id: str | None = None,
    ) -> ProcedureVersion:
        return cls(
            str(uuid4()),
            scope_id,
            key,
            version_number,
            kind,
            description,
            artifact,
            provenance,
            ProcedureStatus.DRAFT,
            0,
            at,
            author,
            predecessor_id=predecessor_id,
        )

    def validate(self, reviewer: str, at: datetime) -> ProcedureVersion:
        if self.status != ProcedureStatus.DRAFT:
            raise RuntimeError("only draft procedures can be validated")
        require_aware(at, "at")
        if at < self.created_at:
            raise ValueError("validation cannot precede creation")
        return replace(
            self,
            status=ProcedureStatus.VALIDATED,
            lifecycle_revision=self.lifecycle_revision + 1,
            validated_at=at,
            validated_by=require_text(reviewer, "reviewer"),
        )

    def activate(self, approver: str, at: datetime) -> ProcedureVersion:
        if self.status != ProcedureStatus.VALIDATED:
            raise RuntimeError("only validated procedures can be activated")
        require_aware(at, "at")
        if self.validated_at and at < self.validated_at:
            raise ValueError("activation cannot precede validation")
        return replace(
            self,
            status=ProcedureStatus.ACTIVE,
            lifecycle_revision=self.lifecycle_revision + 1,
            activated_at=at,
            activated_by=require_text(approver, "approver"),
        )

    def retire(self, at: datetime) -> ProcedureVersion:
        if self.status != ProcedureStatus.ACTIVE:
            raise RuntimeError("only active procedures can be retired")
        require_aware(at, "at")
        if self.activated_at and at < self.activated_at:
            raise ValueError("retirement cannot precede activation")
        return replace(
            self,
            status=ProcedureStatus.RETIRED,
            lifecycle_revision=self.lifecycle_revision + 1,
            retired_at=at,
        )

    def reject(self, reviewer: str, at: datetime) -> ProcedureVersion:
        if self.status != ProcedureStatus.DRAFT:
            raise RuntimeError("only draft procedures can be rejected")
        require_aware(at, "at")
        if at < self.created_at:
            raise ValueError("rejection cannot precede creation")
        return replace(
            self,
            status=ProcedureStatus.REJECTED,
            lifecycle_revision=self.lifecycle_revision + 1,
            rejected_at=at,
            rejected_by=require_text(reviewer, "reviewer"),
        )


class ProceduralMemoryRepository(Protocol):
    def stage(self, draft: ProcedureVersion) -> ProcedureVersion: ...
    def find_by_id(self, procedure_id: str) -> ProcedureVersion | None: ...
    def compare_and_set(
        self, procedure: ProcedureVersion, expected_revision: int
    ) -> ProcedureVersion: ...
    def activate(
        self, procedure_id: str, expected_revision: int, approver: str, at: datetime
    ) -> ProcedureVersion: ...
    def find_versions(self, scope_id: MemoryScopeId, key: str) -> tuple[ProcedureVersion, ...]: ...
    def find_active(self, scope_id: MemoryScopeId, key: str) -> ProcedureVersion | None: ...
    def find_active_at(
        self, scope_id: MemoryScopeId, at: datetime, limit: int
    ) -> tuple[ProcedureVersion, ...]: ...


class InMemoryProceduralMemoryRepository:
    def __init__(self) -> None:
        self._items: dict[str, ProcedureVersion] = {}
        self._lock = RLock()

    def stage(self, draft: ProcedureVersion) -> ProcedureVersion:
        with self._lock:
            if draft.status != ProcedureStatus.DRAFT or draft.lifecycle_revision != 0:
                raise ValueError("only a new DRAFT procedure can be staged")
            if draft.id in self._items:
                raise MemoryConflictError("procedure identifier already exists")
            versions = self.find_versions(draft.scope_id, draft.procedure_key)
            if draft.version_number != len(versions) + 1:
                raise MemoryConflictError(
                    "procedure version sequence cannot skip or rewrite a prior version"
                )
            if versions and draft.predecessor_id != versions[-1].id:
                raise MemoryConflictError("procedure predecessor must be the previous version")
            if not versions and draft.predecessor_id is not None:
                raise MemoryConflictError("first procedure version cannot have a predecessor")
            self._items[draft.id] = draft
            return draft

    def find_by_id(self, procedure_id: str) -> ProcedureVersion | None:
        with self._lock:
            return self._items.get(procedure_id)

    def compare_and_set(
        self, procedure: ProcedureVersion, expected_revision: int
    ) -> ProcedureVersion:
        with self._lock:
            current = self._items.get(procedure.id)
            if current is None:
                raise MemoryNotFoundError(f"procedure version not found: {procedure.id}")
            if current.lifecycle_revision != expected_revision:
                raise MemoryVersionConflictError("procedure lifecycle revision is stale")
            if procedure.lifecycle_revision != expected_revision + 1:
                raise ValueError("procedure lifecycle transition must advance exactly one revision")
            self._items[procedure.id] = procedure
            return procedure

    def activate(
        self, procedure_id: str, expected_revision: int, approver: str, at: datetime
    ) -> ProcedureVersion:
        with self._lock:
            current = self._require(procedure_id)
            if current.lifecycle_revision != expected_revision:
                raise MemoryVersionConflictError("procedure lifecycle revision is stale")
            if current.status != ProcedureStatus.VALIDATED:
                raise RuntimeError("only validated procedures can be activated")
            old = self.find_active(current.scope_id, current.procedure_key)
            activated = current.activate(approver, at)
            # Commit both records atomically under the repository lock.
            if old is not None:
                self._items[old.id] = old.retire(at)
            self._items[current.id] = activated
            return activated

    def find_versions(self, scope_id: MemoryScopeId, key: str) -> tuple[ProcedureVersion, ...]:
        with self._lock:
            return tuple(
                sorted(
                    (
                        item
                        for item in self._items.values()
                        if item.scope_id == scope_id and item.procedure_key == key
                    ),
                    key=lambda item: item.version_number,
                )
            )

    def find_active(self, scope_id: MemoryScopeId, key: str) -> ProcedureVersion | None:
        with self._lock:
            return next(
                (
                    item
                    for item in self._items.values()
                    if item.scope_id == scope_id
                    and item.procedure_key == key
                    and item.status == ProcedureStatus.ACTIVE
                ),
                None,
            )

    def find_active_at(
        self, scope_id: MemoryScopeId, at: datetime, limit: int
    ) -> tuple[ProcedureVersion, ...]:
        require_aware(at, "at")
        if limit < 1:
            raise ValueError("procedure query limit must be positive")
        with self._lock:
            matches = [
                item
                for item in self._items.values()
                if item.scope_id == scope_id
                and item.activated_at is not None
                and item.activated_at <= at
                and (
                    item.status == ProcedureStatus.ACTIVE
                    or (
                        item.status == ProcedureStatus.RETIRED
                        and item.retired_at is not None
                        and at < item.retired_at
                    )
                )
            ]
            # A new version replaces the old version at its activation timestamp.
            # Historical queries therefore select the version active at that knowledge time.
            by_key: dict[str, ProcedureVersion] = {}
            for item in matches:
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

    def _require(self, procedure_id: str) -> ProcedureVersion:
        item = self._items.get(procedure_id)
        if item is None:
            raise MemoryNotFoundError(f"procedure version not found: {procedure_id}")
        return item


class ProceduralMemoryService:
    def __init__(self, repository: ProceduralMemoryRepository) -> None:
        self._repository = repository

    def stage(self, draft: ProcedureVersion) -> ProcedureVersion:
        return self._repository.stage(draft)

    def validate(
        self, procedure_id: str, expected_revision: int, reviewer: str, at: datetime
    ) -> ProcedureVersion:
        current = self.load(procedure_id)
        self._require_revision(current, expected_revision)
        return self._repository.compare_and_set(current.validate(reviewer, at), expected_revision)

    def activate(
        self, procedure_id: str, expected_revision: int, approver: str, at: datetime
    ) -> ProcedureVersion:
        return self._repository.activate(procedure_id, expected_revision, approver, at)

    def reject(
        self, procedure_id: str, expected_revision: int, reviewer: str, at: datetime
    ) -> ProcedureVersion:
        current = self.load(procedure_id)
        self._require_revision(current, expected_revision)
        return self._repository.compare_and_set(current.reject(reviewer, at), expected_revision)

    def load(self, procedure_id: str) -> ProcedureVersion:
        item = self._repository.find_by_id(procedure_id)
        if item is None:
            raise MemoryNotFoundError(f"procedure version not found: {procedure_id}")
        return item

    def versions(self, scope_id: MemoryScopeId, key: str) -> tuple[ProcedureVersion, ...]:
        return self._repository.find_versions(scope_id, key)

    def active(self, scope_id: MemoryScopeId, key: str) -> ProcedureVersion | None:
        return self._repository.find_active(scope_id, key)

    def _require_revision(self, procedure: ProcedureVersion, expected: int) -> None:
        if procedure.lifecycle_revision != expected:
            raise MemoryVersionConflictError("procedure lifecycle revision is stale")
