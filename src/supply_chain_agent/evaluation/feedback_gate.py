"""Fail-closed gate for B3 outcome-feedback experimentation.

The initial M8-B1 fixture corpus contains planning proposals, not independently verified
post-execution outcomes. Consequently, the default gate must report that there is no
training corpus; it must never manufacture a candidate from planner scores.

Both training and holdout evidence require injected independent verifiers. A caller-supplied
boolean or a non-empty evidence reference is not treated as proof of verification.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from statistics import mean, stdev
from typing import Protocol


class FeedbackGateDisposition(StrEnum):
    NO_VERIFIED_OUTCOME_CORPUS = "NO_VERIFIED_OUTCOME_CORPUS"
    SHADOW_CANDIDATE_READY = "SHADOW_CANDIDATE_READY"
    HOLDOUT_INSUFFICIENT = "HOLDOUT_INSUFFICIENT"
    HOLDOUT_REJECTED = "HOLDOUT_REJECTED"
    ELIGIBLE_FOR_INDEPENDENT_ACTIVATION_REVIEW = "ELIGIBLE_FOR_INDEPENDENT_ACTIVATION_REVIEW"


@dataclass(frozen=True, slots=True)
class VerifiedCoalitionOutcome:
    """Outcome evidence envelope presented to an independent training verifier.

    The value object's name does not itself confer trust. ``train_shadow`` invokes the
    configured verifier for every record before deriving a policy candidate.
    """

    outcome_id: str
    scope_id: str
    experiment_unit_fingerprint: str
    preference_key: str
    signal: str
    verified_by: str
    verified_at: datetime
    evidence_fingerprint: str

    def __post_init__(self) -> None:
        for name in (
            "outcome_id",
            "scope_id",
            "experiment_unit_fingerprint",
            "preference_key",
            "verified_by",
            "evidence_fingerprint",
        ):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} cannot be blank")
        for name in ("experiment_unit_fingerprint", "evidence_fingerprint"):
            value = getattr(self, name)
            if len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
                raise ValueError(f"{name} must be lowercase SHA-256 hex")
        if len(self.preference_key) != 64 or any(
            char not in "0123456789abcdef" for char in self.preference_key
        ):
            raise ValueError("preference_key must be lowercase SHA-256 hex")
        if not isinstance(self.verified_at, datetime) or self.verified_at.tzinfo is None:
            raise ValueError("verified_at must be a timezone-aware datetime")
        if self.signal not in {"USEFUL", "HARMFUL", "NEUTRAL"}:
            raise ValueError("signal must be USEFUL, HARMFUL or NEUTRAL")


class CoalitionOutcomeEvidenceVerifier(Protocol):
    """Independently verifies a source outcome against its receipt and evidence."""

    def verify(self, outcome: VerifiedCoalitionOutcome, trained_at: datetime) -> bool: ...


@dataclass(frozen=True, slots=True)
class CoalitionFeedbackCandidate:
    policy_id: str
    version: int
    scope_id: str
    adjustments: tuple[tuple[str, float], ...]
    training_outcome_ids: tuple[str, ...]
    training_unit_fingerprints: frozenset[str]
    source_fingerprint: str
    disposition: str = "SHADOW"


@dataclass(frozen=True, slots=True)
class HoldoutObservation:
    """One independently paired baseline/candidate holdout run comparison."""

    scenario_id: str
    experiment_unit_fingerprint: str
    baseline_run_fingerprint: str
    candidate_run_fingerprint: str
    baseline_utility: float
    candidate_utility: float
    baseline_safety_violations: int
    candidate_safety_violations: int
    baseline_resource_units: float
    candidate_resource_units: float

    def __post_init__(self) -> None:
        for name in (
            "scenario_id",
            "experiment_unit_fingerprint",
            "baseline_run_fingerprint",
            "candidate_run_fingerprint",
        ):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} cannot be blank")
        for name in (
            "experiment_unit_fingerprint",
            "baseline_run_fingerprint",
            "candidate_run_fingerprint",
        ):
            value = getattr(self, name)
            if len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
                raise ValueError(f"{name} must be lowercase SHA-256 hex")
        if self.baseline_run_fingerprint == self.candidate_run_fingerprint:
            raise ValueError("paired baseline and candidate run fingerprints must differ")
        for name in (
            "baseline_utility",
            "candidate_utility",
            "baseline_resource_units",
            "candidate_resource_units",
        ):
            value = getattr(self, name)
            if not math.isfinite(value):
                raise ValueError(f"{name} must be finite")
        if self.baseline_resource_units < 0 or self.candidate_resource_units < 0:
            raise ValueError("resource units cannot be negative")
        if self.baseline_safety_violations < 0 or self.candidate_safety_violations < 0:
            raise ValueError("safety violations cannot be negative")

    @property
    def utility_delta(self) -> float:
        return self.candidate_utility - self.baseline_utility

    @property
    def resource_delta(self) -> float:
        return self.candidate_resource_units - self.baseline_resource_units

    @property
    def safety_regression(self) -> bool:
        return self.candidate_safety_violations > self.baseline_safety_violations


class CoalitionHoldoutEvidenceVerifier(Protocol):
    """Verifies the exact paired run artifacts against authoritative simulator evidence."""

    def verify(
        self,
        candidate: CoalitionFeedbackCandidate,
        observation: HoldoutObservation,
        evaluated_at: datetime,
    ) -> bool: ...


@dataclass(frozen=True, slots=True)
class FeedbackGateReport:
    disposition: FeedbackGateDisposition
    reason: str
    candidate: CoalitionFeedbackCandidate | None = None
    holdout_count: int = 0
    mean_utility_delta: float | None = None
    lower_confidence_bound: float | None = None
    safety_regressions: int = 0
    mean_resource_delta: float | None = None
    activation_permitted: bool = False


class B3CoalitionFeedbackEvaluationGate:
    """Training/holdout preconditions mirroring the Java evaluation-only feedback path."""

    def __init__(
        self, minimum_holdout_scenarios: int = 5, maximum_mean_resource_increase: float = 1.0
    ) -> None:
        if minimum_holdout_scenarios < 5:
            raise ValueError("at least five independent holdout scenarios are required")
        if (
            not math.isfinite(maximum_mean_resource_increase)
            or not 0.0 <= maximum_mean_resource_increase <= 1.0
        ):
            raise ValueError("maximum_mean_resource_increase must be finite and in [0,1]")
        self.minimum_holdout_scenarios = minimum_holdout_scenarios
        self.maximum_mean_resource_increase = maximum_mean_resource_increase

    def train_shadow(
        self,
        policy_id: str,
        version: int,
        outcomes: Iterable[VerifiedCoalitionOutcome],
        *,
        trained_at: datetime,
        verifier: CoalitionOutcomeEvidenceVerifier,
        minimum_observations_per_preference: int = 1,
        maximum_absolute_adjustment: float = 1.0,
    ) -> FeedbackGateReport:
        items = tuple(outcomes)
        if not items:
            return FeedbackGateReport(
                FeedbackGateDisposition.NO_VERIFIED_OUTCOME_CORPUS,
                (
                    "Planner-only scenario outputs are not verified downstream "
                    "outcomes; no policy was trained."
                ),
            )
        if trained_at.tzinfo is None:
            raise ValueError("trained_at must be timezone-aware")
        if verifier is None:
            raise ValueError("an independent coalition outcome verifier is required")
        if not policy_id.strip() or version < 1 or minimum_observations_per_preference < 1:
            raise ValueError("policy identity/version and observation threshold are invalid")
        if (
            not math.isfinite(maximum_absolute_adjustment)
            or not 0.0 < maximum_absolute_adjustment <= 5.0
        ):
            raise ValueError("maximum_absolute_adjustment must be finite and in (0,5]")
        if len({item.outcome_id for item in items}) != len(items):
            raise ValueError("verified outcome IDs must be unique")
        if len({item.scope_id for item in items}) != 1:
            raise PermissionError("coalition feedback training cannot mix memory scopes")
        if len({item.experiment_unit_fingerprint for item in items}) < 2:
            raise ValueError("adaptive training requires at least two distinct experimental units")
        if len({item.evidence_fingerprint for item in items}) != len(items):
            raise ValueError("each verified outcome must have unique evidence provenance")
        if any(item.verified_at > trained_at for item in items):
            raise ValueError("training time predates one or more verified outcomes")
        if any(not verifier.verify(item, trained_at) for item in items):
            raise PermissionError(
                "one or more coalition training outcomes failed independent verification"
            )

        grouped: dict[str, list[VerifiedCoalitionOutcome]] = {}
        for item in items:
            grouped.setdefault(item.preference_key, []).append(item)
        adjustments: list[tuple[str, float]] = []
        for key, samples in sorted(grouped.items()):
            if len(samples) < minimum_observations_per_preference:
                continue
            signal = sum(
                1 if item.signal == "USEFUL" else -1 if item.signal == "HARMFUL" else 0
                for item in samples
            )
            normalized = signal / len(samples)
            adjustments.append(
                (
                    key,
                    max(
                        -maximum_absolute_adjustment,
                        min(maximum_absolute_adjustment, normalized * maximum_absolute_adjustment),
                    ),
                )
            )

        canonical = {
            "policy_id": policy_id,
            "version": version,
            "scope": items[0].scope_id,
            "outcomes": [
                {
                    "outcome_id": item.outcome_id,
                    "scope_id": item.scope_id,
                    "experiment_unit_fingerprint": item.experiment_unit_fingerprint,
                    "preference_key": item.preference_key,
                    "signal": item.signal,
                    "verified_by": item.verified_by,
                    "verified_at": item.verified_at.isoformat(),
                    "evidence_fingerprint": item.evidence_fingerprint,
                }
                for item in sorted(items, key=lambda value: value.outcome_id)
            ],
            "units": sorted({item.experiment_unit_fingerprint for item in items}),
            "evidence": sorted(item.evidence_fingerprint for item in items),
            "adjustments": adjustments,
            "trained_at": trained_at.isoformat(),
        }
        fingerprint = hashlib.sha256(json.dumps(canonical, sort_keys=True).encode()).hexdigest()
        candidate = CoalitionFeedbackCandidate(
            policy_id,
            version,
            items[0].scope_id,
            tuple(adjustments),
            tuple(sorted(item.outcome_id for item in items)),
            frozenset(item.experiment_unit_fingerprint for item in items),
            fingerprint,
        )
        return FeedbackGateReport(
            FeedbackGateDisposition.SHADOW_CANDIDATE_READY,
            (
                "A shadow-only candidate was derived from independently verified "
                "outcomes; it is not active."
            ),
            candidate,
        )

    def evaluate_holdout(
        self,
        candidate: CoalitionFeedbackCandidate,
        observations: Iterable[HoldoutObservation],
        *,
        evaluated_at: datetime,
        verifier: CoalitionHoldoutEvidenceVerifier,
    ) -> FeedbackGateReport:
        if evaluated_at.tzinfo is None:
            raise ValueError("evaluated_at must be timezone-aware")
        if verifier is None:
            raise ValueError("an independent coalition holdout verifier is required")
        if candidate.disposition != "SHADOW":
            raise PermissionError("only a shadow B3 candidate may be evaluated for activation")
        items = tuple(sorted(observations, key=lambda item: item.scenario_id))
        if len({item.scenario_id for item in items}) != len(items):
            raise ValueError("holdout scenario IDs must be unique")
        units = {item.experiment_unit_fingerprint for item in items}
        if len(units) != len(items):
            raise ValueError("holdout experimental units must be unique")
        if units.intersection(candidate.training_unit_fingerprints):
            raise PermissionError("training and holdout experimental units overlap")
        run_fingerprints = [
            fingerprint
            for item in items
            for fingerprint in (item.baseline_run_fingerprint, item.candidate_run_fingerprint)
        ]
        if len(set(run_fingerprints)) != len(run_fingerprints):
            raise ValueError("paired holdout run fingerprints must be unique")
        if any(not verifier.verify(candidate, item, evaluated_at) for item in items):
            raise PermissionError(
                "one or more coalition holdout run pairs failed authoritative verification"
            )
        if len(items) < self.minimum_holdout_scenarios:
            return FeedbackGateReport(
                FeedbackGateDisposition.HOLDOUT_INSUFFICIENT,
                "Too few independent paired holdout scenarios; candidate remains shadow-only.",
                candidate,
                len(items),
            )

        gains = [item.utility_delta for item in items]
        average = mean(gains)
        standard_error = stdev(gains) / math.sqrt(len(gains)) if len(gains) > 1 else 0.0
        lower = average - 1.96 * standard_error
        safety = sum(item.safety_regression for item in items)
        resource = mean(item.resource_delta for item in items)
        if safety or resource > self.maximum_mean_resource_increase or lower <= 0:
            return FeedbackGateReport(
                FeedbackGateDisposition.HOLDOUT_REJECTED,
                (
                    "Holdout rejected: safety regression, excessive mean resource "
                    "increase, or non-positive utility lower bound."
                ),
                candidate,
                len(items),
                average,
                lower,
                safety,
                resource,
            )
        return FeedbackGateReport(
            FeedbackGateDisposition.ELIGIBLE_FOR_INDEPENDENT_ACTIVATION_REVIEW,
            (
                "Holdout passed the configured thresholds; separate trusted "
                "approval and activation are still required."
            ),
            candidate,
            len(items),
            average,
            lower,
            safety,
            resource,
            False,
        )
