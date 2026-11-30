"""B1 activation-aware memory selection, maintenance accounting and verified-use features.

The recency/frequency and latency equations are explicit engineering approximations, not paper-exact
reproductions. Task-specific downstream utility remains an adapter-supplied value.
"""

from __future__ import annotations

import math
import threading
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from types import MappingProxyType
from typing import Protocol

from ...memory.common import MemoryScopeId, require_aware, require_text
from ..common import DownstreamOutcomeSignal, MechanismTraceability

B1_TRACE = MechanismTraceability(
    state=(
        "Typed M2 memory candidates plus access history, cue associations, "
        "task-scale downstream utility, latency and maintenance estimates."
    ),
    control=(
        "B1RetrievalSelector ranks and admits candidates; trusted adapters "
        "provide candidate features."
    ),
    trigger="After exact M2 retrieval and before B3 workspace admission.",
    persistence=(
        "M2 memory and versioned B1 feature state/learning events have "
        "scope-bound PostgreSQL repositories; the selector remains "
        "independently usable with in-memory test adapters."
    ),
    failure=(
        "Reject scope mismatch, duplicate IDs, invalid scores and "
        "non-finite feedback; enforce count and context budgets."
    ),
    learning=(
        "Access and independently verified downstream outcomes update "
        "bounded feature statistics; normalized outcome statistics never "
        "replace task-specific candidate utility."
    ),
    resources=(
        "Candidate count, context units, predicted cognitive latency, "
        "measured infrastructure latency and estimated maintenance cost."
    ),
)


class B1MemoryKind(StrEnum):
    WORKING = "WORKING"
    EPISODIC = "EPISODIC"
    SEMANTIC = "SEMANTIC"
    PROCEDURAL = "PROCEDURAL"


@dataclass(frozen=True, slots=True)
class B1MemoryCandidateReference:
    kind: B1MemoryKind
    scope_id: MemoryScopeId
    item_id: str
    item_version: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "item_id", require_text(self.item_id, "item_id"))
        if (
            not isinstance(self.item_version, int)
            or isinstance(self.item_version, bool)
            or self.item_version < 0
        ):
            raise ValueError("item_version must be a nonnegative integer")

    @property
    def candidate_id(self) -> str:
        return f"{self.kind.value.lower()}:{self.item_id}:{self.item_version}"

    @property
    def memory_reference(self) -> str:
        return f"{self.kind.value.lower()}:{self.item_id}@{self.item_version}"


@dataclass(frozen=True, slots=True)
class MaintenanceProfile:
    admission_validation_cost: float
    refresh_cost: float
    recurring_cost_per_day: float
    refresh_interval: timedelta
    last_maintained_at: datetime

    def __post_init__(self) -> None:
        for name in ("admission_validation_cost", "refresh_cost", "recurring_cost_per_day"):
            value = getattr(self, name)
            if not math.isfinite(value) or value < 0:
                raise ValueError(f"{name} must be finite and nonnegative")
        if self.refresh_interval <= timedelta(0):
            raise ValueError("refresh_interval must be positive")
        require_aware(self.last_maintained_at, "last_maintained_at")

    def estimate_cost(self, at: datetime, horizon: timedelta) -> float:
        require_aware(at, "at")
        if horizon < timedelta(0):
            raise ValueError("maintenance horizon cannot be negative")
        if self.last_maintained_at > at:
            raise ValueError("last_maintained_at cannot be in the future")
        refresh_due = self.last_maintained_at + self.refresh_interval <= at
        days = horizon.total_seconds() / 86_400.0
        return (
            self.admission_validation_cost
            + (self.refresh_cost if refresh_due else 0.0)
            + self.recurring_cost_per_day * days
        )


