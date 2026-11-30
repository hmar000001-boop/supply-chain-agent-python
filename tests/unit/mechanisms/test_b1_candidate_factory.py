from datetime import timedelta

import pytest

from supply_chain_agent.mechanisms.b1 import (
    B1CandidateFeatures,
    B1MemoryCandidateFactory,
    B1MemoryCandidateReference,
    B1MemoryKind,
    MaintenanceProfile,
)
from supply_chain_agent.memory.common import (
    EntityReference,
    EvidenceReference,
    MemoryScopeId,
    Provenance,
    ProvenanceSource,
)
from supply_chain_agent.memory.episodic import (
    EpisodeEvent,
    EpisodeOutcome,
    EpisodicMemoryService,
    InMemoryEpisodeRepository,
)
from supply_chain_agent.memory.procedural import (
    InMemoryProceduralMemoryRepository,
    ProceduralMemoryService,
    ProcedureArtifactReference,
    ProcedureKind,
    ProcedureVersion,
)
from supply_chain_agent.memory.retrieval import (
    MemoryRetrievalQuery,
    MemoryRetrievalService,
)
from supply_chain_agent.memory.semantic import (
    InMemorySemanticFactRepository,
    SemanticFact,
    SemanticMemoryService,
)
from supply_chain_agent.memory.working import (
    InMemoryWorkingMemoryRepository,
    MemoryText,
    WorkingMemoryService,
)
from tests.support.scenarios import NOW

SCOPE = MemoryScopeId("b1-factory-scope")
ENTITY = EntityReference("supplier", "SUP-1")
SOURCE = EvidenceReference("source", "source-1")
REVIEW = EvidenceReference("review", "review-1")


def features(reference):
    return B1CandidateFeatures(
        (NOW - timedelta(minutes=1),),
        {"supplier-delay": 0.8},
        17.5,
        3,
        timedelta(milliseconds=4),
        MaintenanceProfile(0.1, 0.2, 0.01, timedelta(days=30), NOW),
    )


class FeatureProvider:
    def __init__(self):
        self.references = []

    def features_for(self, reference):
        self.references.append(reference)
        return features(reference)


def all_memory_types():
    working_repo = InMemoryWorkingMemoryRepository()
    episodic_repo = InMemoryEpisodeRepository()
    semantic_repo = InMemorySemanticFactRepository()
    procedural_repo = InMemoryProceduralMemoryRepository()

    working_service = WorkingMemoryService(working_repo, timedelta(hours=2))
    working = working_service.open(SCOPE, NOW)
    working = working_service.put(
        working.id,
        0,
        "supplier.capacity",
        MemoryText("80 each"),
        (SOURCE,),
        NOW + timedelta(minutes=1),
    )

    episodic_service = EpisodicMemoryService(episodic_repo, timedelta(days=30))
    completed = NOW + timedelta(minutes=2)
    episode = episodic_service.record(
        SCOPE,
        "Supplier recovery",
        "Capacity restored",
        EpisodeOutcome.SUCCESS,
        NOW,
        completed,
        completed + timedelta(minutes=1),
        (ENTITY,),
        (EpisodeEvent("RESTORED", "Supplier restored capacity", completed, (SOURCE,)),),
        (SOURCE,),
        Provenance(
            ProvenanceSource.AUTHORITATIVE_SYSTEM,
            "system",
            completed + timedelta(minutes=1),
            completed + timedelta(minutes=1),
            "v1",
        ),
    )
    episodic_service.verify(
        episode.id, episode.version, "reviewer", REVIEW, episode.recorded_at + timedelta(minutes=1)
    )

    semantic_service = SemanticMemoryService(semantic_repo)
    fact = semantic_service.propose(
        SemanticFact.proposed(
            SCOPE,
            ENTITY,
            "qualified",
            "true",
            NOW,
            None,
            Provenance(ProvenanceSource.AUTHORITATIVE_SYSTEM, "supplier-master", NOW, NOW, "v1"),
        )
    )
    semantic_service.activate_trusted(
        fact.id, fact.revision, "approver", NOW + timedelta(minutes=1)
    )

    procedural_service = ProceduralMemoryService(procedural_repo)
    procedure = procedural_service.stage(
        ProcedureVersion.draft(
            SCOPE,
            "supplier-recovery",
            1,
            ProcedureKind.RUNBOOK,
            "Approved recovery steps",
            ProcedureArtifactReference("https://example.test/recovery", "a" * 64),
            Provenance(ProvenanceSource.HUMAN_VERIFIED, "human-source", NOW, NOW, "v1"),
            NOW,
            "author",
        )
    )
    procedure = procedural_service.validate(procedure.id, 0, "reviewer", NOW + timedelta(minutes=1))
    procedure = procedural_service.activate(
        procedure.id, procedure.lifecycle_revision, "approver", NOW + timedelta(minutes=2)
    )

    retrieval = MemoryRetrievalService(working_repo, episodic_repo, semantic_repo, procedural_repo)
    result = retrieval.retrieve(
        MemoryRetrievalQuery(
            SCOPE,
            ENTITY,
            "qualified",
            working.id,
            NOW + timedelta(days=1),
            NOW + timedelta(minutes=4),
        )
    )
    return result


def test_factory_adapts_all_four_memory_types_without_changing_the_records():
    retrieved = all_memory_types()
    provider = FeatureProvider()
    candidates = B1MemoryCandidateFactory().from_retrieval(
        SCOPE, retrieved, NOW + timedelta(minutes=4), provider
    )

    assert {candidate.kind for candidate in candidates} == set(B1MemoryKind)
    assert len(candidates) == 4
    assert len(provider.references) == 4
    assert all(candidate.scope_id == SCOPE for candidate in candidates)
    assert all(candidate.expected_downstream_utility == 17.5 for candidate in candidates)
    assert (
        next(ref for ref in provider.references if ref.kind == B1MemoryKind.WORKING).item_version
        == 1
    )
    assert retrieved.working_memory.version == 1


def test_candidate_reference_preserves_zero_based_working_memory_version():
    reference = B1MemoryCandidateReference(B1MemoryKind.WORKING, SCOPE, "wm-empty", 0)
    assert reference.candidate_id == "working:wm-empty:0"
    assert reference.memory_reference == "working:wm-empty@0"


def test_factory_rejects_cross_scope_memory_and_expired_working_memory():
    from dataclasses import replace

    retrieved = all_memory_types()
    provider = FeatureProvider()
    foreign_working = replace(retrieved.working_memory, scope_id=MemoryScopeId("other-scope"))
    foreign = replace(retrieved, working_memory=foreign_working)
    with pytest.raises(PermissionError, match="different scope"):
        B1MemoryCandidateFactory().from_retrieval(
            SCOPE, foreign, NOW + timedelta(minutes=4), provider
        )

    expired_working = replace(retrieved.working_memory, expires_at=NOW + timedelta(minutes=3))
    expired = replace(retrieved, working_memory=expired_working)
    with pytest.raises(ValueError, match="expired working memory"):
        B1MemoryCandidateFactory().from_retrieval(
            SCOPE, expired, NOW + timedelta(minutes=4), provider
        )


def test_factory_rejects_memory_not_trusted_at_requested_knowledge_time():
    retrieved = all_memory_types()
    provider = FeatureProvider()
    with pytest.raises(ValueError, match="episode was not verified"):
        B1MemoryCandidateFactory().from_retrieval(
            SCOPE, retrieved, NOW + timedelta(minutes=2), provider
        )
