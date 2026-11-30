"""Semantic memory with provenance, admission controls and bitemporal retrieval."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from threading import RLock
from typing import Protocol
from uuid import uuid4

from .common import (
    EntityReference,
    EvidenceReference,
    MemoryConflictError,
    MemoryNotFoundError,
    MemoryScopeId,
    MemoryVersionConflictError,
    Provenance,
    ProvenanceSource,
    require_aware,
    require_text,
)


class FactStatus(StrEnum):
    PROPOSED = "PROPOSED"
    ACTIVE = "ACTIVE"
    REJECTED = "REJECTED"
    SUPERSEDED = "SUPERSEDED"


@dataclass(frozen=True, slots=True)
class SemanticFact:
    id: str
    scope_id: MemoryScopeId
    entity: EntityReference
    predicate: str
    value: str
    valid_from: datetime
    valid_to: datetime | None
    provenance: Provenance
    recorded_at: datetime
    status: FactStatus = FactStatus.PROPOSED
    revision: int = 0
    activated_at: datetime | None = None
    activated_by: str | None = None
    activation_evidence: EvidenceReference | None = None
    rejected_at: datetime | None = None
    rejected_by: str | None = None
    rejection_evidence: EvidenceReference | None = None
    superseded_at: datetime | None = None
    supersedes_id: str | None = None

    @property
    def provenance_evidence(self) -> EvidenceReference:
        return EvidenceReference("provenance", self.provenance.source_id)

    def __post_init__(self) -> None:
        object.__setattr__(self, "id", require_text(self.id, "fact id"))
        object.__setattr__(self, "predicate", require_text(self.predicate, "predicate"))
        object.__setattr__(self, "value", require_text(self.value, "value"))
        require_aware(self.valid_from, "valid_from")
        require_aware(self.recorded_at, "recorded_at")
        if self.valid_to is not None:
            require_aware(self.valid_to, "valid_to")
            if self.valid_to <= self.valid_from:
                raise ValueError("valid_to must be later than valid_from")
        if self.recorded_at != self.provenance.recorded_at:
            raise ValueError("fact recorded_at must match provenance recorded_at")
        if self.revision < 0:
            raise ValueError("fact revision cannot be negative")
        for name in ("activated_at", "rejected_at", "superseded_at"):
            value = getattr(self, name)
            if value is not None:
                require_aware(value, name)
        for name in ("activated_by", "rejected_by", "supersedes_id"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, require_text(value, name))
        if self.supersedes_id == self.id:
            raise ValueError("semantic fact cannot supersede itself")
        has_activation = any((self.activated_at, self.activated_by, self.activation_evidence))
        has_rejection = any((self.rejected_at, self.rejected_by, self.rejection_evidence))
        has_supersession = self.superseded_at is not None
        if self.status == FactStatus.PROPOSED and (
            has_activation or has_rejection or has_supersession or self.supersedes_id
        ):
            raise ValueError("proposed fact cannot contain lifecycle decision metadata")
        if self.status == FactStatus.ACTIVE:
            if (
                self.activated_at is None
                or self.activated_by is None
                or self.activation_evidence is None
            ):
                raise ValueError("active fact requires activation time, actor and evidence")
            if self.activated_at < self.recorded_at or has_rejection or has_supersession:
                raise ValueError("active fact has inconsistent lifecycle metadata")
        if self.status == FactStatus.REJECTED:
            if (
                self.rejected_at is None
                or self.rejected_by is None
                or self.rejection_evidence is None
            ):
                raise ValueError("rejected fact requires review time, actor and evidence")
            if (
                self.rejected_at < self.recorded_at
                or has_activation
                or has_supersession
                or self.supersedes_id
            ):
                raise ValueError("rejected fact has inconsistent lifecycle metadata")
        if self.status == FactStatus.SUPERSEDED:
            if (
                self.activated_at is None
                or self.activated_by is None
                or self.activation_evidence is None
            ):
                raise ValueError("superseded fact requires activation metadata")
            if self.superseded_at is None or self.superseded_at < self.activated_at:
                raise ValueError("superseded fact requires a supersession time after activation")
            if has_rejection or self.activated_at < self.recorded_at:
                raise ValueError("superseded fact has inconsistent lifecycle metadata")

    @classmethod
    def proposed(
        cls,
        scope_id: MemoryScopeId,
        entity: EntityReference,
        predicate: str,
        value: str,
        valid_from: datetime,
        valid_to: datetime | None,
        provenance: Provenance,
    ) -> SemanticFact:
        return cls(
            str(uuid4()),
            scope_id,
            entity,
            predicate,
            value,
            valid_from,
            valid_to,
            provenance,
            provenance.recorded_at,
        )


@dataclass(frozen=True, slots=True)
class SemanticFactQuery:
    scope_id: MemoryScopeId
    entity: EntityReference
    predicate: str | None
    valid_at: datetime
    known_at: datetime
    limit: int = 100

    def __post_init__(self) -> None:
        require_aware(self.valid_at, "valid_at")
        require_aware(self.known_at, "known_at")
        if self.predicate is not None:
            object.__setattr__(self, "predicate", require_text(self.predicate, "predicate"))
        if not 1 <= self.limit <= 500:
            raise ValueError("semantic query limit must be in [1,500]")


class SemanticFactRepository(Protocol):
    def find_by_id(self, fact_id: str) -> SemanticFact | None: ...
    def insert(self, fact: SemanticFact) -> SemanticFact: ...
    def compare_and_set(self, fact: SemanticFact, expected_revision: int) -> SemanticFact: ...
    def revise_timeline(
        self,
        old_fact: SemanticFact,
        expected_revision: int,
        segments: tuple[SemanticFact, ...],
        reviewer: str,
        review_evidence: EvidenceReference,
        at: datetime,
    ) -> tuple[SemanticFact, ...]: ...
    def find_active(self, query: SemanticFactQuery) -> tuple[SemanticFact, ...]: ...
    def delete_superseded_before(self, at: datetime, cutoff: datetime) -> int: ...


class InMemorySemanticFactRepository:
    """Thread-safe test adapter. Production PostgreSQL adapter is a later milestone."""

    def __init__(self) -> None:
        self._items: dict[str, SemanticFact] = {}
        self._lock = RLock()

    def find_by_id(self, fact_id: str) -> SemanticFact | None:
        with self._lock:
            return self._items.get(fact_id)

    def insert(self, fact: SemanticFact) -> SemanticFact:
        with self._lock:
            if fact.id in self._items:
                raise MemoryConflictError("semantic fact identifier already exists")
            if fact.status != FactStatus.PROPOSED or fact.revision != 0:
                raise ValueError("only a new proposed semantic fact can be inserted")
            self._items[fact.id] = fact
            return fact

    def compare_and_set(self, fact: SemanticFact, expected_revision: int) -> SemanticFact:
        with self._lock:
            current = self._items.get(fact.id)
            if current is None:
                raise MemoryNotFoundError(f"semantic fact not found: {fact.id}")
            if current.revision != expected_revision:
                raise MemoryVersionConflictError(
                    f"semantic fact revision is {current.revision}, expected {expected_revision}"
                )
            if fact.revision != expected_revision + 1:
                raise ValueError("semantic fact lifecycle update must advance one revision")
            self._ensure_no_active_overlap(fact, replacing_id=fact.id)
            self._items[fact.id] = fact
            return fact

    def revise_timeline(
        self,
        old_fact: SemanticFact,
        expected_revision: int,
        segments: tuple[SemanticFact, ...],
        reviewer: str,
        review_evidence: EvidenceReference,
        at: datetime,
    ) -> tuple[SemanticFact, ...]:
        with self._lock:
            current = self._items.get(old_fact.id)
            if current is None:
                raise MemoryNotFoundError(f"semantic fact not found: {old_fact.id}")
            if current.revision != expected_revision:
                raise MemoryVersionConflictError(
                    "semantic fact changed before timeline replacement"
                )
            segment_ids = [segment.id for segment in segments]
            if len(segment_ids) != len(set(segment_ids)):
                raise MemoryConflictError("timeline replacement repeats a fact identifier")
            for segment in segments:
                staged = self._items.get(segment.id)
                if staged is None:
                    raise MemoryNotFoundError(f"proposed timeline segment not found: {segment.id}")
                if staged.revision != segment.revision or staged.status != FactStatus.PROPOSED:
                    raise MemoryVersionConflictError(
                        f"timeline segment changed before activation: {segment.id}"
                    )
                proposed_active = replace(
                    segment,
                    status=FactStatus.ACTIVE,
                    revision=segment.revision + 1,
                    activated_at=at,
                    activated_by=reviewer,
                    activation_evidence=review_evidence,
                    supersedes_id=old_fact.id,
                )
                self._ensure_no_active_overlap(proposed_active, replacing_id=old_fact.id)
            superseded = replace(
                current,
                status=FactStatus.SUPERSEDED,
                revision=current.revision + 1,
                superseded_at=at,
            )
            # All state changes occur while holding one lock: no reader can observe a half timeline.
            self._items[current.id] = superseded
            activated: list[SemanticFact] = []
            for segment in segments:
                active = replace(
                    segment,
                    status=FactStatus.ACTIVE,
                    revision=segment.revision + 1,
                    activated_at=at,
                    activated_by=reviewer,
                    activation_evidence=review_evidence,
                    supersedes_id=old_fact.id,
                )
                self._items[active.id] = active
                activated.append(active)
            return tuple(activated)

    def find_active(self, query: SemanticFactQuery) -> tuple[SemanticFact, ...]:
        with self._lock:
            matches = [
                fact
                for fact in self._items.values()
                if fact.scope_id == query.scope_id
                and fact.entity == query.entity
                and (query.predicate is None or fact.predicate == query.predicate)
                and (
                    fact.status == FactStatus.ACTIVE
                    or (
                        fact.status == FactStatus.SUPERSEDED
                        and fact.superseded_at is not None
                        and query.known_at < fact.superseded_at
                    )
                )
                and fact.activated_at is not None
                and fact.activated_at <= query.known_at
                and fact.valid_from <= query.valid_at
                and (fact.valid_to is None or query.valid_at < fact.valid_to)
            ]
            matches.sort(
                key=lambda fact: (fact.valid_from, fact.activated_at, fact.id), reverse=True
            )
            return tuple(matches[: query.limit])

    def delete_superseded_before(self, at: datetime, cutoff: datetime) -> int:
        require_aware(at, "at")
        require_aware(cutoff, "cutoff")
        with self._lock:
            doomed = [
                key
                for key, item in self._items.items()
                if item.status == FactStatus.SUPERSEDED
                and item.superseded_at is not None
                and item.superseded_at <= cutoff
                and item.recorded_at <= at
            ]
            for key in doomed:
                del self._items[key]
            return len(doomed)

    def _ensure_no_active_overlap(
        self, candidate: SemanticFact, replacing_id: str | None = None
    ) -> None:
        if candidate.status != FactStatus.ACTIVE:
            return
        for existing in self._items.values():
            if existing.id == replacing_id or existing.status != FactStatus.ACTIVE:
                continue
            if (existing.scope_id, existing.entity, existing.predicate) != (
                candidate.scope_id,
                candidate.entity,
                candidate.predicate,
            ):
                continue
            starts_before_end = (
                candidate.valid_to is None or existing.valid_from < candidate.valid_to
            )
            ends_after_start = existing.valid_to is None or candidate.valid_from < existing.valid_to
            if starts_before_end and ends_after_start:
                raise MemoryConflictError(
                    "overlapping active semantic facts require explicit timeline revision"
                )


class SemanticMemoryService:
    def __init__(self, repository: SemanticFactRepository) -> None:
        self._repository = repository

    def propose(self, fact: SemanticFact) -> SemanticFact:
        return self._repository.insert(fact)

    def load(self, fact_id: str) -> SemanticFact:
        fact = self._repository.find_by_id(fact_id)
        if fact is None:
            raise MemoryNotFoundError(f"semantic fact not found: {fact_id}")
        return fact

    def activate_trusted(
        self,
        fact_id: str,
        expected_revision: int,
        actor: str,
        at: datetime,
    ) -> SemanticFact:
        current = self.load(fact_id)
        self._require_revision(current, expected_revision)
        require_aware(at, "at")
        if at < current.recorded_at:
            raise ValueError("activation cannot precede fact recording")
        if current.status != FactStatus.PROPOSED:
            raise RuntimeError("only proposed semantic facts can be activated")
        if current.provenance.source in (
            ProvenanceSource.MODEL_DERIVED,
            ProvenanceSource.UNVERIFIED_DOCUMENT,
        ):
            raise PermissionError("model-derived or unverified-document facts require human review")
        evidence = current.provenance_evidence
        updated = replace(
            current,
            status=FactStatus.ACTIVE,
            revision=current.revision + 1,
            activated_at=at,
            activated_by=require_text(actor, "actor"),
            activation_evidence=evidence,
        )
        return self._repository.compare_and_set(updated, expected_revision)

    def approve_and_activate(
        self,
        fact_id: str,
        expected_revision: int,
        reviewer: str,
        review_evidence: EvidenceReference,
        at: datetime,
    ) -> SemanticFact:
        current = self.load(fact_id)
        self._require_revision(current, expected_revision)
        require_aware(at, "at")
        if at < current.recorded_at:
            raise ValueError("activation cannot precede fact recording")
        if current.status != FactStatus.PROPOSED:
            raise RuntimeError("only proposed semantic facts can be approved")
        if review_evidence is None:
            raise ValueError("review evidence is required")
        updated = replace(
            current,
            status=FactStatus.ACTIVE,
            revision=current.revision + 1,
            activated_at=at,
            activated_by=require_text(reviewer, "reviewer"),
            activation_evidence=review_evidence,
        )
        return self._repository.compare_and_set(updated, expected_revision)

    def reject(
        self,
        fact_id: str,
        expected_revision: int,
        reviewer: str,
        review_evidence: EvidenceReference,
        at: datetime,
    ) -> SemanticFact:
        current = self.load(fact_id)
        self._require_revision(current, expected_revision)
        require_aware(at, "at")
        if at < current.recorded_at:
            raise ValueError("rejection cannot precede fact recording")
        if current.status != FactStatus.PROPOSED:
            raise RuntimeError("only proposed semantic facts can be rejected")
        if review_evidence is None:
            raise ValueError("review evidence is required")
        updated = replace(
            current,
            status=FactStatus.REJECTED,
            revision=current.revision + 1,
            rejected_at=at,
            rejected_by=require_text(reviewer, "reviewer"),
            rejection_evidence=review_evidence,
        )
        return self._repository.compare_and_set(updated, expected_revision)

    def replace_active(
        self,
        old_fact_id: str,
        expected_old_revision: int,
        new_fact_id: str,
        expected_new_revision: int,
        reviewer: str,
        review_evidence: EvidenceReference,
        at: datetime,
    ) -> SemanticFact:
        old = self.load(old_fact_id)
        new = self.load(new_fact_id)
        self._require_revision(old, expected_old_revision)
        self._require_revision(new, expected_new_revision)
        if old.status != FactStatus.ACTIVE or new.status != FactStatus.PROPOSED:
            raise RuntimeError("replacement requires an active old fact and a proposed new fact")
        if (old.scope_id, old.entity, old.predicate) != (new.scope_id, new.entity, new.predicate):
            raise ValueError("replacement fact must have the same scope, entity and predicate")
        if (old.valid_from, old.valid_to) != (new.valid_from, new.valid_to):
            raise ValueError(
                (
                    "partial validity replacement is not atomic; use revise_timeline "
                    "with complete segments"
                )
            )
        return self.revise_timeline(
            old_fact_id,
            expected_old_revision,
            (new_fact_id,),
            (expected_new_revision,),
            reviewer,
            review_evidence,
            at,
        )[0]

    def revise_timeline(
        self,
        old_fact_id: str,
        expected_old_revision: int,
        segment_ids: Sequence[str],
        expected_segment_revisions: Sequence[int],
        reviewer: str,
        review_evidence: EvidenceReference,
        at: datetime,
    ) -> tuple[SemanticFact, ...]:
        old = self.load(old_fact_id)
        self._require_revision(old, expected_old_revision)
        if old.status != FactStatus.ACTIVE:
            raise RuntimeError("timeline revision requires an active source fact")
        if not review_evidence:
            raise ValueError("review evidence is required")
        if len(segment_ids) != len(expected_segment_revisions) or not segment_ids:
            raise ValueError(
                "timeline segments and expected revisions must be non-empty and aligned"
            )
        segments = tuple(self.load(segment_id) for segment_id in segment_ids)
        for segment, expected in zip(segments, expected_segment_revisions, strict=True):
            self._require_revision(segment, expected)
            if at < segment.recorded_at:
                raise ValueError("timeline revision cannot precede a segment's recording time")
            if segment.status != FactStatus.PROPOSED:
                raise RuntimeError("every timeline segment must be proposed")
            if (segment.scope_id, segment.entity, segment.predicate) != (
                old.scope_id,
                old.entity,
                old.predicate,
            ):
                raise ValueError("timeline segment scope/entity/predicate differs from source fact")
        ordered = tuple(sorted(segments, key=lambda item: item.valid_from))
        if ordered[0].valid_from != old.valid_from or ordered[-1].valid_to != old.valid_to:
            raise ValueError("timeline segments must cover the complete original validity interval")
        for previous, following in zip(ordered, ordered[1:], strict=False):
            if previous.valid_to != following.valid_from:
                raise ValueError("timeline segments must be contiguous and non-overlapping")
        reviewer = require_text(reviewer, "reviewer")
        require_aware(at, "at")
        if at < old.recorded_at:
            raise ValueError("timeline revision cannot precede source fact recording")
        return self._repository.revise_timeline(
            old, expected_old_revision, ordered, reviewer, review_evidence, at
        )

    def retrieve_current(self, query: SemanticFactQuery) -> tuple[SemanticFact, ...]:
        return self._repository.find_active(query)

    def _require_revision(self, fact: SemanticFact, expected: int) -> None:
        if fact.revision != expected:
            raise MemoryVersionConflictError(
                f"semantic fact revision is {fact.revision}, expected {expected}"
            )
