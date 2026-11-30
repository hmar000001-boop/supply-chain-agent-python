from __future__ import annotations

import unittest
from dataclasses import replace
from datetime import timedelta

from supply_chain_agent.memory.common import (
    EntityReference,
    EvidenceReference,
    MemoryScopeId,
    MemoryVersionConflictError,
    Provenance,
    ProvenanceSource,
)
from supply_chain_agent.memory.episodic import (
    EpisodeEvent,
    EpisodeOutcome,
    EpisodeQuery,
    EpisodeStatus,
    EpisodicMemoryService,
    InMemoryEpisodeRepository,
    _episode_fingerprint,
)
from supply_chain_agent.memory.procedural import (
    InMemoryProceduralMemoryRepository,
    ProceduralMemoryService,
    ProcedureArtifactReference,
    ProcedureKind,
    ProcedureStatus,
    ProcedureVersion,
)
from supply_chain_agent.memory.semantic import (
    FactStatus,
    InMemorySemanticFactRepository,
    SemanticFact,
    SemanticFactQuery,
    SemanticMemoryService,
)
from supply_chain_agent.memory.working import (
    Hypothesis,
    HypothesisStatus,
    InMemoryWorkingMemoryRepository,
    MemoryText,
    WorkingMemoryService,
)
from tests.support.scenarios import NOW

SCOPE = MemoryScopeId("execution:memory-test")
OTHER_SCOPE = MemoryScopeId("execution:other")
ENTITY = EntityReference("supplier", "SUP-1")
PROVENANCE_EVIDENCE = EvidenceReference("source-record", "SRC-1")
REVIEW_EVIDENCE = EvidenceReference("human-review", "REVIEW-1")


def provenance(
    source: ProvenanceSource = ProvenanceSource.AUTHORITATIVE_SYSTEM, recorded_at=NOW
) -> Provenance:
    return Provenance(source, "source-1", NOW, recorded_at, "v1")


def make_episode(
    service: EpisodicMemoryService,
    scope: MemoryScopeId = SCOPE,
    source: ProvenanceSource = ProvenanceSource.AUTHORITATIVE_SYSTEM,
    key: str | None = None,
):
    completed = NOW + timedelta(minutes=5)
    recorded = completed + timedelta(minutes=1)
    return service.record(
        scope,
        "Supplier capacity recovery",
        "Capacity was restored after a simulated disruption.",
        EpisodeOutcome.SUCCESS,
        NOW,
        completed,
        recorded,
        (ENTITY,),
        (
            EpisodeEvent(
                "CAPACITY_RESTORED",
                "Supplier capacity returned to baseline.",
                NOW + timedelta(minutes=2),
                (PROVENANCE_EVIDENCE,),
            ),
        ),
        (PROVENANCE_EVIDENCE,),
        provenance(source, recorded),
        key,
    )


def make_fact(
    service: SemanticMemoryService,
    value: str,
    valid_from=NOW,
    valid_to=None,
    source: ProvenanceSource = ProvenanceSource.AUTHORITATIVE_SYSTEM,
):
    return service.propose(
        SemanticFact.proposed(
            SCOPE,
            ENTITY,
            "lead_time_days",
            value,
            valid_from,
            valid_to,
            provenance(source),
        )
    )


def make_procedure(
    service: ProceduralMemoryService, version: int, at, predecessor: str | None = None
):
    artifact = ProcedureArtifactReference(
        f"https://example.test/runbooks/supplier-recovery/v{version}.md",
        "a" * 64,
    )
    draft = ProcedureVersion.draft(
        SCOPE,
        "supplier-recovery",
        version,
        ProcedureKind.RUNBOOK,
        f"Supplier recovery procedure version {version}",
        artifact,
        provenance(recorded_at=at),
        at,
        "author",
        predecessor,
    )
    return service.stage(draft)


class WorkingMemoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = InMemoryWorkingMemoryRepository()
        self.service = WorkingMemoryService(self.repo, timedelta(hours=2))

    def test_versioned_write_recalculates_evidence_and_rejects_stale_writer(self) -> None:
        opened = self.service.open(SCOPE, NOW)
        first = EvidenceReference("snapshot", "world-v1")
        second = EvidenceReference("observation", "obs-2")
        updated = self.service.put(
            opened.id,
            0,
            "supplier.capacity",
            MemoryText("80 each"),
            (first,),
            NOW + timedelta(minutes=1),
        )
        self.assertEqual(1, updated.version)
        self.assertEqual((first,), updated.source_evidence)
        with self.assertRaises(MemoryVersionConflictError):
            self.service.put(
                opened.id,
                0,
                "supplier.capacity",
                MemoryText("70 each"),
                (second,),
                NOW + timedelta(minutes=2),
            )
        latest = self.service.put(
            opened.id,
            1,
            "supplier.capacity",
            MemoryText("75 each"),
            (second,),
            NOW + timedelta(minutes=2),
        )
        self.assertEqual((second,), latest.source_evidence)
        removed = self.service.remove(opened.id, 2, "supplier.capacity", NOW + timedelta(minutes=3))
        self.assertEqual((), removed.source_evidence)
        self.assertEqual({}, dict(removed.values))

    def test_expired_working_memory_cannot_be_revived(self) -> None:
        opened = self.service.open(SCOPE, NOW)
        at_expiry = opened.expires_at
        with self.assertRaisesRegex(RuntimeError, "cannot be revived"):
            self.service.put(opened.id, 0, "late", MemoryText("too late"), (), at_expiry)
        self.assertEqual(1, self.repo.delete_expired(at_expiry))

    def test_hypothesis_support_requires_and_retains_evidence(self) -> None:
        opened = self.service.open(SCOPE, NOW)
        write_at = NOW + timedelta(minutes=1)
        hypothesis = Hypothesis.proposed(
            "Supplier can restore capacity within 48 hours.", 0.65, write_at
        )
        proposed = self.service.put_hypothesis(opened.id, 0, hypothesis, write_at)
        supported_at = NOW + timedelta(minutes=2)
        supported = proposed.hypotheses[hypothesis.id].support(
            (PROVENANCE_EVIDENCE,),
            supported_at,
        )
        updated = self.service.put_hypothesis(opened.id, 1, supported, supported_at)
        self.assertEqual(HypothesisStatus.SUPPORTED, updated.hypotheses[hypothesis.id].status)
        self.assertEqual((PROVENANCE_EVIDENCE,), updated.source_evidence)
        with self.assertRaises(ValueError):
            hypothesis.support((), NOW + timedelta(minutes=2))


class EpisodicMemoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = InMemoryEpisodeRepository()
        self.service = EpisodicMemoryService(self.repo, timedelta(days=30))

    def test_recorded_episode_is_not_trusted_until_independently_verified(self) -> None:
        episode = make_episode(self.service)
        query_before_review = EpisodeQuery(
            SCOPE, ENTITY, episode.recorded_at + timedelta(minutes=1)
        )
        self.assertEqual((), self.service.retrieve_verified(query_before_review))
        verified_at = episode.recorded_at + timedelta(minutes=2)
        verified = self.service.verify(episode.id, 0, "reviewer-1", REVIEW_EVIDENCE, verified_at)
        self.assertEqual(EpisodeStatus.VERIFIED, verified.status)
        self.assertEqual((), self.service.retrieve_verified(query_before_review))
        query_after_review = EpisodeQuery(SCOPE, ENTITY, verified_at + timedelta(seconds=1))
        self.assertEqual((verified,), self.service.retrieve_verified(query_after_review))
        self.assertIn(REVIEW_EVIDENCE, verified.evidence)

    def test_episode_fingerprint_is_a_deterministic_sha256_digest(self) -> None:
        episode = make_episode(self.service, key="fingerprint-stability")
        fingerprint = _episode_fingerprint(episode)

        self.assertRegex(fingerprint, r"^[0-9a-f]{64}$")
        self.assertEqual(fingerprint, _episode_fingerprint(episode))
        self.assertNotEqual(
            fingerprint, _episode_fingerprint(replace(episode, summary="Different outcome."))
        )

    def test_scope_isolation_model_derived_evidence_and_idempotent_recording(self) -> None:
        first = make_episode(self.service, key="same-record")
        duplicate = make_episode(self.service, key="same-record")
        self.assertEqual(first.id, duplicate.id)
        other = make_episode(self.service, scope=OTHER_SCOPE)
        self.assertNotEqual(first.id, other.id)
        with self.assertRaisesRegex(ValueError, "requires explicit evidence"):
            self.service.record(
                SCOPE,
                "Unsupported",
                "Model-only claim",
                EpisodeOutcome.SUCCESS,
                NOW,
                NOW + timedelta(minutes=1),
                NOW + timedelta(minutes=2),
                (ENTITY,),
                (),
                (),
                provenance(ProvenanceSource.MODEL_DERIVED, NOW + timedelta(minutes=2)),
            )
        verified = self.service.verify(
            first.id, 0, "reviewer", REVIEW_EVIDENCE, first.recorded_at + timedelta(minutes=1)
        )
        self.assertEqual(
            1,
            len(
                self.service.retrieve_verified(
                    EpisodeQuery(
                        SCOPE,
                        ENTITY,
                        verified.verified_at + timedelta(seconds=1),
                    )
                )
            ),
        )
        self.assertEqual(
            (),
            self.service.retrieve_verified(
                EpisodeQuery(
                    OTHER_SCOPE,
                    ENTITY,
                    verified.verified_at + timedelta(seconds=1),
                )
            ),
        )

    def test_rejection_is_reviewed_not_unverified_retention_and_is_never_retrieved(self) -> None:
        episode = make_episode(self.service)
        rejected_at = episode.recorded_at + timedelta(minutes=1)
        rejected = self.service.reject(
            episode.id, 0, "independent-reviewer", REVIEW_EVIDENCE, rejected_at
        )
        self.assertEqual(EpisodeStatus.REJECTED, rejected.status)
        self.assertIsNone(rejected.retention_until)
        self.assertEqual(REVIEW_EVIDENCE, rejected.review_evidence)
        self.assertEqual(0, self.repo.delete_expired_unverified(rejected_at + timedelta(days=60)))
        self.assertIsNotNone(self.repo.find_by_id(rejected.id))
        self.assertEqual(
            (),
            self.service.retrieve_verified(
                EpisodeQuery(SCOPE, ENTITY, rejected_at + timedelta(days=1))
            ),
        )

    def test_episode_requires_provenance_recorded_time_and_complete_review_metadata(self) -> None:
        episode = make_episode(self.service)
        with self.assertRaisesRegex(ValueError, "must match provenance"):
            replace(episode, recorded_at=episode.recorded_at + timedelta(seconds=1))
        with self.assertRaisesRegex(ValueError, "review evidence"):
            replace(
                episode,
                status=EpisodeStatus.REJECTED,
                version=1,
                rejected_at=episode.recorded_at,
                reviewed_by="reviewer",
                retention_until=None,
            )

    def test_superseded_episode_remains_available_at_earlier_knowledge_time(self) -> None:
        episode = make_episode(self.service)
        verified = self.service.verify(
            episode.id, 0, "reviewer", REVIEW_EVIDENCE, episode.recorded_at + timedelta(minutes=1)
        )
        superseded_at = verified.verified_at + timedelta(minutes=1)
        superseded = self.service.supersede(verified.id, verified.version, superseded_at)
        old_query = EpisodeQuery(SCOPE, ENTITY, superseded_at - timedelta(seconds=1))
        new_query = EpisodeQuery(SCOPE, ENTITY, superseded_at + timedelta(seconds=1))
        self.assertEqual((superseded,), self.service.retrieve_verified(old_query))
        self.assertEqual((), self.service.retrieve_verified(new_query))


class SemanticMemoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = InMemorySemanticFactRepository()
        self.service = SemanticMemoryService(self.repo)

    def test_model_derived_fact_requires_human_review_and_active_overlap_is_rejected(self) -> None:
        model_fact = make_fact(self.service, "5", source=ProvenanceSource.MODEL_DERIVED)
        with self.assertRaises(PermissionError):
            self.service.activate_trusted(model_fact.id, 0, "system", NOW + timedelta(minutes=1))
        active = self.service.approve_and_activate(
            model_fact.id,
            0,
            "reviewer",
            REVIEW_EVIDENCE,
            NOW + timedelta(minutes=1),
        )
        self.assertEqual(FactStatus.ACTIVE, active.status)
        conflict = make_fact(self.service, "7")
        with self.assertRaisesRegex(Exception, "overlapping active"):
            self.service.activate_trusted(conflict.id, 0, "system", NOW + timedelta(minutes=2))

    def test_semantic_lifecycle_metadata_is_exact_and_replacement_links_predecessor(self) -> None:
        proposed = SemanticFact.proposed(
            SCOPE, ENTITY, "lead_time_days", "5", NOW, None, provenance()
        )
        self.assertIsNone(proposed.supersedes_id)
        with self.assertRaisesRegex(ValueError, "must match provenance"):
            replace(proposed, recorded_at=NOW + timedelta(seconds=1))

        rejected = self.service.propose(proposed)
        rejected = self.service.reject(
            rejected.id,
            0,
            "reviewer",
            REVIEW_EVIDENCE,
            NOW + timedelta(minutes=1),
        )
        self.assertEqual(FactStatus.REJECTED, rejected.status)
        with self.assertRaises(ValueError):
            replace(
                rejected,
                activated_at=NOW + timedelta(minutes=2),
                activated_by="actor",
                activation_evidence=REVIEW_EVIDENCE,
            )

    def test_bitemporal_timeline_revision_preserves_what_was_known_before_revision(self) -> None:
        old = make_fact(self.service, "5", NOW, NOW + timedelta(days=10))
        old = self.service.activate_trusted(old.id, 0, "system", NOW + timedelta(minutes=1))
        revision_at = NOW + timedelta(hours=2)
        first = make_fact(self.service, "6", NOW, NOW + timedelta(days=5))
        second = make_fact(self.service, "8", NOW + timedelta(days=5), NOW + timedelta(days=10))
        activated = self.service.revise_timeline(
            old.id,
            old.revision,
            (second.id, first.id),
            (0, 0),
            "reviewer",
            REVIEW_EVIDENCE,
            revision_at,
        )
        self.assertEqual(("6", "8"), tuple(item.value for item in activated))
        self.assertEqual({old.id}, {item.supersedes_id for item in activated})
        known_before = SemanticFactQuery(
            SCOPE, ENTITY, "lead_time_days", NOW + timedelta(days=2), NOW + timedelta(hours=1)
        )
        known_after_first = SemanticFactQuery(
            SCOPE,
            ENTITY,
            "lead_time_days",
            NOW + timedelta(days=2),
            revision_at + timedelta(seconds=1),
        )
        known_after_second = SemanticFactQuery(
            SCOPE,
            ENTITY,
            "lead_time_days",
            NOW + timedelta(days=7),
            revision_at + timedelta(seconds=1),
        )
        self.assertEqual(
            ("5",), tuple(item.value for item in self.service.retrieve_current(known_before))
        )
        self.assertEqual(
            ("6",), tuple(item.value for item in self.service.retrieve_current(known_after_first))
        )
        self.assertEqual(
            ("8",), tuple(item.value for item in self.service.retrieve_current(known_after_second))
        )


class ProceduralMemoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = InMemoryProceduralMemoryRepository()
        self.service = ProceduralMemoryService(self.repo)

    def test_procedure_rejects_inconsistent_lifecycle_metadata(self) -> None:
        draft = make_procedure(self.service, 1, NOW)
        with self.assertRaisesRegex(ValueError, "cannot contain lifecycle"):
            replace(draft, status=ProcedureStatus.DRAFT, validated_at=NOW, validated_by="validator")
        with self.assertRaisesRegex(ValueError, "must match provenance"):
            replace(draft, created_at=NOW + timedelta(seconds=1))

        rejected = draft.reject("reviewer", NOW + timedelta(minutes=1))
        self.assertEqual(ProcedureStatus.REJECTED, rejected.status)
        with self.assertRaisesRegex(ValueError, "cannot contain validation"):
            replace(rejected, validated_at=NOW + timedelta(minutes=2), validated_by="validator")

    def test_procedure_requires_validation_and_new_activation_retires_old_version_atomically(
        self,
    ) -> None:
        first = make_procedure(self.service, 1, NOW)
        self.assertIsNone(self.service.active(SCOPE, "supplier-recovery"))
        with self.assertRaises(RuntimeError):
            self.service.activate(first.id, 0, "approver", NOW + timedelta(minutes=1))
        validated_first = self.service.validate(
            first.id, 0, "validator", NOW + timedelta(minutes=1)
        )
        active_first = self.service.activate(
            validated_first.id,
            validated_first.lifecycle_revision,
            "approver",
            NOW + timedelta(minutes=2),
        )
        self.assertEqual(ProcedureStatus.ACTIVE, active_first.status)
        second = make_procedure(self.service, 2, NOW + timedelta(minutes=3), first.id)
        validated_second = self.service.validate(
            second.id, 0, "validator", NOW + timedelta(minutes=4)
        )
        active_second = self.service.activate(
            validated_second.id,
            validated_second.lifecycle_revision,
            "approver",
            NOW + timedelta(minutes=5),
        )
        self.assertEqual(ProcedureStatus.RETIRED, self.service.load(first.id).status)
        self.assertEqual(active_second.id, self.service.active(SCOPE, "supplier-recovery").id)
        historical = self.repo.find_active_at(SCOPE, NOW + timedelta(minutes=2, seconds=30), 10)
        self.assertEqual((active_first.id,), tuple(item.id for item in historical))
        current = self.repo.find_active_at(SCOPE, NOW + timedelta(minutes=6), 10)
        self.assertEqual((active_second.id,), tuple(item.id for item in current))


if __name__ == "__main__":
    unittest.main()
