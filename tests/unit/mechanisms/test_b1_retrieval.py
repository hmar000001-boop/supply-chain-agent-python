from datetime import timedelta

import pytest

from supply_chain_agent.mechanisms.b1 import (
    ActivationInput,
    B1MemoryCandidate,
    B1MemoryCandidateReference,
    B1MemoryFeatureLearningService,
    B1MemoryKind,
    B1RetrievalSelector,
    B1ScoringPolicy,
    B1SelectionRequest,
    ExponentialActivationLatencyModel,
    InMemoryB1MemoryFeatureRepository,
    MaintenanceProfile,
    RecencyFrequencyActivationEstimator,
)
from supply_chain_agent.memory.common import MemoryScopeId
from tests.support.scenarios import NOW


def candidate(
    candidate_id="memory-1",
    kind=B1MemoryKind.SEMANTIC,
    utility=30.0,
    history=None,
    cues=None,
    context=2,
):
    return B1MemoryCandidate(
        candidate_id,
        MemoryScopeId("b1-scope"),
        kind,
        f"{kind.value}:fact-{candidate_id}@1",
        tuple(history or ()),
        cues or {},
        utility,
        context,
        timedelta(milliseconds=10),
        MaintenanceProfile(0.1, 0.2, 0.01, timedelta(days=7), NOW - timedelta(days=1)),
    )


def request(**kwargs):
    values = {
        "scope_id": MemoryScopeId("b1-scope"),
        "query_cues": frozenset({"supplier-delay"}),
        "evaluated_at": NOW,
        "context_budget_units": 10,
        "maximum_candidates": 4,
        "maintenance_horizon": timedelta(days=2),
        "policy": B1ScoringPolicy(
            minimum_accessibility_probability=0.0,
            cognitive_latency_penalty_per_millisecond=0.0,
            infrastructure_latency_penalty_per_millisecond=0.0,
            minimum_net_utility=-100.0,
        ),
    }
    values.update(kwargs)
    return B1SelectionRequest(**values)


def test_recency_frequency_and_associative_cues_influence_activation():
    estimator = RecencyFrequencyActivationEstimator()
    old = estimator.estimate(ActivationInput((NOW - timedelta(days=100),), {}, frozenset(), NOW))
    recent = estimator.estimate(ActivationInput((NOW - timedelta(hours=1),), {}, frozenset(), NOW))
    associated = estimator.estimate(
        ActivationInput((), {"supplier-delay": 2.0}, frozenset({"supplier-delay"}), NOW)
    )
    assert recent.base_level > old.base_level
    assert associated.associative_strength == 2.0


def test_selection_respects_scope_context_and_candidate_count():
    selector = B1RetrievalSelector(
        RecencyFrequencyActivationEstimator(), ExponentialActivationLatencyModel()
    )
    candidates = [candidate("a", utility=20), candidate("b", utility=10), candidate("c", utility=5)]
    result = selector.select(request(context_budget_units=4, maximum_candidates=2), candidates)
    assert len(result.selected_candidates) <= 2
    assert result.used_context_units <= 4
    assert {item.candidate_id for item in result.selected_candidates}.issubset({"a", "b", "c"})
    with pytest.raises(PermissionError, match="scope"):
        selector.select(
            request(),
            [
                candidate("outside").__class__(
                    "outside",
                    MemoryScopeId("other-scope"),
                    B1MemoryKind.SEMANTIC,
                    "SEMANTIC:x@1",
                    (),
                    {},
                    1.0,
                    1,
                    timedelta(0),
                    MaintenanceProfile(0, 0, 0, timedelta(days=1), NOW - timedelta(days=1)),
                )
            ],
        )


def test_selection_rejects_duplicate_candidate_ids():
    selector = B1RetrievalSelector(
        RecencyFrequencyActivationEstimator(), ExponentialActivationLatencyModel()
    )
    with pytest.raises(ValueError, match="duplicate"):
        selector.select(
            request(), [candidate("same"), candidate("same", kind=B1MemoryKind.WORKING)]
        )