@dataclass(frozen=True, slots=True)
class B1MemoryCandidate:
    candidate_id: str
    scope_id: MemoryScopeId
    kind: B1MemoryKind
    memory_reference: str
    access_history: tuple[datetime, ...]
    cue_association_strengths: Mapping[str, float]
    expected_downstream_utility: float
    context_units: int
    measured_infrastructure_latency: timedelta
    maintenance_profile: MaintenanceProfile

    def __post_init__(self) -> None:
        object.__setattr__(self, "candidate_id", require_text(self.candidate_id, "candidate_id"))
        object.__setattr__(
            self, "memory_reference", require_text(self.memory_reference, "memory_reference")
        )
        history = tuple(self.access_history)
        for timestamp in history:
            require_aware(timestamp, "access_history timestamp")
        object.__setattr__(self, "access_history", history)
        cues: dict[str, float] = {}
        for cue, strength in self.cue_association_strengths.items():
            normalized = require_text(cue, "cue")
            if not math.isfinite(strength) or strength < 0:
                raise ValueError("cue association strengths must be finite and nonnegative")
            cues[normalized] = strength
        object.__setattr__(self, "cue_association_strengths", MappingProxyType(cues))
        if (
            not math.isfinite(self.expected_downstream_utility)
            or self.expected_downstream_utility < 0
        ):
            raise ValueError("expected_downstream_utility must be finite and nonnegative")
        if self.context_units < 1:
            raise ValueError("context_units must be positive")
        if self.measured_infrastructure_latency < timedelta(0):
            raise ValueError("infrastructure latency cannot be negative")


@dataclass(frozen=True, slots=True)
class B1CandidateFeatures:
    """Trusted, task-scale retrieval features supplied by a host-owned adapter."""

    access_history: tuple[datetime, ...]
    cue_association_strengths: Mapping[str, float]
    expected_downstream_utility: float
    context_units: int
    measured_infrastructure_latency: timedelta
    maintenance_profile: MaintenanceProfile


class B1CandidateFeatureProvider(Protocol):
    def features_for(self, reference: B1MemoryCandidateReference) -> B1CandidateFeatures: ...


class B1MemoryCandidateFactory:
    """Adapt exact M2 retrieval results to B1 without modifying memory records."""

    def from_retrieval(
        self,
        expected_scope: MemoryScopeId,
        retrieved: object,
        knowledge_time: datetime,
        feature_provider: B1CandidateFeatureProvider,
    ) -> tuple[B1MemoryCandidate, ...]:
        from ...memory.episodic import EpisodeStatus
        from ...memory.procedural import ProcedureStatus
        from ...memory.retrieval import MemoryRetrievalResult
        from ...memory.semantic import FactStatus

        if not isinstance(retrieved, MemoryRetrievalResult):
            raise TypeError("retrieved must be a MemoryRetrievalResult")
        require_aware(knowledge_time, "knowledge_time")
        candidates: list[B1MemoryCandidate] = []

        def append(reference: B1MemoryCandidateReference) -> None:
            features = feature_provider.features_for(reference)
            if not isinstance(features, B1CandidateFeatures):
                raise TypeError("B1 feature provider must return B1CandidateFeatures")
            candidates.append(
                B1MemoryCandidate(
                    reference.candidate_id,
                    reference.scope_id,
                    reference.kind,
                    reference.memory_reference,
                    features.access_history,
                    features.cue_association_strengths,
                    features.expected_downstream_utility,
                    features.context_units,
                    features.measured_infrastructure_latency,
                    features.maintenance_profile,
                )
            )

        working = retrieved.working_memory
        if working is not None:
            self._require_scope(expected_scope, working.scope_id)
            if working.expires_at <= knowledge_time:
                raise ValueError("expired working memory cannot enter B1 selection")
            append(
                B1MemoryCandidateReference(
                    B1MemoryKind.WORKING,
                    working.scope_id,
                    working.id,
                    working.version,
                )
            )

        for episode in retrieved.verified_episodes:
            self._require_scope(expected_scope, episode.scope_id)
            historically_verified = (
                episode.status in {EpisodeStatus.VERIFIED, EpisodeStatus.SUPERSEDED}
                and episode.verified_at is not None
                and episode.verified_at <= knowledge_time
                and (
                    episode.status != EpisodeStatus.SUPERSEDED
                    or episode.superseded_at is not None
                    and knowledge_time < episode.superseded_at
                )
            )
            if not historically_verified:
                raise ValueError("episode was not verified at requested knowledge time")
            append(
                B1MemoryCandidateReference(
                    B1MemoryKind.EPISODIC,
                    episode.scope_id,
                    episode.id,
                    episode.version,
                )
            )

        for fact in retrieved.active_semantic_facts:
            self._require_scope(expected_scope, fact.scope_id)
            historically_active = (
                fact.status in {FactStatus.ACTIVE, FactStatus.SUPERSEDED}
                and fact.activated_at is not None
                and fact.activated_at <= knowledge_time
                and (
                    fact.status != FactStatus.SUPERSEDED
                    or fact.superseded_at is not None
                    and knowledge_time < fact.superseded_at
                )
            )
            if not historically_active:
                raise ValueError("semantic fact was not active at requested knowledge time")
            append(
                B1MemoryCandidateReference(
                    B1MemoryKind.SEMANTIC,
                    fact.scope_id,
                    fact.id,
                    fact.revision,
                )
            )

        for procedure in retrieved.active_procedures:
            self._require_scope(expected_scope, procedure.scope_id)
            historically_active = (
                procedure.status in {ProcedureStatus.ACTIVE, ProcedureStatus.RETIRED}
                and procedure.activated_at is not None
                and procedure.activated_at <= knowledge_time
                and (
                    procedure.status != ProcedureStatus.RETIRED
                    or procedure.retired_at is not None
                    and knowledge_time < procedure.retired_at
                )
            )
            if not historically_active:
                raise ValueError("procedure was not active at requested knowledge time")
            append(
                B1MemoryCandidateReference(
                    B1MemoryKind.PROCEDURAL,
                    procedure.scope_id,
                    procedure.id,
                    procedure.lifecycle_revision,
                )
            )
        return tuple(candidates)

    @staticmethod
    def _require_scope(expected: MemoryScopeId, actual: MemoryScopeId) -> None:
        if expected != actual:
            raise PermissionError("retrieved memory item belongs to a different scope")


