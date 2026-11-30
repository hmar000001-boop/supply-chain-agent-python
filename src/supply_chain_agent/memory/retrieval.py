"""Deterministic exact retrieval across CoALA stores; activation scoring belongs to B1."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .common import EntityReference, MemoryNotFoundError, MemoryScopeId, require_aware
from .episodic import Episode, EpisodeQuery, EpisodeRepository
from .procedural import ProceduralMemoryRepository, ProcedureVersion
from .semantic import SemanticFact, SemanticFactQuery, SemanticFactRepository
from .working import WorkingMemoryRepository, WorkingMemorySnapshot


@dataclass(frozen=True, slots=True)
class MemoryRetrievalQuery:
    scope_id: MemoryScopeId
    entity: EntityReference | None
    semantic_predicate: str | None
    working_memory_id: str | None
    valid_at: datetime
    known_at: datetime
    limit_per_type: int = 100

    def __post_init__(self) -> None:
        require_aware(self.valid_at, "valid_at")
        require_aware(self.known_at, "known_at")
        if self.semantic_predicate is not None and not self.semantic_predicate.strip():
            raise ValueError("semantic predicate cannot be blank")
        if not 1 <= self.limit_per_type <= 500:
            raise ValueError("limit_per_type must be in [1,500]")


@dataclass(frozen=True, slots=True)
class MemoryRetrievalResult:
    working_memory: WorkingMemorySnapshot | None
    verified_episodes: tuple[Episode, ...]
    active_semantic_facts: tuple[SemanticFact, ...]
    active_procedures: tuple[ProcedureVersion, ...]


class MemoryRetrievalService:
    def __init__(
        self,
        working: WorkingMemoryRepository,
        episodic: EpisodeRepository,
        semantic: SemanticFactRepository,
        procedural: ProceduralMemoryRepository,
    ) -> None:
        self._working = working
        self._episodic = episodic
        self._semantic = semantic
        self._procedural = procedural

    def retrieve(self, query: MemoryRetrievalQuery) -> MemoryRetrievalResult:
        working: WorkingMemorySnapshot | None = None
        if query.working_memory_id is not None:
            working = self._working.find_by_id(query.working_memory_id)
            if working is None:
                raise MemoryNotFoundError(f"working memory not found: {query.working_memory_id}")
            if working.scope_id != query.scope_id:
                raise PermissionError("working-memory scope does not match retrieval scope")
            if working.expires_at <= query.known_at:
                raise MemoryNotFoundError("working memory has expired at requested knowledge time")
        episodes = self._episodic.find_verified(
            EpisodeQuery(
                query.scope_id,
                query.entity,
                query.known_at,
                query.limit_per_type,
            )
        )
        facts: tuple[SemanticFact, ...] = ()
        if query.entity is not None:
            facts = self._semantic.find_active(
                SemanticFactQuery(
                    query.scope_id,
                    query.entity,
                    query.semantic_predicate,
                    query.valid_at,
                    query.known_at,
                    query.limit_per_type,
                )
            )
        procedures = self._procedural.find_active_at(
            query.scope_id,
            query.known_at,
            query.limit_per_type,
        )
        return MemoryRetrievalResult(working, episodes, facts, procedures)
