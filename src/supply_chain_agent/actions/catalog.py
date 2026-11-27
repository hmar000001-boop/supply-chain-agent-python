"""Framework-neutral composition for the CoALA memory action surface."""

from __future__ import annotations

from ..memory.common import MemoryScopeId
from ..memory.episodic import EpisodicMemoryService
from ..memory.procedural import ProceduralMemoryService
from ..memory.retrieval import MemoryRetrievalService
from ..memory.semantic import SemanticMemoryService
from ..memory.working import WorkingMemoryService
from .dispatcher import ActionRegistry
from .internal import (
    ProposeSemanticFactHandler,
    PutWorkingMemoryHandler,
    ReasoningActionHandler,
    RecordEpisodeHandler,
    RetrieveMemoryHandler,
    StageProcedureHandler,
)


def register_memory_actions(
    registry: ActionRegistry,
    working: WorkingMemoryService,
    retrieval: MemoryRetrievalService,
    episodic: EpisodicMemoryService,
    semantic: SemanticMemoryService,
    procedural: ProceduralMemoryService,
    bound_scope: MemoryScopeId,
    reasoning_provider=None,
) -> ActionRegistry:
    """Register memory operations while keeping independent review outside model authority.

    The catalog exposes working-memory updates, exact retrieval, episode recording,
    semantic-fact proposals and procedure staging. It deliberately does not expose
    episode verification, semantic activation, or procedure validation/activation as
    model-callable actions. Those transitions remain separate trusted-host operations.
    """
    handlers = (
        PutWorkingMemoryHandler(working),
        RetrieveMemoryHandler(retrieval),
        RecordEpisodeHandler(episodic, bound_scope),
        ProposeSemanticFactHandler(semantic, bound_scope),
        StageProcedureHandler(procedural, bound_scope),
    )
    for handler in handlers:
        registry.register(handler)
    if reasoning_provider is not None:
        registry.register(ReasoningActionHandler(reasoning_provider))
    return registry