@dataclass(frozen=True, slots=True)
class ActivationInput:
    access_history: tuple[datetime, ...]
    cue_associations: Mapping[str, float]
    query_cues: frozenset[str]
    evaluated_at: datetime

    def __post_init__(self) -> None:
        require_aware(self.evaluated_at, "evaluated_at")
        for item in self.access_history:
            require_aware(item, "access history")
        object.__setattr__(self, "access_history", tuple(self.access_history))
        object.__setattr__(self, "cue_associations", MappingProxyType(dict(self.cue_associations)))
        object.__setattr__(
            self, "query_cues", frozenset(require_text(cue, "query cue") for cue in self.query_cues)
        )


@dataclass(frozen=True, slots=True)
class ActivationEstimate:
    base_level: float
    associative_strength: float
    total_activation: float

    def __post_init__(self) -> None:
        if not all(
            math.isfinite(value)
            for value in (self.base_level, self.associative_strength, self.total_activation)
        ):
            raise ValueError("activation estimates must be finite")


class RecencyFrequencyActivationEstimator:
    """Configurable recency/frequency activation approximation with associative cue strength."""

    def __init__(
        self,
        decay: float = 0.5,
        association_weight: float = 1.0,
        empty_history_activation: float = -2.0,
    ) -> None:
        if not math.isfinite(decay) or not 0 < decay <= 1:
            raise ValueError("decay must be in (0, 1]")
        if not math.isfinite(association_weight) or association_weight < 0:
            raise ValueError("association_weight must be finite and nonnegative")
        if not math.isfinite(empty_history_activation):
            raise ValueError("empty_history_activation must be finite")
        self._decay = decay
        self._association_weight = association_weight
        self._empty_history_activation = empty_history_activation

    def estimate(self, inputs: ActivationInput) -> ActivationEstimate:
        strength = 0.0
        for access in inputs.access_history:
            age_days = max((inputs.evaluated_at - access).total_seconds() / 86_400.0, 0.0)
            strength += (age_days + 1.0) ** (-self._decay)
        base = self._empty_history_activation if strength == 0 else math.log(strength)
        associative = (
            sum(inputs.cue_associations.get(cue, 0.0) for cue in inputs.query_cues)
            * self._association_weight
        )
        return ActivationEstimate(base, associative, base + associative)


