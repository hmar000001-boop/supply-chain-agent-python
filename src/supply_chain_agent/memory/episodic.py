"""Episodic memory: append-only experience records with explicit human verification."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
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
    require_aware,
    require_text,
    unique_preserving_order,
)


class EpisodeStatus(StrEnum):
    RECORDED = "RECORDED"
    VERIFIED = "VERIFIED"
    REJECTED = "REJECTED"
    SUPERSEDED = "SUPERSEDED"


class EpisodeOutcome(StrEnum):
    SUCCESS = "SUCCESS"
    PARTIAL_SUCCESS = "PARTIAL_SUCCESS"
    FAILURE = "FAILURE"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class EpisodeEvent:
    event_type: str
    description: str
    occurred_at: datetime
    evidence: tuple[EvidenceReference, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "event_type", require_text(self.event_type, "event_type"))
        object.__setattr__(self, "description", require_text(self.description, "description"))
        require_aware(self.occurred_at, "occurred_at")
        object.__setattr__(self, "evidence", unique_preserving_order(self.evidence))


@dataclass(frozen=True, slots=True)
class Episode:
    id: str
    scope_id: MemoryScopeId
    title: str
    summary: str
    outcome: EpisodeOutcome
    started_at: datetime
    completed_at: datetime
    recorded_at: datetime
    entities: tuple[EntityReference, ...]
    events: tuple[EpisodeEvent, ...]
    evidence: tuple[EvidenceReference, ...]
    provenance: Provenance
    status: EpisodeStatus = EpisodeStatus.RECORDED
    version: int = 0
    retention_until: datetime | None = None
    verified_at: datetime | None = None
    reviewed_by: str | None = None
    review_evidence: EvidenceReference | None = None
    rejected_at: datetime | None = None
    superseded_at: datetime | None = None
    idempotency_key: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "id", require_text(self.id, "episode id"))
        object.__setattr__(self, "title", require_text(self.title, "title"))
        object.__setattr__(self, "summary", require_text(self.summary, "summary"))
        for field_name in ("started_at", "completed_at", "recorded_at"):
            require_aware(getattr(self, field_name), field_name)
        if self.completed_at < self.started_at:
            raise ValueError("episode completion precedes start")
        if self.recorded_at < self.completed_at:
            raise ValueError("episode cannot be recorded before completion")
        if self.version < 0:
            raise ValueError("episode version cannot be negative")
        if self.retention_until is not None:
            require_aware(self.retention_until, "retention_until")
        if self.provenance.recorded_at != self.recorded_at:
            raise ValueError("episode recorded_at must match provenance recorded_at")
        if self.reviewed_by is not None:
            object.__setattr__(self, "reviewed_by", require_text(self.reviewed_by, "reviewed_by"))
        if self.idempotency_key is not None:
            object.__setattr__(
                self, "idempotency_key", require_text(self.idempotency_key, "idempotency_key")
            )
        if self.verified_at is not None:
            require_aware(self.verified_at, "verified_at")
        if self.rejected_at is not None:
            require_aware(self.rejected_at, "rejected_at")
        if self.superseded_at is not None:
            require_aware(self.superseded_at, "superseded_at")
        for event in self.events:
            if not self.started_at <= event.occurred_at <= self.completed_at:
                raise ValueError("episode event lies outside the episode time interval")
        object.__setattr__(self, "entities", unique_preserving_order(self.entities))
        object.__setattr__(self, "events", tuple(self.events))
        all_evidence = list(self.evidence)
        for event in self.events:
            all_evidence.extend(event.evidence)
        object.__setattr__(self, "evidence", unique_preserving_order(all_evidence))
        has_review = (
            self.reviewed_by is not None
            or self.verified_at is not None
            or self.rejected_at is not None
        )
        if self.status == EpisodeStatus.RECORDED:
            if has_review or self.review_evidence is not None or self.superseded_at is not None:
                raise ValueError("recorded episode cannot contain review or supersession metadata")
            if self.retention_until is None:
                raise ValueError("recorded episode requires an unverified-retention deadline")
        elif self.status in (
            EpisodeStatus.VERIFIED,
            EpisodeStatus.REJECTED,
            EpisodeStatus.SUPERSEDED,
        ):
            if self.reviewed_by is None or self.review_evidence is None:
                raise ValueError("reviewed episode requires reviewer and review evidence")
            review_at = (
                self.verified_at
                if self.status in (EpisodeStatus.VERIFIED, EpisodeStatus.SUPERSEDED)
                else self.rejected_at
            )
            if review_at is None or review_at < self.recorded_at:
                raise ValueError("episode review requires a time on or after recording")
            if self.retention_until is not None:
                raise ValueError("reviewed episode is not subject to unverified retention")
            if self.status == EpisodeStatus.VERIFIED and (
                self.rejected_at is not None or self.superseded_at is not None
            ):
                raise ValueError(
                    "verified episode cannot contain rejection or supersession metadata"
                )
            if self.status == EpisodeStatus.REJECTED and (
                self.verified_at is not None or self.superseded_at is not None
            ):
                raise ValueError(
                    "rejected episode cannot contain verification or supersession metadata"
                )
            if self.status == EpisodeStatus.SUPERSEDED:
                if (
                    self.verified_at is None
                    or self.rejected_at is not None
                    or self.superseded_at is None
                ):
                    raise ValueError("superseded episode must preserve verification metadata")
                if self.superseded_at < self.verified_at:
                    raise ValueError("episode supersession cannot precede verification")


@dataclass(frozen=True, slots=True)
class EpisodeQuery:
    scope_id: MemoryScopeId
    entity: EntityReference | None
    known_at: datetime
    limit: int = 100

    def __post_init__(self) -> None:
        require_aware(self.known_at, "known_at")
        if not 1 <= self.limit <= 500:
            raise ValueError("episode query limit must be in [1,500]")


class EpisodeRepository(Protocol):
    def find_by_id(self, episode_id: str) -> Episode | None: ...
    def insert(self, episode: Episode) -> Episode: ...
    def compare_and_set(self, episode: Episode, expected_version: int) -> Episode: ...
    def find_verified(self, query: EpisodeQuery) -> tuple[Episode, ...]: ...
    def delete_expired_unverified(self, at: datetime) -> int: ...


class InMemoryEpisodeRepository:
    def __init__(self) -> None:
        self._items: dict[str, Episode] = {}
        self._idempotency: dict[tuple[str, str], tuple[str, str]] = {}
        self._lock = RLock()

    def find_by_id(self, episode_id: str) -> Episode | None:
        with self._lock:
            return self._items.get(episode_id)

    def insert(self, episode: Episode) -> Episode:
        with self._lock:
            if episode.id in self._items:
                raise MemoryConflictError("episode identifier already exists")
            if episode.idempotency_key:
                key = (episode.scope_id.value, episode.idempotency_key)
                fingerprint = _episode_fingerprint(episode)
                existing = self._idempotency.get(key)
                if existing and existing[1] != fingerprint:
                    raise MemoryConflictError(
                        "episode idempotency key was reused for different content"
                    )
                if existing:
                    return self._items[existing[0]]
                self._idempotency[key] = (episode.id, fingerprint)
            self._items[episode.id] = episode
            return episode

    def compare_and_set(self, episode: Episode, expected_version: int) -> Episode:
        with self._lock:
            current = self._items.get(episode.id)
            if current is None:
                raise MemoryNotFoundError(f"episode not found: {episode.id}")
            if current.version != expected_version:
                raise MemoryVersionConflictError(
                    f"episode version is {current.version}, expected {expected_version}"
                )
            if episode.version != expected_version + 1:
                raise ValueError("episode lifecycle update must advance exactly one version")
            self._items[episode.id] = episode
            return episode

    def find_verified(self, query: EpisodeQuery) -> tuple[Episode, ...]:
        with self._lock:
            matches = []
            for episode in self._items.values():
                if episode.scope_id != query.scope_id:
                    continue
                if query.entity is not None and query.entity not in episode.entities:
                    continue
                trusted_at_query = (
                    episode.status == EpisodeStatus.VERIFIED and episode.verified_at is not None
                )
                historical_before_supersession = (
                    episode.status == EpisodeStatus.SUPERSEDED
                    and episode.verified_at is not None
                    and episode.superseded_at is not None
                    and query.known_at < episode.superseded_at
                )
                if not (trusted_at_query or historical_before_supersession):
                    continue
                if episode.verified_at and episode.verified_at <= query.known_at:
                    matches.append(episode)
            return tuple(
                sorted(matches, key=lambda item: (item.completed_at, item.id), reverse=True)[
                    : query.limit
                ]
            )

    def delete_expired_unverified(self, at: datetime) -> int:
        require_aware(at, "at")
        with self._lock:
            doomed = [
                key
                for key, item in self._items.items()
                if item.status == EpisodeStatus.RECORDED
                and item.retention_until is not None
                and item.retention_until <= at
            ]
            for key in doomed:
                del self._items[key]
            return len(doomed)

    def all(self) -> tuple[Episode, ...]:
        with self._lock:
            return tuple(self._items.values())


class EpisodicMemoryService:
    def __init__(self, repository: EpisodeRepository, retention: timedelta) -> None:
        if retention <= timedelta(0):
            raise ValueError("episodic retention must be positive")
        self._repository = repository
        self._retention = retention

    def record(
        self,
        scope_id: MemoryScopeId,
        title: str,
        summary: str,
        outcome: EpisodeOutcome,
        started_at: datetime,
        completed_at: datetime,
        recorded_at: datetime,
        entities: Sequence[EntityReference],
        events: Sequence[EpisodeEvent],
        evidence: Sequence[EvidenceReference],
        provenance: Provenance,
        idempotency_key: str | None = None,
    ) -> Episode:
        if (
            provenance.is_model_derived
            and not evidence
            and not any(event.evidence for event in events)
        ):
            raise ValueError("model-derived episode requires explicit evidence")
        if provenance.recorded_at != recorded_at:
            raise ValueError("episode recorded_at must match provenance recorded_at")
        item = Episode(
            id=str(uuid4()),
            scope_id=scope_id,
            title=title,
            summary=summary,
            outcome=outcome,
            started_at=started_at,
            completed_at=completed_at,
            recorded_at=recorded_at,
            entities=tuple(entities),
            events=tuple(events),
            evidence=tuple(evidence),
            provenance=provenance,
            retention_until=recorded_at + self._retention,
            idempotency_key=idempotency_key,
        )
        return self._repository.insert(item)

    def record_idempotent(self, *args, idempotency_key: str, **kwargs) -> Episode:
        if not idempotency_key or not idempotency_key.strip():
            raise ValueError("idempotency_key cannot be blank")
        return self.record(*args, idempotency_key=idempotency_key, **kwargs)

    def load(self, episode_id: str) -> Episode:
        item = self._repository.find_by_id(episode_id)
        if item is None:
            raise MemoryNotFoundError(f"episode not found: {episode_id}")
        return item

    def verify(
        self,
        episode_id: str,
        expected_version: int,
        reviewer: str,
        review_evidence: EvidenceReference,
        at: datetime,
    ) -> Episode:
        reviewer = require_text(reviewer, "reviewer")
        if review_evidence is None:
            raise ValueError("review evidence is required")
        current = self.load(episode_id)
        self._require_version(current, expected_version)
        if current.status != EpisodeStatus.RECORDED:
            raise RuntimeError("only recorded episodes can be verified")
        require_aware(at, "at")
        if at < current.recorded_at:
            raise ValueError("verification cannot precede recording")
        updated = replace(
            current,
            status=EpisodeStatus.VERIFIED,
            version=current.version + 1,
            retention_until=None,
            verified_at=at,
            reviewed_by=reviewer,
            review_evidence=review_evidence,
            evidence=unique_preserving_order((*current.evidence, review_evidence)),
        )
        return self._repository.compare_and_set(updated, expected_version)

    def reject(
        self,
        episode_id: str,
        expected_version: int,
        reviewer: str,
        review_evidence: EvidenceReference,
        at: datetime,
    ) -> Episode:
        reviewer = require_text(reviewer, "reviewer")
        if review_evidence is None:
            raise ValueError("review evidence is required")
        current = self.load(episode_id)
        self._require_version(current, expected_version)
        if current.status != EpisodeStatus.RECORDED:
            raise RuntimeError("only recorded episodes can be rejected")
        require_aware(at, "at")
        if at < current.recorded_at:
            raise ValueError("rejection cannot precede recording")
        updated = replace(
            current,
            status=EpisodeStatus.REJECTED,
            version=current.version + 1,
            retention_until=None,
            rejected_at=at,
            reviewed_by=reviewer,
            review_evidence=review_evidence,
        )
        return self._repository.compare_and_set(updated, expected_version)

    def supersede(self, episode_id: str, expected_version: int, at: datetime) -> Episode:
        current = self.load(episode_id)
        self._require_version(current, expected_version)
        if current.status != EpisodeStatus.VERIFIED:
            raise RuntimeError("only verified episodes can be superseded")
        require_aware(at, "at")
        if current.verified_at and at < current.verified_at:
            raise ValueError("supersession cannot precede verification")
        updated = replace(
            current,
            status=EpisodeStatus.SUPERSEDED,
            version=current.version + 1,
            retention_until=None,
            superseded_at=at,
        )
        return self._repository.compare_and_set(updated, expected_version)

    def retrieve_verified(self, query: EpisodeQuery) -> tuple[Episode, ...]:
        return self._repository.find_verified(query)

    def _require_version(self, item: Episode, expected_version: int) -> None:
        if item.version != expected_version:
            raise MemoryVersionConflictError(
                f"episode version is {item.version}, expected {expected_version}"
            )


def _episode_fingerprint(episode: Episode) -> str:
    """Return a canonical SHA-256 digest for the episode content at record time.

    PostgreSQL stores this digest on initial insertion as the idempotency identity.
    Repository lifecycle updates preserve that stored digest rather than recomputing
    it from the later review-enriched episode payload.
    """
    canonical_content = {
        "scopeId": episode.scope_id.value,
        "title": episode.title,
        "summary": episode.summary,
        "outcome": episode.outcome.value,
        "startedAt": episode.started_at.isoformat(),
        "completedAt": episode.completed_at.isoformat(),
        "entities": [[item.entity_type, item.entity_id] for item in episode.entities],
        "events": [
            {
                "eventType": event.event_type,
                "description": event.description,
                "occurredAt": event.occurred_at.isoformat(),
                "evidence": [[item.evidence_type, item.evidence_id] for item in event.evidence],
            }
            for event in episode.events
        ],
        "evidence": [[item.evidence_type, item.evidence_id] for item in episode.evidence],
        "provenance": {
            "source": episode.provenance.source.value,
            "sourceId": episode.provenance.source_id,
            "observedAt": episode.provenance.observed_at.isoformat(),
            "recordedAt": episode.provenance.recorded_at.isoformat(),
            "sourceVersion": episode.provenance.source_version,
        },
    }
    canonical_json = json.dumps(
        canonical_content,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()