def test_selection_can_enforce_distinct_memory_type_floor():
    selector = B1RetrievalSelector(
        RecencyFrequencyActivationEstimator(), ExponentialActivationLatencyModel()
    )
    candidates = [
        candidate("semantic", B1MemoryKind.SEMANTIC),
        candidate("working", B1MemoryKind.WORKING),
        candidate("episodic", B1MemoryKind.EPISODIC),
    ]
    result = selector.select(
        request(maximum_candidates=3, minimum_distinct_memory_kinds=3), candidates
    )
    assert result.achieved_distinct_memory_kinds == 3


def test_measured_infrastructure_latency_is_distinct_from_predicted_cognitive_latency():
    selector = B1RetrievalSelector(
        RecencyFrequencyActivationEstimator(), ExponentialActivationLatencyModel()
    )
    selected = selector.select(request(), [candidate("latency")])
    score = selected.scores[0]
    assert score.measured_infrastructure_latency == timedelta(milliseconds=10)
    assert score.predicted_cognitive_latency > timedelta(0)


def test_learning_preserves_task_scale_expected_downstream_utility():
    repository = InMemoryB1MemoryFeatureRepository()
    learning = B1MemoryFeatureLearningService(repository)
    original = candidate("fact-42", utility=42.75)
    learning.record_selected((original,), {"supplier-delay"}, "execution-1", "evidence-set-1", NOW)
    enriched = learning.enrich((original,), NOW + timedelta(minutes=1))[0]
    assert enriched.expected_downstream_utility == 42.75
    assert enriched.access_history
    assert enriched.cue_association_strengths["supplier-delay"] == 0.5


def test_memory_reference_must_match_candidate_kind_and_version():
    value = candidate("reference")
    learning = B1MemoryFeatureLearningService(InMemoryB1MemoryFeatureRepository())
    assert learning.reference_for(value) == B1MemoryCandidateReference(
        B1MemoryKind.SEMANTIC, value.scope_id, "fact-reference", 1
    )
    invalid = B1MemoryCandidate(
        "bad",
        value.scope_id,
        B1MemoryKind.SEMANTIC,
        "EPISODIC:fact@0",
        (),
        {},
        1.0,
        1,
        timedelta(0),
        value.maintenance_profile,
    )
    with pytest.raises(ValueError, match="does not match"):
        learning.reference_for(invalid)


def test_actual_maintenance_cost_is_idempotent_and_auditable():
    from supply_chain_agent.mechanisms.b1 import (
        MaintenanceEventType,
        MemoryMaintenanceAccountingService,
        MemoryMaintenanceEvent,
    )

    ledger = MemoryMaintenanceAccountingService()
    event = MemoryMaintenanceEvent(
        "evt-1", "memory-1", MaintenanceEventType.REFRESHED, 2.5, NOW, "audit-1"
    )
    assert ledger.record(event)
    assert not ledger.record(event)
    assert ledger.actual_cost("memory-1", NOW - timedelta(days=1), NOW + timedelta(days=1)) == 2.5


def test_mechanism_traceability_uses_exact_seven_fields_and_does_not_claim_b5():
    from supply_chain_agent.mechanisms.b1 import B1_TRACE
    from supply_chain_agent.mechanisms.b2 import B2_TRACE
    from supply_chain_agent.mechanisms.b3 import B3_TRACE
    from supply_chain_agent.mechanisms.b4 import B4_TRACE
    from supply_chain_agent.mechanisms.b6 import B6_TRACE
    from supply_chain_agent.mechanisms.common import MechanismId

    assert {item.value for item in MechanismId} == {"B1", "B2", "B3", "B4", "B6"}
    for trace in (B1_TRACE, B2_TRACE, B3_TRACE, B4_TRACE, B6_TRACE):
        assert set(trace.as_fields()) == {"S", "C", "T", "P", "F", "L", "R"}
        assert all(value.strip() for value in trace.as_fields().values())