class ExponentialActivationLatencyModel:
    """Predicted cognitive retrieval latency; intentionally separate from measured I/O latency."""

    def __init__(
        self,
        scale_millis: float = 1_000.0,
        activation_decay: float = 0.5,
        minimum_millis: int = 5,
        maximum_millis: int = 5_000,
    ) -> None:
        if not math.isfinite(scale_millis) or scale_millis <= 0:
            raise ValueError("scale_millis must be positive")
        if not math.isfinite(activation_decay) or activation_decay <= 0:
            raise ValueError("activation_decay must be positive")
        if minimum_millis < 0 or maximum_millis < max(1, minimum_millis):
            raise ValueError("invalid latency bounds")
        self._scale = scale_millis
        self._decay = activation_decay
        self._minimum = minimum_millis
        self._maximum = maximum_millis

    def predict(self, activation: ActivationEstimate) -> timedelta:
        estimate = self._scale * math.exp(-self._decay * activation.total_activation)
        bounded = max(self._minimum, min(self._maximum, round(estimate)))
        return timedelta(milliseconds=bounded)


@dataclass(frozen=True, slots=True)
class B1ScoringPolicy:
    minimum_accessibility_probability: float = 0.05
    cognitive_latency_penalty_per_millisecond: float = 0.001
    infrastructure_latency_penalty_per_millisecond: float = 0.001
    minimum_net_utility: float = 0.0

    def __post_init__(self) -> None:
        if not 0 <= self.minimum_accessibility_probability <= 1:
            raise ValueError("minimum accessibility probability must be in [0,1]")
        for name in (
            "cognitive_latency_penalty_per_millisecond",
            "infrastructure_latency_penalty_per_millisecond",
        ):
            value = getattr(self, name)
            if not math.isfinite(value) or value < 0:
                raise ValueError(f"{name} must be finite and nonnegative")
        if not math.isfinite(self.minimum_net_utility):
            raise ValueError("minimum_net_utility must be finite")


@dataclass(frozen=True, slots=True)
class B1SelectionRequest:
    scope_id: MemoryScopeId
    query_cues: frozenset[str]
    evaluated_at: datetime
    context_budget_units: int
    maximum_candidates: int
    maintenance_horizon: timedelta
    policy: B1ScoringPolicy
    minimum_distinct_memory_kinds: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "query_cues", frozenset(require_text(cue, "query cue") for cue in self.query_cues)
        )
        require_aware(self.evaluated_at, "evaluated_at")
        if self.context_budget_units < 1 or self.maximum_candidates < 1:
            raise ValueError("B1 count and context budgets must be positive")
        if self.maintenance_horizon < timedelta(0):
            raise ValueError("maintenance_horizon cannot be negative")
        if not 0 <= self.minimum_distinct_memory_kinds <= len(B1MemoryKind):
            raise ValueError("minimum_distinct_memory_kinds is outside the four memory types")


@dataclass(frozen=True, slots=True)
class B1CandidateScore:
    candidate_id: str
    activation: float
    accessibility_probability: float
    predicted_cognitive_latency: timedelta
    measured_infrastructure_latency: timedelta
    expected_downstream_utility: float
    estimated_maintenance_cost: float
    net_utility: float
    context_units: int
    selected: bool


@dataclass(frozen=True, slots=True)
class B1SelectionResult:
    selected_candidates: tuple[B1MemoryCandidate, ...]
    scores: tuple[B1CandidateScore, ...]
    used_context_units: int
    context_budget_units: int
    required_distinct_memory_kinds: int
    achieved_distinct_memory_kinds: int
    traceability: MechanismTraceability = B1_TRACE


