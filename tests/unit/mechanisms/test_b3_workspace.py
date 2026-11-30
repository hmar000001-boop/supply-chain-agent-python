from datetime import timedelta

import pytest

from supply_chain_agent.mechanisms.b1 import (
    B1MemoryCandidate,
    B1MemoryCandidateReference,
    B1MemoryFeatureLearningService,
    B1MemoryKind,
    InMemoryB1MemoryFeatureRepository,
    MaintenanceProfile,
)
from supply_chain_agent.mechanisms.b3 import (
    B1MemoryAttribution,
    B3OutcomeEvidenceService,
    ConsumerReceiptStatus,
    DownstreamOutcomeReport,
    InMemoryB3OutcomeEvidenceRepository,
    InMemoryWorkspaceRepository,
    WorkspaceAdmissionRequest,
    WorkspaceAdmissionService,
    WorkspaceAdmissionStatus,
    WorkspaceBroadcastService,
    WorkspaceCandidate,
    WorkspaceCandidateKind,
    WorkspaceCoalitionCompetitionPolicy,
    WorkspaceConsumerReceipt,
    WorkspaceScoringPolicy,
    candidate_fingerprint,
)
from supply_chain_agent.mechanisms.common import DownstreamOutcomeSignal
from supply_chain_agent.memory.common import EvidenceReference, MemoryScopeId
from tests.support.scenarios import NOW

SCOPE = MemoryScopeId("b3-scope")


def candidate(
    candidate_id,
    tags,
    *,
    utility=2.0,
    mandatory=False,
    conflicts=(),
    kind=WorkspaceCandidateKind.MEMORY,
):
    return WorkspaceCandidate(
        candidate_id,
        SCOPE,
        kind,
        utility,
        1.0,
        0.0,
        1,
        frozenset(tags),
        frozenset(conflicts),
        mandatory,
        (EvidenceReference("workspace-evidence", f"{candidate_id}-evidence"),),
    )


def request(candidates, *, capacity=10, max_candidates=10, required=(), coverage=None):
    return WorkspaceAdmissionRequest(
        "cycle-1",
        SCOPE,
        capacity,
        max_candidates,
        frozenset(required),
        coverage or {tag: 1.0 for tag in required},
        WorkspaceScoringPolicy(0.0, 1.0),
        tuple(candidates),
        NOW,
    )


def admit(request_value):
    service = WorkspaceAdmissionService(
        InMemoryWorkspaceRepository(), WorkspaceCoalitionCompetitionPolicy()
    )
    result = service.admit(request_value)
    return service, result


def test_mandatory_content_overflow_fails_without_partial_workspace():
    value = request(
        [
            candidate("mandatory-a", {"inventory"}, mandatory=True),
            candidate("mandatory-b", {"supplier"}, mandatory=True),
        ],
        capacity=1,
    )
    _, result = admit(value)
    assert result.status == WorkspaceAdmissionStatus.INSUFFICIENT_MANDATORY_CAPACITY
    assert result.snapshot is None


def test_complementary_candidates_compete_as_bounded_coalition():
    value = request(
        [candidate("inventory", {"inventory"}), candidate("route", {"route"})],
        capacity=2,
        max_candidates=2,
        required={"inventory", "route"},
    )
    _, result = admit(value)
    assert result.snapshot is not None
    assert result.status == WorkspaceAdmissionStatus.ADMITTED
    assert {entry.candidate.id for entry in result.snapshot.entries} == {"inventory", "route"}
    assert result.snapshot.coalitions
    assert result.snapshot.used_units == 2


def test_candidate_conflicts_are_treated_symmetrically():
    value = request(
        [candidate("a", {"inventory"}, conflicts={"b"}), candidate("b", {"route"})],
        capacity=2,
        required={"inventory", "route"},
    )
    _, result = admit(value)
    assert result.snapshot is not None
    selected = {entry.candidate.id for entry in result.snapshot.entries}
    assert not ({"a", "b"} <= selected)
    assert result.status == WorkspaceAdmissionStatus.INCOMPLETE_COVERAGE


def test_workspace_coalition_enumeration_is_bounded_and_falls_back_to_singletons():
    values = [candidate("a", {"a"}), candidate("b", {"b"}), candidate("c", {"c"})]
    service = WorkspaceAdmissionService(
        InMemoryWorkspaceRepository(), WorkspaceCoalitionCompetitionPolicy(3, 1)
    )
    result = service.admit(request(values, capacity=3, max_candidates=3, required={"a", "b", "c"}))
    assert result.snapshot is not None
    assert result.snapshot.coalition_search_truncated
    assert not result.snapshot.coalitions


