"""Explicit memory retention; each store has a distinct purge eligibility rule."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from .common import require_aware
from .episodic import EpisodeRepository
from .semantic import SemanticFactRepository
from .working import WorkingMemoryRepository


@dataclass(frozen=True, slots=True)
class MemoryRetentionPolicy:
    working_memory_ttl: timedelta
    unverified_episode_ttl: timedelta
    superseded_fact_ttl: timedelta

    def __post_init__(self) -> None:
        for name in ("working_memory_ttl", "unverified_episode_ttl", "superseded_fact_ttl"):
            if getattr(self, name) <= timedelta(0):
                raise ValueError(f"{name} must be positive")


@dataclass(frozen=True, slots=True)
class MemoryMaintenanceResult:
    working_memory_deleted: int
    unverified_episodes_deleted: int
    superseded_facts_deleted: int

    @property
    def total_deleted(self) -> int:
        return (
            self.working_memory_deleted
            + self.unverified_episodes_deleted
            + self.superseded_facts_deleted
        )


class MemoryMaintenanceService:
    def __init__(
        self,
        working: WorkingMemoryRepository,
        episodic: EpisodeRepository,
        semantic: SemanticFactRepository,
        policy: MemoryRetentionPolicy,
    ) -> None:
        self._working = working
        self._episodic = episodic
        self._semantic = semantic
        self._policy = policy

    def purge_expired(self, at: datetime) -> MemoryMaintenanceResult:
        require_aware(at, "at")
        return MemoryMaintenanceResult(
            self._working.delete_expired(at),
            self._episodic.delete_expired_unverified(at),
            self._semantic.delete_superseded_before(
                at,
                at - self._policy.superseded_fact_ttl,
            ),
        )