class B1RetrievalSelector:
    def __init__(
        self,
        activation_estimator: RecencyFrequencyActivationEstimator,
        latency_model: ExponentialActivationLatencyModel,
        outcome_adjustment: Callable[[str, str], float] | None = None,
    ) -> None:
        self._activation_estimator = activation_estimator
        self._latency_model = latency_model
        self._outcome_adjustment = outcome_adjustment or (lambda _scope, _candidate: 0.0)

    def select(
        self, request: B1SelectionRequest, candidates: Sequence[B1MemoryCandidate]
    ) -> B1SelectionResult:
        raw: list[B1CandidateScore] = []
        by_id: dict[str, B1MemoryCandidate] = {}
        for candidate in candidates:
            if candidate.scope_id != request.scope_id:
                raise PermissionError("B1 candidate scope does not match request scope")
            if candidate.candidate_id in by_id:
                raise ValueError(f"duplicate B1 candidate ID: {candidate.candidate_id}")
            activation = self._activation_estimator.estimate(
                ActivationInput(
                    candidate.access_history,
                    candidate.cue_association_strengths,
                    request.query_cues,
                    request.evaluated_at,
                )
            )
            probability = 1.0 / (
                1.0 + math.exp(-max(-40.0, min(40.0, activation.total_activation)))
            )
            cognitive_latency = self._latency_model.predict(activation)
            maintenance = candidate.maintenance_profile.estimate_cost(
                request.evaluated_at, request.maintenance_horizon
            )
            cognitive_ms = cognitive_latency.total_seconds() * 1_000.0
            infrastructure_ms = candidate.measured_infrastructure_latency.total_seconds() * 1_000.0
            adjustment = self._outcome_adjustment(candidate.scope_id.value, candidate.candidate_id)
            if not math.isfinite(adjustment) or abs(adjustment) > 5.0:
                raise PermissionError(
                    "B1 outcome adjustment is non-finite or exceeds its safety bound"
                )
            net = (
                probability * candidate.expected_downstream_utility
                - cognitive_ms * request.policy.cognitive_latency_penalty_per_millisecond
                - infrastructure_ms * request.policy.infrastructure_latency_penalty_per_millisecond
                - maintenance
                + adjustment
            )
            if not math.isfinite(net):
                raise ArithmeticError("B1 score is not finite")
            raw.append(
                B1CandidateScore(
                    candidate.candidate_id,
                    activation.total_activation,
                    probability,
                    cognitive_latency,
                    candidate.measured_infrastructure_latency,
                    candidate.expected_downstream_utility,
                    maintenance,
                    net,
                    candidate.context_units,
                    False,
                )
            )
            by_id[candidate.candidate_id] = candidate

        raw.sort(key=lambda item: (-item.net_utility, item.candidate_id))
        chosen: list[B1MemoryCandidate] = []
        chosen_ids: set[str] = set()
        chosen_kinds: set[B1MemoryKind] = set()
        used = 0

        def eligible(score: B1CandidateScore) -> bool:
            return (
                score.accessibility_probability >= request.policy.minimum_accessibility_probability
                and score.net_utility > request.policy.minimum_net_utility
                and score.context_units <= request.context_budget_units - used
            )

        # Satisfy a governance diversity floor before filling remaining slots.
        for score in raw:
            if (
                len(chosen) >= request.maximum_candidates
                or len(chosen_kinds) >= request.minimum_distinct_memory_kinds
            ):
                break
            candidate = by_id[score.candidate_id]
            if candidate.kind in chosen_kinds or not eligible(score):
                continue
            chosen.append(candidate)
            chosen_ids.add(candidate.candidate_id)
            chosen_kinds.add(candidate.kind)
            used += candidate.context_units
        for score in raw:
            if len(chosen) >= request.maximum_candidates:
                break
            if score.candidate_id in chosen_ids or not eligible(score):
                continue
            candidate = by_id[score.candidate_id]
            chosen.append(candidate)
            chosen_ids.add(candidate.candidate_id)
            chosen_kinds.add(candidate.kind)
            used += candidate.context_units
        scores = tuple(
            B1CandidateScore(
                item.candidate_id,
                item.activation,
                item.accessibility_probability,
                item.predicted_cognitive_latency,
                item.measured_infrastructure_latency,
                item.expected_downstream_utility,
                item.estimated_maintenance_cost,
                item.net_utility,
                item.context_units,
                item.candidate_id in chosen_ids,
            )
            for item in raw
        )
        return B1SelectionResult(
            tuple(chosen),
            scores,
            used,
            request.context_budget_units,
            request.minimum_distinct_memory_kinds,
            len(chosen_kinds),
        )