class _Consumer:
    def consume(self, broadcast):
        consumed = tuple(entry.candidate.id for entry in broadcast.snapshot.entries)
        return WorkspaceConsumerReceipt(
            "planner",
            broadcast.snapshot.id,
            ConsumerReceiptStatus.ACCEPTED,
            consumed,
            NOW + timedelta(seconds=1),
            "planner accepted workspace",
        )


class _Verifier:
    def verify(self, scope_id, receipt_id, candidate_id, signal, evidence, at):
        return bool(evidence) and scope_id == SCOPE


def make_attributed_candidate():
    reference = B1MemoryCandidateReference(
        B1MemoryKind.SEMANTIC, SCOPE, "fact-supplier-capacity", 1
    )
    base = candidate("memory-candidate", {"supplier-capacity"})
    attribution = B1MemoryAttribution(
        reference, frozenset({"supplier-delay"}), candidate_fingerprint(base)
    )
    attributed = WorkspaceCandidate(
        base.id,
        base.scope_id,
        base.kind,
        base.utility_points,
        base.reliability,
        base.risk,
        base.context_units,
        base.coverage_tags,
        base.conflicts_with,
        base.mandatory,
        base.evidence,
        (attribution,),
    )
    memory = B1MemoryCandidate(
        "candidate-memory",
        SCOPE,
        B1MemoryKind.SEMANTIC,
        "SEMANTIC:fact-supplier-capacity@1",
        (),
        {},
        17.5,
        1,
        timedelta(milliseconds=2),
        MaintenanceProfile(0, 0, 0, timedelta(days=1), NOW - timedelta(days=1)),
    )
    return attributed, reference, memory


def test_consumer_receipt_is_not_itself_positive_downstream_outcome():
    attributed, _, memory = make_attributed_candidate()
    _, admission = admit(request([attributed], capacity=1, max_candidates=1))
    snapshot = admission.snapshot
    report = WorkspaceBroadcastService({"planner": _Consumer()}).broadcast(
        snapshot, ["planner"], NOW + timedelta(seconds=1)
    )
    learning = B1MemoryFeatureLearningService(InMemoryB1MemoryFeatureRepository())
    learning.record_selected((memory,), {"supplier-delay"}, "execution-1", "evidence-1", NOW)
    before = learning.find(attributed.memory_attributions[0].reference)
    receipt = report.receipts[0]
    assert receipt.status == ConsumerReceiptStatus.ACCEPTED
    assert before.useful_outcomes == 0
    with pytest.raises(PermissionError, match="B3-verified"):
        learning.apply_verified_outcome(
            DownstreamOutcomeReport(
                "outcome-1",
                f"{snapshot.id}#planner",
                SCOPE,
                attributed.id,
                DownstreamOutcomeSignal.USEFUL,
                (EvidenceReference("fulfillment-proof", "proof-1"),),
                NOW + timedelta(minutes=1),
            )
        )


def test_verified_downstream_outcome_updates_exact_b1_attribution_once():
    attributed, reference, memory = make_attributed_candidate()
    _, admission = admit(request([attributed], capacity=1, max_candidates=1))
    snapshot = admission.snapshot
    receipt = (
        WorkspaceBroadcastService({"planner": _Consumer()})
        .broadcast(snapshot, ["planner"], NOW + timedelta(seconds=1))
        .receipts[0]
    )
    evidence_repository = InMemoryB3OutcomeEvidenceRepository()
    verifier = B3OutcomeEvidenceService(
        evidence_repository, _Verifier(), "admission-v1", "outcome-verifier"
    )
    verifier.record_receipt(snapshot, receipt)
    verified = verifier.verify_outcome(
        DownstreamOutcomeReport(
            "outcome-key-1",
            f"{snapshot.id}#planner",
            SCOPE,
            attributed.id,
            DownstreamOutcomeSignal.USEFUL,
            (EvidenceReference("fulfillment-proof", "proof-1"),),
            NOW + timedelta(minutes=1),
        )
    )
    learning = B1MemoryFeatureLearningService(InMemoryB1MemoryFeatureRepository())
    learning.record_selected((memory,), {"supplier-delay"}, "execution-1", "evidence-1", NOW)
    learning.apply_verified_outcome(verified)
    learning.apply_verified_outcome(verified)
    state = learning.find(reference)
    assert state.useful_outcomes == 1
    assert state.applied_outcome_keys == frozenset({"outcome-key-1"})
    assert memory.expected_downstream_utility == 17.5


def test_each_admission_gets_a_unique_workspace_identity_even_for_same_cycle():
    value = request([candidate("single", {"inventory"})])
    _, first = admit(value)
    _, second = admit(value)
    assert first.snapshot.id != second.snapshot.id
