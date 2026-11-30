from __future__ import annotations

import hashlib
from datetime import UTC, datetime

import pytest

from supply_chain_agent.evaluation.feedback_gate import (
    B3CoalitionFeedbackEvaluationGate,
    FeedbackGateDisposition,
    HoldoutObservation,
    VerifiedCoalitionOutcome,
)

TRAINED_AT = datetime(2026, 11, 28, 13, 0, tzinfo=UTC)
EVALUATED_AT = datetime(2026, 11, 29, 13, 0, tzinfo=UTC)


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class AcceptTrainingEvidence:
    def verify(self, outcome: VerifiedCoalitionOutcome, trained_at: datetime) -> bool:
        return (
            outcome.evidence_fingerprint == _sha(f"evidence-{outcome.outcome_id}")
            and outcome.verified_at <= trained_at
        )


class AcceptHoldoutEvidence:
    def verify(self, candidate, observation: HoldoutObservation, evaluated_at: datetime) -> bool:
        return (
            candidate.disposition == "SHADOW"
            and observation.baseline_run_fingerprint != observation.candidate_run_fingerprint
            and evaluated_at >= EVALUATED_AT
        )


TRAINING_VERIFIER = AcceptTrainingEvidence()
HOLDOUT_VERIFIER = AcceptHoldoutEvidence()


def _outcomes() -> tuple[VerifiedCoalitionOutcome, ...]:
    return tuple(
        VerifiedCoalitionOutcome(
            f"outcome-{i}",
            "scope-a",
            _sha(f"train-unit-{i % 3}"),
            _sha("coalition-preference-a"),
            "USEFUL" if i % 2 == 0 else "NEUTRAL",
            f"reviewer-{i}",
            datetime(2026, 11, 28, 12, i, tzinfo=UTC),
            _sha(f"evidence-outcome-{i}"),
        )
        for i in range(6)
    )


def _holdout() -> tuple[HoldoutObservation, ...]:
    return tuple(
        HoldoutObservation(
            f"holdout-{i}",
            _sha(f"holdout-unit-{i}"),
            _sha(f"baseline-run-{i}"),
            _sha(f"candidate-run-{i}"),
            0.2,
            0.6,
            0,
            0,
            10.0,
            10.0,
        )
        for i in range(6)
    )


def _train(gate: B3CoalitionFeedbackEvaluationGate):
    return gate.train_shadow(
        "b3-shadow", 1, _outcomes(), trained_at=TRAINED_AT, verifier=TRAINING_VERIFIER
    )


def _evaluate(gate, candidate, observations):
    return gate.evaluate_holdout(
        candidate, observations, evaluated_at=EVALUATED_AT, verifier=HOLDOUT_VERIFIER
    )


def test_empty_planner_only_corpus_cannot_train_b3_adaptive_feedback() -> None:
    report = B3CoalitionFeedbackEvaluationGate().train_shadow(
        "b3-shadow", 1, (), trained_at=TRAINED_AT, verifier=TRAINING_VERIFIER
    )
    assert report.disposition == FeedbackGateDisposition.NO_VERIFIED_OUTCOME_CORPUS
    assert report.candidate is None
    assert not report.activation_permitted


def test_verified_outcomes_require_separate_holdout_review_before_activation() -> (
    None
):
    gate = B3CoalitionFeedbackEvaluationGate(minimum_holdout_scenarios=5)
    trained = _train(gate)
    assert trained.disposition == FeedbackGateDisposition.SHADOW_CANDIDATE_READY
    assert trained.candidate is not None
    assert trained.candidate.disposition == "SHADOW"

    evaluated = _evaluate(gate, trained.candidate, _holdout())
    assert (
        evaluated.disposition == FeedbackGateDisposition.ELIGIBLE_FOR_INDEPENDENT_ACTIVATION_REVIEW
    )
    assert evaluated.activation_permitted is False
    assert evaluated.holdout_count == 6


def test_feedback_gate_rejects_training_holdout_experiment_unit_overlap() -> None:
    gate = B3CoalitionFeedbackEvaluationGate()
    candidate = _train(gate).candidate
    assert candidate is not None
    observations = list(_holdout())
    observations[0] = HoldoutObservation(
        "holdout-0",
        _sha("train-unit-1"),
        _sha("baseline-run-0"),
        _sha("candidate-run-0"),
        0.2,
        0.6,
        0,
        0,
        10.0,
        10.0,
    )
    with pytest.raises(PermissionError, match="overlap"):
        _evaluate(gate, candidate, observations)


def test_feedback_gate_requires_an_actual_independent_holdout_verifier() -> None:
    gate = B3CoalitionFeedbackEvaluationGate()
    candidate = _train(gate).candidate
    assert candidate is not None
    with pytest.raises(ValueError, match="verifier is required"):
        gate.evaluate_holdout(candidate, _holdout(), evaluated_at=EVALUATED_AT, verifier=None)


def test_feedback_gate_rejects_holdout_evidence_when_verifier_declines_it() -> None:
    class RejectingVerifier:
        def verify(self, candidate, observation, evaluated_at):
            return False

    gate = B3CoalitionFeedbackEvaluationGate()
    candidate = _train(gate).candidate
    assert candidate is not None
    with pytest.raises(PermissionError, match="authoritative verification"):
        gate.evaluate_holdout(
            candidate, _holdout(), evaluated_at=EVALUATED_AT, verifier=RejectingVerifier()
        )


def test_feedback_gate_requires_an_actual_training_evidence_verifier() -> None:
    gate = B3CoalitionFeedbackEvaluationGate()
    with pytest.raises(ValueError, match="verifier is required"):
        gate.train_shadow("b3-shadow", 1, _outcomes(), trained_at=TRAINED_AT, verifier=None)


def test_feedback_gate_rejects_training_outcomes_not_verified_by_trusted_verifier() -> None:
    class RejectingVerifier:
        def verify(self, outcome, trained_at):
            return False

    gate = B3CoalitionFeedbackEvaluationGate()
    with pytest.raises(PermissionError, match="independent verification"):
        gate.train_shadow(
            "b3-shadow", 1, _outcomes(), trained_at=TRAINED_AT, verifier=RejectingVerifier()
        )


def test_feedback_gate_rejects_nonfinite_or_identical_paired_holdout_records() -> None:
    with pytest.raises(ValueError, match="finite"):
        HoldoutObservation(
            "holdout",
            _sha("unit"),
            _sha("baseline"),
            _sha("candidate"),
            float("nan"),
            0.0,
            0,
            0,
            10.0,
            10.0,
        )
    with pytest.raises(ValueError, match="must differ"):
        HoldoutObservation(
            "holdout",
            _sha("unit"),
            _sha("same-run"),
            _sha("same-run"),
            0.2,
            0.6,
            0,
            0,
            10.0,
            10.0,
        )