@dataclass(frozen=True, slots=True)
class B1MemoryFeatureState:
    reference: B1MemoryCandidateReference
    access_history: tuple[datetime, ...] = ()
    verified_use_history: tuple[datetime, ...] = ()
    cue_association_strengths: Mapping[str, float] = field(default_factory=dict)
    normalized_outcome_utility: float = 0.5
    useful_outcomes: int = 0
    harmful_outcomes: int = 0
    neutral_outcomes: int = 0
    applied_outcome_keys: frozenset[str] = frozenset()
    applied_access_event_keys: frozenset[str] = frozenset()
    revision: int = 0
    updated_at: datetime = datetime(1970, 1, 1, tzinfo=UTC)

    def __post_init__(self) -> None:
        if len(self.access_history) > 64 or len(self.verified_use_history) > 64:
            raise ValueError("B1 histories are bounded to 64 timestamps")
        for timestamp in (*self.access_history, *self.verified_use_history):
            require_aware(timestamp, "B1 history timestamp")
        cues = dict(self.cue_association_strengths)
        for cue, strength in cues.items():
            require_text(cue, "cue")
            if not math.isfinite(strength) or not 0 <= strength <= 1:
                raise ValueError("learned cue strengths must be in [0,1]")
        object.__setattr__(self, "cue_association_strengths", MappingProxyType(cues))
        if (
            not math.isfinite(self.normalized_outcome_utility)
            or not 0 <= self.normalized_outcome_utility <= 1
        ):
            raise ValueError("normalized outcome utility must be in [0,1]")
        if (
            min(self.useful_outcomes, self.harmful_outcomes, self.neutral_outcomes, self.revision)
            < 0
        ):
            raise ValueError("B1 feature counters cannot be negative")
        require_aware(self.updated_at, "updated_at")

    @classmethod
    def empty(cls, reference: B1MemoryCandidateReference, at: datetime) -> B1MemoryFeatureState:
        require_aware(at, "at")
        return cls(reference=reference, updated_at=at)

    def record_access(
        self, event_key: str, cues: Iterable[str], at: datetime
    ) -> B1MemoryFeatureState:
        key = require_text(event_key, "event_key")
        require_aware(at, "at")
        if key in self.applied_access_event_keys:
            return self
        if at < self.updated_at:
            raise ValueError("B1 access event time cannot move backwards")
        history = (*self.access_history, at)[-64:]
        associations = dict(self.cue_association_strengths)
        for cue in cues:
            associations.setdefault(require_text(cue, "cue"), 0.5)
        return B1MemoryFeatureState(
            self.reference,
            history,
            self.verified_use_history,
            associations,
            self.normalized_outcome_utility,
            self.useful_outcomes,
            self.harmful_outcomes,
            self.neutral_outcomes,
            self.applied_outcome_keys,
            self.applied_access_event_keys | {key},
            self.revision + 1,
            at,
        )

    def apply_verified_outcome(
        self, outcome_key: str, signal: DownstreamOutcomeSignal, cues: Iterable[str], at: datetime
    ) -> B1MemoryFeatureState:
        key = require_text(outcome_key, "outcome_key")
        require_aware(at, "at")
        if key in self.applied_outcome_keys:
            return self
        if at < self.updated_at:
            raise ValueError("B1 outcome time cannot move backwards")
        reward = {
            DownstreamOutcomeSignal.USEFUL: 1.0,
            DownstreamOutcomeSignal.HARMFUL: 0.0,
            DownstreamOutcomeSignal.NEUTRAL: 0.5,
        }[signal]
        normalized = (
            reward
            if not self.applied_outcome_keys
            else 0.8 * self.normalized_outcome_utility + 0.2 * reward
        )
        associations = dict(self.cue_association_strengths)
        delta = {
            DownstreamOutcomeSignal.USEFUL: 0.1,
            DownstreamOutcomeSignal.HARMFUL: -0.1,
            DownstreamOutcomeSignal.NEUTRAL: 0.0,
        }[signal]
        for cue in cues:
            name = require_text(cue, "cue")
            associations[name] = max(0.0, min(1.0, associations.get(name, 0.5) + delta))
        return B1MemoryFeatureState(
            self.reference,
            self.access_history,
            (*self.verified_use_history, at)[-64:],
            associations,
            normalized,
            self.useful_outcomes + (signal == DownstreamOutcomeSignal.USEFUL),
            self.harmful_outcomes + (signal == DownstreamOutcomeSignal.HARMFUL),
            self.neutral_outcomes + (signal == DownstreamOutcomeSignal.NEUTRAL),
            self.applied_outcome_keys | {key},
            self.applied_access_event_keys,
            self.revision + 1,
            at,
        )


