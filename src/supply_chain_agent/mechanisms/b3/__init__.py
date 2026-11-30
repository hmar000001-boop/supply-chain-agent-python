"""B3 bounded workspace competition, admitted-content broadcast and verified outcome evidence.

The workspace is an ephemeral bounded inference context, not a general message bus or complete
LIDA/global-workspace implementation. Consumer receipts are not positive outcome evidence.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import math
import threading
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Protocol

from ...memory.common import EvidenceReference, MemoryScopeId, require_aware, require_text
from ..b1 import B1MemoryCandidateReference
from ..common import DownstreamOutcomeSignal, MechanismTraceability, MechanismVersionConflict

B3_TRACE = MechanismTraceability(
    state=(
        "Typed scoped candidates, mandatory content, coverage/conflict "
        "tags, bounded workspace snapshots and optional coalition records."
    ),
    control=(
        "WorkspaceAdmissionService protects mandatory content then selects "
        "singleton or complementary coalition options; only admitted "
        "snapshots are broadcast."
    ),
    trigger=(
        "After candidate retrieval/selection and before the next bounded "
        "reasoning/planning stage."
    ),
    persistence=(
        "Workspace snapshots remain ephemeral; scope-bound PostgreSQL "
        "repositories persist consumer receipts and independently verified "
        "downstream outcomes."
    ),
    failure=(
        "Mandatory overflow fails without a partial snapshot; conflicts and "
        "failed/unknown consumers have explicit receipts; outcomes require "
        "independent verification."
    ),
    learning=(
        "Receipts are recorded for audit. No outcome-trained admission "
        "policy is claimed; separately verified outcomes may update exact "
        "B1 attributions."
    ),
    resources="Hard context-unit and candidate-count limits plus bounded coalition enumeration.",
)


class WorkspaceCandidateKind(StrEnum):
    OBSERVATION = "OBSERVATION"
    MEMORY = "MEMORY"
    HYPOTHESIS = "HYPOTHESIS"
    CONSTRAINT = "CONSTRAINT"
    CANDIDATE_PLAN = "CANDIDATE_PLAN"
    POLICY = "POLICY"


class WorkspaceStatus(StrEnum):
    ADMITTED = "ADMITTED"
    CLOSED = "CLOSED"


class WorkspaceAdmissionStatus(StrEnum):
    ADMITTED = "ADMITTED"
    INCOMPLETE_COVERAGE = "INCOMPLETE_COVERAGE"
    INCOMPLETE_EVIDENCE_DIVERSITY = "INCOMPLETE_EVIDENCE_DIVERSITY"
    INSUFFICIENT_MANDATORY_CAPACITY = "INSUFFICIENT_MANDATORY_CAPACITY"


class ConsumerReceiptStatus(StrEnum):
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    FAILED = "FAILED"


@dataclass(frozen=True, slots=True)
class B1MemoryAttribution:
    reference: B1MemoryCandidateReference
    query_cues: frozenset[str]
    source_candidate_fingerprint: str

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "query_cues", frozenset(require_text(cue, "query_cue") for cue in self.query_cues)
        )
        if len(self.source_candidate_fingerprint) != 64 or any(
            char not in "0123456789abcdef" for char in self.source_candidate_fingerprint
        ):
            raise ValueError("source_candidate_fingerprint must be lowercase SHA-256")
        if not isinstance(self.reference, B1MemoryCandidateReference):
            raise ValueError("B1 attribution requires an exact versioned memory reference")


@dataclass(frozen=True, slots=True)
class WorkspaceCandidate:
    id: str
    scope_id: MemoryScopeId
    kind: WorkspaceCandidateKind
    utility_points: float
    reliability: float
    risk: float
    context_units: int
    coverage_tags: frozenset[str] = frozenset()
    conflicts_with: frozenset[str] = frozenset()
    mandatory: bool = False
    evidence: tuple[EvidenceReference, ...] = ()
    memory_attributions: tuple[B1MemoryAttribution, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "id", require_text(self.id, "candidate_id"))
        if not all(map(lambda value: value >= 0, (self.utility_points,))):
            raise ValueError("utility_points must be nonnegative")
        if not math.isfinite(self.utility_points):
            raise ValueError("utility_points must be finite")
        if not 0 <= self.reliability <= 1 or not 0 <= self.risk <= 1:
            raise ValueError("reliability and risk must be in [0,1]")
        if (
            not isinstance(self.context_units, int)
            or isinstance(self.context_units, bool)
            or self.context_units < 1
        ):
            raise ValueError("context_units must be a positive integer")
        tags = frozenset(require_text(tag, "coverage_tag") for tag in self.coverage_tags)
        conflicts = frozenset(
            require_text(item, "conflict candidate ID") for item in self.conflicts_with
        )
        if self.id in conflicts:
            raise ValueError("candidate cannot conflict with itself")
        object.__setattr__(self, "coverage_tags", tags)
        object.__setattr__(self, "conflicts_with", conflicts)
        object.__setattr__(self, "evidence", tuple(dict.fromkeys(self.evidence)))
        object.__setattr__(self, "memory_attributions", tuple(self.memory_attributions))
        for attribution in self.memory_attributions:
            if attribution.reference.scope_id != self.scope_id:
                raise PermissionError("B1 attribution scope differs from workspace candidate scope")
        if len({item.reference for item in self.memory_attributions}) != len(
            self.memory_attributions
        ):
            raise ValueError("duplicate B1 memory attribution")


@dataclass(frozen=True, slots=True)
class WorkspaceScoringPolicy:
    risk_penalty_points: float = 1.0
    coverage_bonus_per_unit: float = 1.0

    def __post_init__(self) -> None:
        if any(
            not (value >= 0 and value < float("inf"))
            for value in (self.risk_penalty_points, self.coverage_bonus_per_unit)
        ):
            raise ValueError("workspace scoring values must be finite and nonnegative")

    def base_score(self, candidate: WorkspaceCandidate) -> float:
        return (
            candidate.utility_points * candidate.reliability
            - self.risk_penalty_points * candidate.risk
        )


@dataclass(frozen=True, slots=True)
class WorkspaceCoalitionCompetitionPolicy:
    maximum_coalition_size: int = 3
    maximum_evaluated_coalition_proposals: int = 512

    def __post_init__(self) -> None:
        if not 2 <= self.maximum_coalition_size <= 6:
            raise ValueError("maximum_coalition_size must be in [2,6]")
        if not 1 <= self.maximum_evaluated_coalition_proposals <= 10_000:
            raise ValueError("coalition proposal limit must be in [1,10000]")


@dataclass(frozen=True, slots=True)
class WorkspaceAdmissionRequest:
    cycle_id: str
    scope_id: MemoryScopeId
    capacity_units: int
    maximum_candidates: int
    required_coverage: frozenset[str]
    coverage_value: Mapping[str, float]
    scoring_policy: WorkspaceScoringPolicy
    candidates: tuple[WorkspaceCandidate, ...]
    created_at: datetime
    minimum_distinct_workspace_kinds: int = 0
    experiment_unit_fingerprint: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "cycle_id", require_text(self.cycle_id, "cycle_id"))
        if (
            not isinstance(self.capacity_units, int)
            or isinstance(self.capacity_units, bool)
            or not isinstance(self.maximum_candidates, int)
            or isinstance(self.maximum_candidates, bool)
            or self.capacity_units < 1
            or self.maximum_candidates < 1
        ):
            raise ValueError("workspace capacity and maximum candidates must be positive integers")
        required = frozenset(
            require_text(tag, "required coverage") for tag in self.required_coverage
        )
        values = dict(self.coverage_value)
        if not required.issubset(values):
            raise ValueError("every required coverage tag must have a coverage value")
        for key, value in values.items():
            require_text(key, "coverage value key")
            if not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
                raise ValueError("coverage values must be finite and nonnegative")
        object.__setattr__(self, "required_coverage", required)
        object.__setattr__(self, "coverage_value", MappingProxyType(values))
        object.__setattr__(self, "candidates", tuple(self.candidates))
        require_aware(self.created_at, "created_at")
        if (
            not isinstance(self.minimum_distinct_workspace_kinds, int)
            or isinstance(self.minimum_distinct_workspace_kinds, bool)
            or not 0 <= self.minimum_distinct_workspace_kinds <= len(WorkspaceCandidateKind)
        ):
            raise ValueError("minimum_distinct_workspace_kinds outside candidate kind set")
        fingerprint = self.experiment_unit_fingerprint.strip()
        if fingerprint and (
            len(fingerprint) != 64 or any(c not in "0123456789abcdef" for c in fingerprint)
        ):
            raise ValueError("experiment_unit_fingerprint must be lowercase SHA-256 or empty")
        object.__setattr__(self, "experiment_unit_fingerprint", fingerprint)
        ids: set[str] = set()
        for candidate in self.candidates:
            if candidate.scope_id != self.scope_id:
                raise PermissionError("workspace candidate scope mismatch")
            if candidate.id in ids:
                raise ValueError(f"duplicate workspace candidate: {candidate.id}")
            ids.add(candidate.id)


@dataclass(frozen=True, slots=True)
class WorkspaceEntry:
    candidate: WorkspaceCandidate
    marginal_score: float
    newly_covered_tags: frozenset[str]


@dataclass(frozen=True, slots=True)
class WorkspaceCoalition:
    id: str
    candidate_ids: tuple[str, ...]
    joint_coverage_tags: frozenset[str]
    context_units: int
    aggregate_marginal_score: float

    def __post_init__(self) -> None:
        object.__setattr__(self, "id", require_text(self.id, "coalition_id"))
        ids = tuple(sorted(self.candidate_ids))
        if len(ids) < 2 or len(set(ids)) != len(ids):
            raise ValueError("coalition requires at least two unique candidate IDs")
        object.__setattr__(self, "candidate_ids", ids)
        if len(self.joint_coverage_tags) < 2 or self.context_units < 2:
            raise ValueError("coalition requires at least two coverage tags and context units")
        if not (
            self.aggregate_marginal_score == self.aggregate_marginal_score
            and abs(self.aggregate_marginal_score) < float("inf")
        ):
            raise ValueError("coalition score must be finite")


@dataclass(frozen=True, slots=True)
class WorkspaceCoalitionProposal:
    id: str
    round: int
    candidate_ids: tuple[str, ...]
    newly_covered_tags: frozenset[str]
    context_units: int
    base_score: float
    coverage_bonus: float
    total_score: float
    selected: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "id", require_text(self.id, "proposal_id"))
        object.__setattr__(self, "candidate_ids", tuple(sorted(self.candidate_ids)))
        if (
            self.round < 0
            or len(self.candidate_ids) < 2
            or len(set(self.candidate_ids)) != len(self.candidate_ids)
        ):
            raise ValueError("invalid coalition proposal identity")
        if len(self.newly_covered_tags) < 2 or self.context_units < 2:
            raise ValueError("coalition proposal must add multiple tags and consume multiple units")
        if not all(
            math.isfinite(value)
            for value in (self.base_score, self.coverage_bonus, self.total_score)
        ):
            raise ValueError("coalition proposal scores must be finite")
        if abs(self.total_score - (self.base_score + self.coverage_bonus)) > 1e-9:
            raise ValueError("coalition proposal score components do not reconcile")

    @property
    def preference_key(self) -> str:
        value = json.dumps(
            [self.candidate_ids, sorted(self.newly_covered_tags)], separators=(",", ":")
        )
        return hashlib.sha256(value.encode()).hexdigest()

    @property
    def fingerprint(self) -> str:
        value = json.dumps(
            [
                self.round,
                self.candidate_ids,
                sorted(self.newly_covered_tags),
                self.context_units,
                self.base_score.hex(),
                self.coverage_bonus.hex(),
                self.total_score.hex(),
            ],
            separators=(",", ":"),
        )
        return hashlib.sha256(value.encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class WorkspaceSnapshot:
    id: str
    cycle_id: str
    scope_id: MemoryScopeId
    capacity_units: int
    used_units: int
    entries: tuple[WorkspaceEntry, ...]
    coalitions: tuple[WorkspaceCoalition, ...]
    covered_tags: frozenset[str]
    status: WorkspaceStatus
    version: int
    created_at: datetime
    updated_at: datetime
    experiment_unit_fingerprint: str = ""
    evaluated_coalition_proposals: tuple[WorkspaceCoalitionProposal, ...] = ()
    coalition_search_truncated: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "id", require_text(self.id, "workspace_id"))
        object.__setattr__(self, "cycle_id", require_text(self.cycle_id, "cycle_id"))
        if self.capacity_units < 1 or self.used_units < 0 or self.used_units > self.capacity_units:
            raise ValueError("invalid workspace capacity accounting")
        if self.version < 0 or self.updated_at < self.created_at:
            raise ValueError("invalid workspace version or timestamp ordering")
        require_aware(self.created_at, "created_at")
        require_aware(self.updated_at, "updated_at")
        entries = tuple(self.entries)
        ids = [item.candidate.id for item in entries]
        if len(ids) != len(set(ids)):
            raise ValueError("workspace contains duplicate admitted candidate IDs")
        if any(item.candidate.scope_id != self.scope_id for item in entries):
            raise PermissionError("workspace contains a candidate from another scope")
        if sum(item.candidate.context_units for item in entries) != self.used_units:
            raise ValueError("workspace used units do not match admitted members")
        actual_tags = frozenset(tag for item in entries for tag in item.candidate.coverage_tags)
        if actual_tags != self.covered_tags:
            raise ValueError("workspace coverage tags do not match admitted members")
        object.__setattr__(self, "entries", entries)
        object.__setattr__(self, "coalitions", tuple(self.coalitions))
        object.__setattr__(
            self, "evaluated_coalition_proposals", tuple(self.evaluated_coalition_proposals)
        )

    def close(self, at: datetime) -> WorkspaceSnapshot:
        require_aware(at, "at")
        if self.status == WorkspaceStatus.CLOSED:
            return self
        if at < self.updated_at:
            raise ValueError("workspace time cannot move backwards")
        return replace(self, status=WorkspaceStatus.CLOSED, version=self.version + 1, updated_at=at)


@dataclass(frozen=True, slots=True)
class WorkspaceAdmissionOutcome:
    status: WorkspaceAdmissionStatus
    snapshot: WorkspaceSnapshot | None
    missing_coverage: tuple[str, ...]
    explanation: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "explanation", require_text(self.explanation, "explanation"))
        if (
            self.status == WorkspaceAdmissionStatus.INSUFFICIENT_MANDATORY_CAPACITY
            and self.snapshot is not None
        ):
            raise ValueError("failed mandatory admission cannot return a partial snapshot")
        if (
            self.status != WorkspaceAdmissionStatus.INSUFFICIENT_MANDATORY_CAPACITY
            and self.snapshot is None
        ):
            raise ValueError("successful/partial admission requires a snapshot")


class InMemoryWorkspaceRepository:
    def __init__(self) -> None:
        self._items: dict[str, WorkspaceSnapshot] = {}
        self._lock = threading.RLock()

    def save_new(self, snapshot: WorkspaceSnapshot) -> None:
        with self._lock:
            if snapshot.id in self._items:
                raise ValueError("workspace already exists")
            self._items[snapshot.id] = snapshot

    def find_by_id(self, workspace_id: str) -> WorkspaceSnapshot | None:
        with self._lock:
            return self._items.get(workspace_id)

    def compare_and_set(
        self, workspace_id: str, expected_version: int, replacement: WorkspaceSnapshot
    ) -> bool:
        with self._lock:
            current = self._items.get(workspace_id)
            if current is None or current.version != expected_version:
                return False
            if replacement.id != workspace_id or replacement.version != expected_version + 1:
                raise ValueError("workspace CAS must preserve identity and advance one version")
            self._items[workspace_id] = replacement
            return True


class WorkspaceAdmissionService:
    def __init__(
        self,
        repository: InMemoryWorkspaceRepository,
        coalition_policy: WorkspaceCoalitionCompetitionPolicy | None = None,
    ) -> None:
        self._repository = repository
        self._coalition_policy = coalition_policy or WorkspaceCoalitionCompetitionPolicy()

    def admit(self, request: WorkspaceAdmissionRequest) -> WorkspaceAdmissionOutcome:
        selected: list[WorkspaceEntry] = []
        selected_ids: set[str] = set()
        covered: set[str] = set()
        coalitions: list[WorkspaceCoalition] = []
        trace: list[WorkspaceCoalitionProposal] = []
        used = 0
        mandatory = sorted(
            (item for item in request.candidates if item.mandatory), key=lambda item: item.id
        )
        if len(mandatory) > request.maximum_candidates:
            return WorkspaceAdmissionOutcome(
                WorkspaceAdmissionStatus.INSUFFICIENT_MANDATORY_CAPACITY,
                None,
                (),
                "mandatory candidates exceed maximum candidate count",
            )
        for candidate in mandatory:
            if self._conflicts(candidate, [entry.candidate for entry in selected]):
                return WorkspaceAdmissionOutcome(
                    WorkspaceAdmissionStatus.INSUFFICIENT_MANDATORY_CAPACITY,
                    None,
                    (),
                    f"mandatory candidates conflict: {candidate.id}",
                )
            if candidate.context_units > request.capacity_units - used:
                return WorkspaceAdmissionOutcome(
                    WorkspaceAdmissionStatus.INSUFFICIENT_MANDATORY_CAPACITY,
                    None,
                    (),
                    "mandatory candidates exceed workspace capacity",
                )
            fresh = candidate.coverage_tags - covered
            score = request.scoring_policy.base_score(candidate) + self._coverage_bonus(
                fresh, request
            )
            selected.append(WorkspaceEntry(candidate, score, fresh))
            selected_ids.add(candidate.id)
            covered.update(candidate.coverage_tags)
            used += candidate.context_units

        remaining = sorted(
            (item for item in request.candidates if item.id not in selected_ids),
            key=lambda item: item.id,
        )
        proposal_attempts = 0
        truncated = False
        round_number = 0
        while len(selected) < request.maximum_candidates and remaining:
            free = request.capacity_units - used
            slots = request.maximum_candidates - len(selected)
            eligible = [
                item
                for item in remaining
                if item.context_units <= free
                and not self._conflicts(item, [entry.candidate for entry in selected])
            ]
            if not eligible:
                break
            options: list[
                tuple[
                    float,
                    int,
                    tuple[str, ...],
                    tuple[WorkspaceCandidate, ...],
                    frozenset[str],
                    WorkspaceCoalitionProposal | None,
                ]
            ] = []
            for candidate in eligible:
                fresh = frozenset(candidate.coverage_tags - covered)
                base = request.scoring_policy.base_score(candidate)
                bonus = self._coverage_bonus(fresh, request)
                options.append(
                    (
                        base + bonus,
                        candidate.context_units,
                        (candidate.id,),
                        (candidate,),
                        fresh,
                        None,
                    )
                )

            round_proposals: list[WorkspaceCoalitionProposal] = []
            if not truncated and slots >= 2 and len(eligible) >= 2:
                search_truncated = False
                for size in range(2, min(self._coalition_policy.maximum_coalition_size, slots) + 1):
                    for members in itertools.combinations(eligible, size):
                        if (
                            proposal_attempts
                            >= self._coalition_policy.maximum_evaluated_coalition_proposals
                        ):
                            search_truncated = True
                            break
                        proposal_attempts += 1
                        units = sum(item.context_units for item in members)
                        if units > free or self._conflicts_group(members):
                            continue
                        fresh = frozenset(
                            set().union(*(item.coverage_tags for item in members)) - covered
                        )
                        if len(fresh) < 2:
                            continue
                        base = sum(request.scoring_policy.base_score(item) for item in members)
                        bonus = self._coverage_bonus(fresh, request)
                        ids = tuple(sorted(item.id for item in members))
                        proposal_id = hashlib.sha256(
                            f"{round_number}|{"|".join(ids)}|{"|".join(sorted(fresh))}".encode()
                        ).hexdigest()
                        proposal = WorkspaceCoalitionProposal(
                            proposal_id, round_number, ids, fresh, units, base, bonus, base + bonus
                        )
                        round_proposals.append(proposal)
                        options.append(
                            (proposal.total_score, units, ids, tuple(members), fresh, proposal)
                        )
                    if search_truncated:
                        break
                if search_truncated:
                    truncated = True
                    # Partial coalition enumeration is not comparable to a complete set; retain
                    # trace only.
                    options = options[: len(eligible)]

            selected_kinds = {entry.candidate.kind for entry in selected}
            required_kinds = request.minimum_distinct_workspace_kinds
            if len(selected_kinds) < required_kinds:
                diverse = [
                    option
                    for option in options
                    if any(member.kind not in selected_kinds for member in option[3])
                ]
                if diverse:
                    options = diverse
            best = max(
                options,
                key=lambda option: (
                    option[0],
                    -option[1],
                    -len(option[3]),
                    tuple(reversed(option[2])),
                ),
            )
            chosen = best[3]
            chosen_ids = {item.id for item in chosen}
            for proposal in round_proposals:
                trace.append(
                    replace(proposal, selected=proposal.id == (best[5].id if best[5] else None))
                )
            if best[0] <= 0:
                break
            for candidate in sorted(chosen, key=lambda item: item.id):
                fresh = candidate.coverage_tags - covered
                score = request.scoring_policy.base_score(candidate) + self._coverage_bonus(
                    fresh, request
                )
                selected.append(WorkspaceEntry(candidate, score, frozenset(fresh)))
                selected_ids.add(candidate.id)
                covered.update(fresh)
                used += candidate.context_units
            if best[5] is not None:
                coalition = best[5]
                aggregate = sum(
                    entry.marginal_score for entry in selected if entry.candidate.id in chosen_ids
                )
                coalitions.append(
                    WorkspaceCoalition(
                        "coalition:" + coalition.id,
                        coalition.candidate_ids,
                        coalition.newly_covered_tags,
                        coalition.context_units,
                        aggregate,
                    )
                )
            remaining = [item for item in remaining if item.id not in selected_ids]
            round_number += 1

        missing = tuple(sorted(request.required_coverage - covered))
        diversity_incomplete = (
            len({entry.candidate.kind for entry in selected})
            < request.minimum_distinct_workspace_kinds
        )
        if diversity_incomplete:
            status = WorkspaceAdmissionStatus.INCOMPLETE_EVIDENCE_DIVERSITY
        elif missing:
            status = WorkspaceAdmissionStatus.INCOMPLETE_COVERAGE
        else:
            status = WorkspaceAdmissionStatus.ADMITTED
        snapshot = WorkspaceSnapshot(
            id=f"workspace:{request.cycle_id}:{uuid.uuid4().hex}",
            cycle_id=request.cycle_id,
            scope_id=request.scope_id,
            capacity_units=request.capacity_units,
            used_units=used,
            entries=tuple(selected),
            coalitions=tuple(coalitions),
            covered_tags=frozenset(covered),
            status=WorkspaceStatus.ADMITTED,
            version=0,
            created_at=request.created_at,
            updated_at=request.created_at,
            experiment_unit_fingerprint=request.experiment_unit_fingerprint,
            evaluated_coalition_proposals=tuple(trace),
            coalition_search_truncated=truncated,
        )
        self._repository.save_new(snapshot)
        explanation = (
            "mandatory content protected; singleton and feasible coalition "
            "alternatives competed under bounded admission"
        )
        if missing:
            explanation += "; required coverage remains incomplete"
        if diversity_incomplete:
            explanation += "; required distinct workspace-kind coverage was unavailable"
        if truncated:
            explanation += (
                "; coalition enumeration reached its configured bound and singleton "
                "fallback was used"
            )
        return WorkspaceAdmissionOutcome(status, snapshot, missing, explanation)

    def find_by_id(self, workspace_id: str) -> WorkspaceSnapshot | None:
        return self._repository.find_by_id(workspace_id)

    def close(
        self, workspace_id: str, scope_id: MemoryScopeId, expected_version: int, at: datetime
    ) -> WorkspaceSnapshot:
        current = self._repository.find_by_id(workspace_id)
        if current is None:
            raise KeyError(f"unknown workspace: {workspace_id}")
        if current.scope_id != scope_id:
            raise PermissionError("workspace scope mismatch")
        if current.version != expected_version:
            raise MechanismVersionConflict("workspace version conflict")
        closed = current.close(at)
        if closed is current:
            return current
        if not self._repository.compare_and_set(workspace_id, expected_version, closed):
            raise MechanismVersionConflict("workspace changed concurrently")
        return closed

    @staticmethod
    def _coverage_bonus(tags: Iterable[str], request: WorkspaceAdmissionRequest) -> float:
        return (
            sum(request.coverage_value.get(tag, 0.0) for tag in tags)
            * request.scoring_policy.coverage_bonus_per_unit
        )

    @staticmethod
    def _conflicts(candidate: WorkspaceCandidate, selected: Sequence[WorkspaceCandidate]) -> bool:
        return any(
            candidate.id in item.conflicts_with or item.id in candidate.conflicts_with
            for item in selected
        )

    @staticmethod
    def _conflicts_group(candidates: Sequence[WorkspaceCandidate]) -> bool:
        for left, right in itertools.combinations(candidates, 2):
            if left.id in right.conflicts_with or right.id in left.conflicts_with:
                return True
        return False


@dataclass(frozen=True, slots=True)
class WorkspaceConsumerReceipt:
    consumer_id: str
    workspace_id: str
    status: ConsumerReceiptStatus
    consumed_candidate_ids: tuple[str, ...]
    received_at: datetime
    detail: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "consumer_id", require_text(self.consumer_id, "consumer_id"))
        object.__setattr__(self, "workspace_id", require_text(self.workspace_id, "workspace_id"))
        object.__setattr__(
            self, "consumed_candidate_ids", tuple(dict.fromkeys(self.consumed_candidate_ids))
        )
        object.__setattr__(self, "detail", require_text(self.detail, "detail"))
        require_aware(self.received_at, "received_at")


@dataclass(frozen=True, slots=True)
class WorkspaceBroadcast:
    snapshot: WorkspaceSnapshot
    consumer_id: str
    broadcast_at: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "consumer_id", require_text(self.consumer_id, "consumer_id"))
        require_aware(self.broadcast_at, "broadcast_at")
        if self.snapshot.status != WorkspaceStatus.ADMITTED:
            raise ValueError("only admitted workspace can be broadcast")


class WorkspaceConsumer(Protocol):
    def consume(self, broadcast: WorkspaceBroadcast) -> WorkspaceConsumerReceipt: ...


@dataclass(frozen=True, slots=True)
class WorkspaceBroadcastReport:
    workspace_id: str
    receipts: tuple[WorkspaceConsumerReceipt, ...]


class WorkspaceBroadcastService:
    def __init__(self, consumers: Mapping[str, WorkspaceConsumer]) -> None:
        self._consumers = MappingProxyType(dict(consumers))

    def broadcast(
        self, snapshot: WorkspaceSnapshot, consumer_ids: Iterable[str], at: datetime
    ) -> WorkspaceBroadcastReport:
        require_aware(at, "at")
        receipts: list[WorkspaceConsumerReceipt] = []
        allowed_ids = {entry.candidate.id for entry in snapshot.entries}
        for consumer_id in consumer_ids:
            consumer_id = require_text(consumer_id, "consumer_id")
            consumer = self._consumers.get(consumer_id)
            if consumer is None:
                receipts.append(
                    WorkspaceConsumerReceipt(
                        consumer_id,
                        snapshot.id,
                        ConsumerReceiptStatus.FAILED,
                        (),
                        at,
                        "unknown workspace consumer",
                    )
                )
                continue
            try:
                receipt = consumer.consume(WorkspaceBroadcast(snapshot, consumer_id, at))
                if receipt.consumer_id != consumer_id or receipt.workspace_id != snapshot.id:
                    raise PermissionError("consumer receipt identity does not match broadcast")
                if not set(receipt.consumed_candidate_ids).issubset(allowed_ids):
                    raise PermissionError(
                        "consumer receipt claims content outside admitted workspace"
                    )
                if (
                    receipt.status != ConsumerReceiptStatus.ACCEPTED
                    and receipt.consumed_candidate_ids
                ):
                    raise PermissionError(
                        "non-accepted consumer receipt cannot claim consumed candidates"
                    )
                receipts.append(receipt)
            except (
                Exception
            ) as error:  # Consumer boundary: preserve failure as receipt; continue other consumers.
                receipts.append(
                    WorkspaceConsumerReceipt(
                        consumer_id,
                        snapshot.id,
                        ConsumerReceiptStatus.FAILED,
                        (),
                        at,
                        f"consumer failure: {type(error).__name__}",
                    )
                )
        return WorkspaceBroadcastReport(snapshot.id, tuple(receipts))


@dataclass(frozen=True, slots=True)
class WorkspaceReceiptEvidence:
    receipt_id: str
    scope_id: MemoryScopeId
    cycle_id: str
    workspace_id: str
    consumer_id: str
    status: ConsumerReceiptStatus
    consumed_candidate_fingerprints: Mapping[str, str]
    workspace_fingerprint: str
    admission_policy_version: str
    received_at: datetime
    memory_attributions_by_candidate: Mapping[str, tuple[B1MemoryAttribution, ...]] = field(
        default_factory=dict
    )

    def __post_init__(self) -> None:
        for name in (
            "receipt_id",
            "cycle_id",
            "workspace_id",
            "consumer_id",
            "admission_policy_version",
        ):
            object.__setattr__(self, name, require_text(getattr(self, name), name))
        fingerprints = dict(self.consumed_candidate_fingerprints)
        for candidate_id, fingerprint in fingerprints.items():
            require_text(candidate_id, "candidate_id")
            if len(fingerprint) != 64 or any(
                char not in "0123456789abcdef" for char in fingerprint
            ):
                raise ValueError("candidate fingerprint must be lowercase SHA-256")
        if self.status != ConsumerReceiptStatus.ACCEPTED and fingerprints:
            raise ValueError("non-accepted receipt cannot claim consumed candidates")
        if len(self.workspace_fingerprint) != 64 or any(
            char not in "0123456789abcdef" for char in self.workspace_fingerprint
        ):
            raise ValueError("workspace fingerprint must be lowercase SHA-256")
        require_aware(self.received_at, "received_at")
        attrs = {
            candidate_id: tuple(values)
            for candidate_id, values in self.memory_attributions_by_candidate.items()
        }
        for candidate_id, values in attrs.items():
            exact = fingerprints.get(candidate_id)
            if exact is None:
                raise PermissionError("B1 attribution must belong to a consumed candidate")
            for attribution in values:
                if attribution.reference.scope_id != self.scope_id:
                    raise PermissionError("B1 receipt attribution scope mismatch")
                if attribution.source_candidate_fingerprint != exact:
                    raise PermissionError(
                        "B1 attribution is not bound to exact candidate fingerprint"
                    )
        if self.status != ConsumerReceiptStatus.ACCEPTED and attrs:
            raise ValueError("non-accepted receipt cannot carry memory attribution")
        object.__setattr__(self, "consumed_candidate_fingerprints", MappingProxyType(fingerprints))
        object.__setattr__(self, "memory_attributions_by_candidate", MappingProxyType(attrs))


@dataclass(frozen=True, slots=True)
class DownstreamOutcomeReport:
    idempotency_key: str
    receipt_id: str
    scope_id: MemoryScopeId
    candidate_id: str
    signal: DownstreamOutcomeSignal
    evidence: tuple[EvidenceReference, ...]
    verified_at: datetime

    def __post_init__(self) -> None:
        for name in ("idempotency_key", "receipt_id", "candidate_id"):
            object.__setattr__(self, name, require_text(getattr(self, name), name))
        object.__setattr__(self, "evidence", tuple(dict.fromkeys(self.evidence)))
        if not self.evidence:
            raise ValueError("downstream outcome requires source evidence")
        require_aware(self.verified_at, "verified_at")


@dataclass(frozen=True, slots=True)
class DownstreamOutcomeEvidence:
    idempotency_key: str
    receipt_id: str
    scope_id: MemoryScopeId
    cycle_id: str
    workspace_id: str
    candidate_id: str
    candidate_fingerprint: str
    consumer_id: str
    signal: DownstreamOutcomeSignal
    verifier_id: str
    evidence: tuple[EvidenceReference, ...]
    admission_policy_version: str
    verified_at: datetime
    memory_attributions: tuple[B1MemoryAttribution, ...] = ()


_VERIFIED_OUTCOME_MINT = object()


@dataclass(frozen=True, slots=True, init=False)
class VerifiedDownstreamOutcomeEvidence:
    """Capability-like proof minted only after receipt and downstream verifier revalidation."""

    evidence: DownstreamOutcomeEvidence

    def __init__(self, evidence: DownstreamOutcomeEvidence, mint: object) -> None:
        if mint is not _VERIFIED_OUTCOME_MINT:
            raise PermissionError(
                "verified downstream outcome can only be minted by B3 verification"
            )
        object.__setattr__(self, "evidence", evidence)


class DownstreamOutcomeEvidenceVerifier(Protocol):
    def verify(
        self,
        scope_id: MemoryScopeId,
        receipt_id: str,
        candidate_id: str,
        signal: DownstreamOutcomeSignal,
        evidence: tuple[EvidenceReference, ...],
        at: datetime,
    ) -> bool: ...


class InMemoryB3OutcomeEvidenceRepository:
    def __init__(self) -> None:
        self._receipts: dict[tuple[str, str], WorkspaceReceiptEvidence] = {}
        self._outcomes: dict[tuple[str, str], DownstreamOutcomeEvidence] = {}
        self._lock = threading.RLock()

    def append_receipt(self, receipt: WorkspaceReceiptEvidence) -> None:
        key = (receipt.scope_id.value, receipt.receipt_id)
        with self._lock:
            existing = self._receipts.get(key)
            if existing is not None and existing != receipt:
                raise PermissionError("receipt ID conflicts with previously recorded evidence")
            self._receipts[key] = receipt

    def find_receipt(
        self, scope_id: MemoryScopeId, receipt_id: str
    ) -> WorkspaceReceiptEvidence | None:
        with self._lock:
            return self._receipts.get((scope_id.value, receipt_id))

    def append_outcome(self, outcome: DownstreamOutcomeEvidence) -> None:
        key = (outcome.scope_id.value, outcome.idempotency_key)
        with self._lock:
            receipt = self._receipts.get((outcome.scope_id.value, outcome.receipt_id))
            if receipt is None or receipt.status != ConsumerReceiptStatus.ACCEPTED:
                raise PermissionError("outcome requires an accepted durable consumer receipt")
            fingerprint = receipt.consumed_candidate_fingerprints.get(outcome.candidate_id)
            if fingerprint != outcome.candidate_fingerprint:
                raise PermissionError("outcome is not bound to the exact consumed candidate")
            existing = self._outcomes.get(key)
            if existing is not None and existing != outcome:
                raise PermissionError("outcome idempotency key conflicts with stored evidence")
            self._outcomes[key] = outcome


class B3OutcomeEvidenceService:
    """Records consumer receipts and verifies downstream outcomes separately."""

    def __init__(
        self,
        repository: InMemoryB3OutcomeEvidenceRepository,
        verifier: DownstreamOutcomeEvidenceVerifier,
        admission_policy_version: str,
        verifier_id: str,
    ) -> None:
        self._repository = repository
        self._verifier = verifier
        self._policy_version = require_text(admission_policy_version, "admission_policy_version")
        self._verifier_id = require_text(verifier_id, "verifier_id")

    def record_receipt(
        self, snapshot: WorkspaceSnapshot, receipt: WorkspaceConsumerReceipt
    ) -> WorkspaceReceiptEvidence:
        if receipt.workspace_id != snapshot.id:
            raise PermissionError("receipt does not identify the supplied workspace")
        admitted = {entry.candidate.id: entry.candidate for entry in snapshot.entries}
        fingerprints: dict[str, str] = {}
        attributions: dict[str, tuple[B1MemoryAttribution, ...]] = {}
        if receipt.status == ConsumerReceiptStatus.ACCEPTED:
            for candidate_id in receipt.consumed_candidate_ids:
                candidate = admitted.get(candidate_id)
                if candidate is None:
                    raise PermissionError("receipt claims candidate outside workspace")
                fingerprint = candidate_fingerprint(candidate)
                fingerprints[candidate_id] = fingerprint
                if candidate.memory_attributions:
                    attributions[candidate_id] = candidate.memory_attributions
        receipt_id = f"{snapshot.id}#{receipt.consumer_id}"
        evidence = WorkspaceReceiptEvidence(
            receipt_id,
            snapshot.scope_id,
            snapshot.cycle_id,
            snapshot.id,
            receipt.consumer_id,
            receipt.status,
            fingerprints,
            workspace_fingerprint(snapshot),
            self._policy_version,
            receipt.received_at,
            attributions,
        )
        self._repository.append_receipt(evidence)
        return evidence

    def verify_outcome(self, report: DownstreamOutcomeReport) -> VerifiedDownstreamOutcomeEvidence:
        receipt = self._repository.find_receipt(report.scope_id, report.receipt_id)
        if receipt is None or receipt.status != ConsumerReceiptStatus.ACCEPTED:
            raise PermissionError("downstream outcome has no accepted receipt")
        fingerprint = receipt.consumed_candidate_fingerprints.get(report.candidate_id)
        if fingerprint is None:
            raise PermissionError("candidate was not accepted by the referenced consumer receipt")
        if report.verified_at < receipt.received_at:
            raise ValueError("downstream outcome predates consumer receipt")
        if not self._verifier.verify(
            report.scope_id,
            report.receipt_id,
            report.candidate_id,
            report.signal,
            report.evidence,
            report.verified_at,
        ):
            raise PermissionError("authoritative downstream verifier rejected outcome evidence")
        attrs = receipt.memory_attributions_by_candidate.get(report.candidate_id, ())
        outcome = DownstreamOutcomeEvidence(
            report.idempotency_key,
            report.receipt_id,
            report.scope_id,
            receipt.cycle_id,
            receipt.workspace_id,
            report.candidate_id,
            fingerprint,
            receipt.consumer_id,
            report.signal,
            self._verifier_id,
            report.evidence,
            receipt.admission_policy_version,
            report.verified_at,
            attrs,
        )
        self._repository.append_outcome(outcome)
        return VerifiedDownstreamOutcomeEvidence(outcome, _VERIFIED_OUTCOME_MINT)


def candidate_fingerprint(candidate: WorkspaceCandidate) -> str:
    canonical = {
        "id": candidate.id,
        "scope": candidate.scope_id.value,
        "kind": candidate.kind.value,
        "utility": candidate.utility_points.hex(),
        "reliability": candidate.reliability.hex(),
        "risk": candidate.risk.hex(),
        "context": candidate.context_units,
        "coverage": sorted(candidate.coverage_tags),
        "conflicts": sorted(candidate.conflicts_with),
        "mandatory": candidate.mandatory,
        "evidence": sorted(
            f"{item.evidence_type}:{item.evidence_id}" for item in candidate.evidence
        ),
    }
    return hashlib.sha256(
        json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def workspace_fingerprint(snapshot: WorkspaceSnapshot) -> str:
    canonical = {
        "id": snapshot.id,
        "cycle": snapshot.cycle_id,
        "scope": snapshot.scope_id.value,
        "capacity": snapshot.capacity_units,
        "used": snapshot.used_units,
        "entries": [
            (entry.candidate.id, candidate_fingerprint(entry.candidate))
            for entry in snapshot.entries
        ],
    }
    return hashlib.sha256(
        json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


__all__ = [
    "B3_TRACE",
    "B1MemoryAttribution",
    "B3OutcomeEvidenceService",
    "ConsumerReceiptStatus",
    "DownstreamOutcomeEvidence",
    "DownstreamOutcomeReport",
    "InMemoryB3OutcomeEvidenceRepository",
    "VerifiedDownstreamOutcomeEvidence",
    "WorkspaceAdmissionOutcome",
    "WorkspaceAdmissionRequest",
    "WorkspaceAdmissionService",
    "WorkspaceAdmissionStatus",
    "WorkspaceBroadcastReport",
    "WorkspaceBroadcastService",
    "WorkspaceCandidate",
    "WorkspaceCandidateKind",
    "WorkspaceCoalition",
    "WorkspaceCoalitionCompetitionPolicy",
    "WorkspaceConsumerReceipt",
    "WorkspaceEntry",
    "WorkspaceReceiptEvidence",
    "WorkspaceScoringPolicy",
    "WorkspaceSnapshot",
    "WorkspaceStatus",
    "candidate_fingerprint",
]
