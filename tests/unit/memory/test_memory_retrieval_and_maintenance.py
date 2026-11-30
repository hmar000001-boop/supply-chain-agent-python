from __future__ import annotations

import unittest
from datetime import timedelta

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
from supply_chain_agent.memory.maintenance import (
    MemoryMaintenanceService,
    MemoryRetentionPolicy,
)
from supply_chain_agent.memory.procedural import (
    InMemoryProceduralMemoryRepository,
    ProceduralMemoryService,
    ProcedureArtifactReference,
    ProcedureKind,
    ProcedureVersion,
)
from supply_chain_agent.memory.retrieval import MemoryRetrievalQuery, MemoryRetrievalService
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

SCOPE = MemoryScopeId("execution:retrieval")
ENTITY = EntityReference("supplier", "SUP-1")
EVIDENCE = EvidenceReference("source", "source-1")
REVIEW = EvidenceReference("review", "review-1")


def provenance(at=NOW):
    return Provenance(ProvenanceSource.AUTHORITATIVE_SYSTEM, "authoritative-source", at, at, "v1")


class MemoryRetrievalTests(unittest.TestCase):
    def test_exact_retrieval_composes_four_stores_without_b1_scoring(self) -> None:
        working_repository = InMemoryWorkingMemoryRepository()
        episodic_repository = InMemoryEpisodeRepository()
        semantic_repository = InMemorySemanticFactRepository()
        procedural_repository = InMemoryProceduralMemoryRepository()

        working_service = WorkingMemoryService(working_repository, timedelta(hours=2))
        episodic_service = EpisodicMemoryService(episodic_repository, timedelta(days=30))
        semantic_service = SemanticMemoryService(semantic_repository)
        procedural_service = ProceduralMemoryService(procedural_repository)

        working = working_service.open(SCOPE, NOW)
        working = working_service.put(
            working.id,
            0,
            "supplier.capacity",
            MemoryText("80 each"),
            (EVIDENCE,),
            NOW + timedelta(minutes=1),
        )

        completed = NOW + timedelta(minutes=2)
        episode = episodic_service.record(
            SCOPE,
            "Verified recovery",
            "Supplier restored capacity.",
            EpisodeOutcome.SUCCESS,
            NOW,
            completed,
            completed + timedelta(minutes=1),
            (ENTITY,),
            (EpisodeEvent("RESTORED", "Capacity restored.", completed, (EVIDENCE,)),),
            (EVIDENCE,),
            provenance(completed + timedelta(minutes=1)),
        )
        verified = episodic_service.verify(
            episode.id,
            0,
            "independent-reviewer",
            REVIEW,
            episode.recorded_at + timedelta(minutes=1),
        )

        fact = semantic_service.propose(
            SemanticFact.proposed(
                SCOPE,
                ENTITY,
                "lead_time_days",
                "5",
                NOW,
                None,
                provenance(),
            )
        )
        active_fact = semantic_service.activate_trusted(
            fact.id, 0, "trusted-system", NOW + timedelta(minutes=1)
        )

        procedure = ProcedureVersion.draft(
            SCOPE,
            "supplier-recovery",
            1,
            ProcedureKind.RUNBOOK,
            "Steps to restore supplier flow",
            ProcedureArtifactReference(
                "https://example.test/procedures/supplier-recovery.md", "c" * 64
            ),
            provenance(),
            NOW,
            "author",
        )
        staged = procedural_service.stage(procedure)
        validated = procedural_service.validate(
            staged.id,
            0,
            "validator",
            NOW + timedelta(minutes=1),
        )
        active_procedure = procedural_service.activate(
            validated.id,
            validated.lifecycle_revision,
            "approver",
            NOW + timedelta(minutes=2),
        )

        retrieval = MemoryRetrievalService(
            working_repository,
            episodic_repository,
            semantic_repository,
            procedural_repository,
        )
        result = retrieval.retrieve(
            MemoryRetrievalQuery(
                SCOPE,
                ENTITY,
                "lead_time_days",
                working.id,
                NOW + timedelta(days=1),
                verified.verified_at + timedelta(minutes=1),
            )
        )
        self.assertEqual(working.id, result.working_memory.id)
        self.assertEqual((verified,), result.verified_episodes)
        self.assertEqual((active_fact,), result.active_semantic_facts)
        self.assertEqual((active_procedure,), result.active_procedures)

    def test_retrieval_rejects_cross_scope_working_memory(self) -> None:
        working_repository = InMemoryWorkingMemoryRepository()
        other_scope = MemoryScopeId("execution:other")
        working = WorkingMemoryService(working_repository, timedelta(hours=1)).open(
            other_scope, NOW
        )
        retrieval = MemoryRetrievalService(
            working_repository,
            InMemoryEpisodeRepository(),
            InMemorySemanticFactRepository(),
            InMemoryProceduralMemoryRepository(),
        )
        with self.assertRaises(PermissionError):
            retrieval.retrieve(
                MemoryRetrievalQuery(
                    SCOPE,
                    ENTITY,
                    None,
                    working.id,
                    NOW,
                    NOW,
                )
            )