class InMemoryB1MemoryFeatureRepository:
    def __init__(self) -> None:
        self._states: dict[B1MemoryCandidateReference, B1MemoryFeatureState] = {}
        self._lock = threading.RLock()

    def find(self, reference: B1MemoryCandidateReference) -> B1MemoryFeatureState | None:
        with self._lock:
            return self._states.get(reference)

    def save_new(self, state: B1MemoryFeatureState) -> None:
        with self._lock:
            if state.reference in self._states:
                raise MechanismVersionError("B1 feature state already exists")
            self._states[state.reference] = state

    def compare_and_set(
        self,
        reference: B1MemoryCandidateReference,
        expected_revision: int,
        replacement: B1MemoryFeatureState,
    ) -> bool:
        with self._lock:
            current = self._states.get(reference)
            if current is None or current.revision != expected_revision:
                return False
            if replacement.reference != reference or replacement.revision != expected_revision + 1:
                raise ValueError(
                    "B1 replacement must preserve identity and advance exactly one revision"
                )
            self._states[reference] = replacement
            return True


class MechanismVersionError(RuntimeError):
    pass


class B1MemoryFeatureLearningService:
    def __init__(self, repository: InMemoryB1MemoryFeatureRepository) -> None:
        self._repository = repository

    def find(self, reference: B1MemoryCandidateReference) -> B1MemoryFeatureState | None:
        return self._repository.find(reference)

    @staticmethod
    def reference_for(candidate: B1MemoryCandidate) -> B1MemoryCandidateReference:
        # Exact M2 memory reference convention: KIND:item-id@version.
        raw = candidate.memory_reference
        try:
            kind_text, rest = raw.split(":", 1)
            item_id, version_text = rest.rsplit("@", 1)
            kind = B1MemoryKind(kind_text.upper())
            version = int(version_text)
        except (ValueError, TypeError) as error:
            raise ValueError("memory_reference must be KIND:item-id@version") from error
        if kind != candidate.kind or not item_id.strip() or version < 1:
            raise ValueError("memory_reference does not match candidate kind or version")
        return B1MemoryCandidateReference(kind, candidate.scope_id, item_id, version)

    def enrich(
        self, candidates: Sequence[B1MemoryCandidate], at: datetime
    ) -> tuple[B1MemoryCandidate, ...]:
        require_aware(at, "at")
        enriched: list[B1MemoryCandidate] = []
        for candidate in candidates:
            state = self._repository.find(self.reference_for(candidate))
            if state is None or state.revision == 0:
                enriched.append(candidate)
                continue
            history = sorted(
                set((*candidate.access_history, *state.access_history, *state.verified_use_history))
            )[-64:]
            cues = dict(candidate.cue_association_strengths)
            cues.update(state.cue_association_strengths)
            # Critical contract: preserve candidate.expected_downstream_utility exactly. The
            # normalized
            # outcome statistic is a separate B1 feature and has no assumed common business scale.
            enriched.append(
                B1MemoryCandidate(
                    candidate.candidate_id,
                    candidate.scope_id,
                    candidate.kind,
                    candidate.memory_reference,
                    tuple(history),
                    cues,
                    candidate.expected_downstream_utility,
                    candidate.context_units,
                    candidate.measured_infrastructure_latency,
                    candidate.maintenance_profile,
                )
            )
        return tuple(enriched)

    def record_selected(
        self,
        selected: Sequence[B1MemoryCandidate],
        query_cues: Iterable[str],
        execution_id: str,
        evidence_set_id: str,
        at: datetime,
    ) -> None:
        event_base = (
            f"{require_text(execution_id, "execution_id")}|"
            f"{require_text(evidence_set_id, "evidence_set_id")}"
        )
        for candidate in selected:
            self._update(
                self.reference_for(candidate),
                lambda current, candidate=candidate: current.record_access(
                    event_base + "|" + candidate.candidate_id, query_cues, at
                ),
            )

    def apply_verified_outcome(self, verified: object) -> None:
        """Apply only the capability-like output of the B3 verifier; plain reports are rejected."""
        from ..b3 import VerifiedDownstreamOutcomeEvidence

        if not isinstance(verified, VerifiedDownstreamOutcomeEvidence):
            raise PermissionError("B1 learning requires B3-verified downstream outcome evidence")
        outcome = verified.evidence
        for attribution in outcome.memory_attributions:
            if attribution.reference.scope_id != outcome.scope_id:
                raise PermissionError("B1 attribution scope differs from verified B3 outcome")
            self._update(
                attribution.reference,
                lambda current,
                outcome=outcome,
                attribution=attribution: current.apply_verified_outcome(
                    outcome.idempotency_key,
                    outcome.signal,
                    attribution.query_cues,
                    outcome.verified_at,
                ),
            )

    def _update(
        self,
        reference: B1MemoryCandidateReference,
        operation: Callable[[B1MemoryFeatureState], B1MemoryFeatureState],
    ) -> None:
        for _ in range(8):
            existing = self._repository.find(reference)
            current = existing or B1MemoryFeatureState.empty(
                reference, datetime(1970, 1, 1, tzinfo=UTC)
            )
            replacement = operation(current)
            if replacement is current:
                return
            if existing is None:
                try:
                    self._repository.save_new(replacement)
                    return
                except MechanismVersionError:
                    continue
            if self._repository.compare_and_set(reference, current.revision, replacement):
                return
        raise MechanismVersionError("B1 feature state changed concurrently after bounded retries")


class MaintenanceEventType(StrEnum):
    VALIDATED = "VALIDATED"
    REFRESHED = "REFRESHED"
    REINDEXED = "REINDEXED"
    REPAIRED = "REPAIRED"
    EXPIRED = "EXPIRED"
    SUPERSEDED = "SUPERSEDED"


@dataclass(frozen=True, slots=True)
class MemoryMaintenanceEvent:
    event_id: str
    candidate_id: str
    event_type: MaintenanceEventType
    actual_cost: float
    occurred_at: datetime
    audit_reference: str

    def __post_init__(self) -> None:
        for name in ("event_id", "candidate_id", "audit_reference"):
            object.__setattr__(self, name, require_text(getattr(self, name), name))
        if not math.isfinite(self.actual_cost) or self.actual_cost < 0:
            raise ValueError("actual maintenance cost must be finite and nonnegative")
        require_aware(self.occurred_at, "occurred_at")


class MemoryMaintenanceAccountingService:
    def __init__(self) -> None:
        self._events: dict[str, MemoryMaintenanceEvent] = {}
        self._lock = threading.RLock()

    def record(self, event: MemoryMaintenanceEvent) -> bool:
        with self._lock:
            existing = self._events.get(event.event_id)
            if existing is not None:
                if existing != event:
                    raise PermissionError("maintenance event ID conflicts with existing evidence")
                return False
            self._events[event.event_id] = event
            return True

    def actual_cost(self, candidate_id: str, start: datetime, end: datetime) -> float:
        require_aware(start, "start")
        require_aware(end, "end")
        if end < start:
            raise ValueError("end precedes start")
        with self._lock:
            return sum(
                event.actual_cost
                for event in self._events.values()
                if event.candidate_id == candidate_id and start <= event.occurred_at <= end
            )


__all__ = [
    "ActivationEstimate",
    "ActivationInput",
    "B1CandidateScore",
    "B1MemoryCandidate",
    "B1MemoryCandidateReference",
    "B1MemoryFeatureLearningService",
    "B1MemoryFeatureState",
    "B1MemoryKind",
    "B1RetrievalSelector",
    "B1ScoringPolicy",
    "B1SelectionRequest",
    "B1SelectionResult",
    "ExponentialActivationLatencyModel",
    "InMemoryB1MemoryFeatureRepository",
    "MaintenanceEventType",
    "MaintenanceProfile",
    "MemoryMaintenanceAccountingService",
    "MemoryMaintenanceEvent",
    "RecencyFrequencyActivationEstimator",
]