class MemoryMaintenanceTests(unittest.TestCase):
    def test_maintenance_purges_only_each_store_eligible_records(self) -> None:
        working_repository = InMemoryWorkingMemoryRepository()
        episode_repository = InMemoryEpisodeRepository()
        semantic_repository = InMemorySemanticFactRepository()
        working_service = WorkingMemoryService(working_repository, timedelta(hours=1))
        episode_service = EpisodicMemoryService(episode_repository, timedelta(hours=1))
        semantic_service = SemanticMemoryService(semantic_repository)
        working_service.open(SCOPE, NOW)

        completed = NOW + timedelta(minutes=1)
        unverified = episode_service.record(
            SCOPE,
            "Unverified",
            "Pending review",
            EpisodeOutcome.UNKNOWN,
            NOW,
            completed,
            completed,
            (ENTITY,),
            (),
            (EVIDENCE,),
            provenance(completed),
        )
        verified = episode_service.record(
            SCOPE,
            "Verified",
            "Reviewed success",
            EpisodeOutcome.SUCCESS,
            NOW,
            completed,
            completed,
            (ENTITY,),
            (),
            (EVIDENCE,),
            provenance(completed),
        )
        verified = episode_service.verify(
            verified.id,
            0,
            "reviewer",
            REVIEW,
            verified.recorded_at + timedelta(minutes=1),
        )

        original = semantic_service.propose(
            SemanticFact.proposed(
                SCOPE,
                ENTITY,
                "lead_time_days",
                "5",
                NOW,
                NOW + timedelta(days=30),
                provenance(),
            )
        )
        original = semantic_service.activate_trusted(
            original.id,
            0,
            "system",
            NOW + timedelta(minutes=1),
        )
        replacement = semantic_service.propose(
            SemanticFact.proposed(
                SCOPE,
                ENTITY,
                "lead_time_days",
                "7",
                NOW,
                NOW + timedelta(days=30),
                provenance(),
            )
        )
        semantic_service.replace_active(
            original.id,
            original.revision,
            replacement.id,
            0,
            "reviewer",
            REVIEW,
            NOW + timedelta(days=2),
        )

        policy = MemoryRetentionPolicy(
            timedelta(hours=1),
            timedelta(hours=1),
            timedelta(days=1),
        )
        maintenance = MemoryMaintenanceService(
            working_repository,
            episode_repository,
            semantic_repository,
            policy,
        )
        at = NOW + timedelta(days=4)
        result = maintenance.purge_expired(at)
        self.assertEqual(1, result.working_memory_deleted)
        self.assertEqual(1, result.unverified_episodes_deleted)
        self.assertEqual(1, result.superseded_facts_deleted)
        self.assertIsNone(episode_repository.find_by_id(unverified.id))
        self.assertIsNotNone(episode_repository.find_by_id(verified.id))
        self.assertIsNotNone(semantic_repository.find_by_id(replacement.id))
        self.assertEqual(3, result.total_deleted)


if __name__ == "__main__":
    unittest.main()
