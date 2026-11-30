"""B4 persistent recovery intentions with protected objectives and explicit authority.

The method and active plan may change only after a typed reconsideration transition.  The
objective fingerprint is immutable for the lifetime of an intention.  This is an engineering
implementation of the Java reference contract, not a learned intention-selection policy.
"""

from __future__ import annotations

import hashlib
import struct
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from typing import Protocol

from ...domain.recovery import RecoveryObjective
from ...memory.common import EvidenceReference, MemoryScopeId, require_aware, require_text
from ..common import MechanismTraceability, MechanismVersionConflict

B4_TRACE = MechanismTraceability(
    state=(
        "Versioned recovery intention with immutable objective fingerprint, "
        "owner, method, active plan, lifecycle status and transition "
        "evidence."
    ),
    control=(
        "Owner and decision-governor identities authorize typed lifecycle "
        "transitions; model proposals are not actors."
    ),
    trigger=(
        "Explicit reconsideration triggers, delegation returns, "
        "suspension/resumption, proof-backed completion or independently "
        "authorized termination."
    ),
    persistence=(
        "Scope-bound PostgreSQL compare-and-set intention storage commits "
        "each revision with its append-only transition event in one "
        "transaction; in-memory adapters remain for unit tests."
    ),
    failure=(
        "Reject stale versions, unauthorized actors, unapproved triggers, "
        "method changes outside reconsideration and any "
        "objective-fingerprint drift."
    ),
    learning=(
        "Transition history is auditable; no adaptive future "
        "method-selection policy is claimed."
    ),
    resources=(
        "Intention version, transition actor, evidence references and "
        "continuation deadline/authority condition."
    ),
)


class IntentionStatus(StrEnum):
    ACTIVE = "ACTIVE"
    RECONSIDERATION_PENDING = "RECONSIDERATION_PENDING"
    SUSPENDED = "SUSPENDED"
    DELEGATED = "DELEGATED"
    COMPLETED = "COMPLETED"
    TERMINATED = "TERMINATED"


class ReconsiderationTrigger(StrEnum):
    NEW_VERIFIED_EVIDENCE = "NEW_VERIFIED_EVIDENCE"
    HARD_CONSTRAINT_AT_RISK = "HARD_CONSTRAINT_AT_RISK"
    METHOD_FAILURE = "METHOD_FAILURE"
    RESOURCE_MARGIN_LOW = "RESOURCE_MARGIN_LOW"
    UNCERTAINTY_REQUIRES_REVIEW = "UNCERTAINTY_REQUIRES_REVIEW"
    DELEGATED_INVESTIGATION_RETURNED = "DELEGATED_INVESTIGATION_RETURNED"
    OBJECTIVE_RELEVANCE_CHANGED = "OBJECTIVE_RELEVANCE_CHANGED"
    DEADLINE_AT_RISK = "DEADLINE_AT_RISK"
    OPERATOR_REQUEST = "OPERATOR_REQUEST"


class DelegationReturn(StrEnum):
    NO_METHOD_CHANGE = "NO_METHOD_CHANGE"
    METHOD_RECONSIDERATION_REQUIRED = "METHOD_RECONSIDERATION_REQUIRED"


class IntentionTerminationReason(StrEnum):
    OBJECTIVE_VERIFIED = "OBJECTIVE_VERIFIED"
    OPERATOR_CANCELLED = "OPERATOR_CANCELLED"
    OBJECTIVE_IMPOSSIBLE = "OBJECTIVE_IMPOSSIBLE"
    AUTHORITY_REVOKED = "AUTHORITY_REVOKED"
    SAFETY_STOP = "SAFETY_STOP"
    DEADLINE_EXPIRED = "DEADLINE_EXPIRED"
    CONTINUATION_CONDITION_EXPIRED = "CONTINUATION_CONDITION_EXPIRED"
    DELEGATION_UNRECOVERABLE = "DELEGATION_UNRECOVERABLE"


class ContinuationKind(StrEnum):
    UNTIL_OBJECTIVE_VERIFIED = "UNTIL_OBJECTIVE_VERIFIED"
    UNTIL_DEADLINE = "UNTIL_DEADLINE"
    UNTIL_AUTHORITY_RELEASE = "UNTIL_AUTHORITY_RELEASE"


class TransitionKind(StrEnum):
    CREATED = "CREATED"
    RECONSIDERATION_REQUESTED = "RECONSIDERATION_REQUESTED"
    METHOD_CHANGED = "METHOD_CHANGED"
    ACTIVE_PLAN_BOUND = "ACTIVE_PLAN_BOUND"
    SUSPENDED = "SUSPENDED"
    RESUMED = "RESUMED"
    DELEGATED = "DELEGATED"
    DELEGATION_RETURNED = "DELEGATION_RETURNED"
    COMPLETED = "COMPLETED"
    TERMINATED = "TERMINATED"
    OTHER = "OTHER"


def _instant_text(value: datetime) -> str:
    """Return the UTC instant string compatible with Java Instant.toString()."""
    require_aware(value, "instant")
    normalized = value.astimezone(UTC)
    rendered = normalized.strftime("%Y-%m-%dT%H:%M:%S")
    micros = normalized.microsecond
    if micros:
        digits = 3 if micros % 1_000 == 0 else 6
        fraction = f"{micros:06d}"[:digits]
        rendered += f".{fraction}"
    return rendered + "Z"


def _write_field(buffer: bytearray, value: str) -> None:
    encoded = value.encode("utf-8")
    buffer.extend(struct.pack(">i", len(encoded)))
    buffer.extend(encoded)


@dataclass(frozen=True, slots=True)
class ObjectiveFingerprint:
    value: str

    def __post_init__(self) -> None:
        normalized = require_text(self.value, "objective fingerprint")
        if len(normalized) != 64 or any(
            character not in "0123456789abcdef" for character in normalized
        ):
            raise ValueError("objective fingerprint must be lowercase SHA-256 hex")
        object.__setattr__(self, "value", normalized)

    @classmethod
    def from_objective(cls, objective: RecoveryObjective) -> ObjectiveFingerprint:
        if not isinstance(objective, RecoveryObjective):
            raise TypeError("objective must be a RecoveryObjective")
        buffer = bytearray()
        _write_field(buffer, "recovery-objective-fingerprint-v1")
        _write_field(buffer, objective.id.value)
        _write_field(buffer, objective.description)
        _write_field(buffer, _instant_text(objective.target_fulfillment_at))
        order_ids = sorted(item.value for item in objective.affected_orders)
        buffer.extend(struct.pack(">i", len(order_ids)))
        for order_id in order_ids:
            _write_field(buffer, order_id)
        constraint_names = sorted(item.name for item in objective.hard_constraints)
        buffer.extend(struct.pack(">i", len(constraint_names)))
        for constraint in constraint_names:
            _write_field(buffer, constraint)
        return cls(hashlib.sha256(buffer).hexdigest())


@dataclass(frozen=True, slots=True)
class RecoveryMethodReference:
    method_id: str
    candidate_plan_reference: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "method_id", require_text(self.method_id, "method_id"))
        object.__setattr__(
            self,
            "candidate_plan_reference",
            require_text(self.candidate_plan_reference, "candidate_plan_reference"),
        )


@dataclass(frozen=True, slots=True)
class IntentionAuthorityPolicy:
    objective_owner: str
    decision_governor: str
    transition_actors: frozenset[str]
    termination_actors: frozenset[str]
    termination_requires_independent_host_authorization: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "objective_owner", require_text(self.objective_owner, "objective_owner")
        )
        object.__setattr__(
            self, "decision_governor", require_text(self.decision_governor, "decision_governor")
        )
        transition = frozenset(
            require_text(actor, "transition actor") for actor in self.transition_actors
        )
        termination = frozenset(
            require_text(actor, "termination actor") for actor in self.termination_actors
        )
        if not {self.objective_owner, self.decision_governor}.issubset(transition):
            raise ValueError("objective owner and decision governor must be transition actors")
        if not termination:
            raise ValueError("at least one termination actor is required")
        if not self.termination_requires_independent_host_authorization:
            raise ValueError("termination must retain independent host authorization")
        object.__setattr__(self, "transition_actors", transition)
        object.__setattr__(self, "termination_actors", termination)

    @classmethod
    def standard(cls, owner: str) -> IntentionAuthorityPolicy:
        normalized = require_text(owner, "owner")
        return cls(
            normalized,
            "b4-governor",
            frozenset({normalized, "b4-governor"}),
            frozenset({normalized, "operator"}),
            True,
        )

    def require_transition_actor(self, actor: str) -> str:
        normalized = require_text(actor, "actor")
        if normalized not in self.transition_actors:
            raise PermissionError("actor is not authorized to change the B4 intention")
        return normalized

    def require_termination_actor(self, actor: str) -> str:
        normalized = require_text(actor, "actor")
        if normalized not in self.termination_actors:
            raise PermissionError("actor is not authorized by the intention termination policy")
        return normalized


@dataclass(frozen=True, slots=True)
class ContinuationCondition:
    kind: ContinuationKind
    reference: str = ""
    deadline: datetime | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.kind, ContinuationKind):
            raise ValueError("continuation kind must be a ContinuationKind")
        object.__setattr__(self, "reference", self.reference.strip())
        if self.kind == ContinuationKind.UNTIL_DEADLINE:
            if self.deadline is None:
                raise ValueError("UNTIL_DEADLINE requires a deadline")
            require_aware(self.deadline, "continuation deadline")
        elif self.deadline is not None:
            raise ValueError("deadline is valid only for UNTIL_DEADLINE")
        if self.kind == ContinuationKind.UNTIL_AUTHORITY_RELEASE and not self.reference:
            raise ValueError("UNTIL_AUTHORITY_RELEASE requires an authority reference")

    @classmethod
    def until_objective_verified(cls) -> ContinuationCondition:
        return cls(ContinuationKind.UNTIL_OBJECTIVE_VERIFIED)

    @classmethod
    def until_deadline(cls, deadline: datetime) -> ContinuationCondition:
        return cls(ContinuationKind.UNTIL_DEADLINE, deadline=deadline)

    @classmethod
    def until_authority_release(cls, authority_reference: str) -> ContinuationCondition:
        return cls(ContinuationKind.UNTIL_AUTHORITY_RELEASE, reference=authority_reference)

    def expired(self, at: datetime, objective_verified: bool, authority_released: bool) -> bool:
        require_aware(at, "at")
        if self.kind == ContinuationKind.UNTIL_OBJECTIVE_VERIFIED:
            return objective_verified
        if self.kind == ContinuationKind.UNTIL_DEADLINE:
            return at >= self.deadline  # type: ignore[operator]
        return authority_released


@dataclass(frozen=True, slots=True)
class ObjectiveSatisfactionProof:
    objective_fingerprint: str
    evidence: tuple[EvidenceReference, ...]
    verifier: str
    verification_policy: str
    verified_at: datetime

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "objective_fingerprint",
            require_text(self.objective_fingerprint, "objective_fingerprint"),
        )
        values = tuple(self.evidence)
        if not values:
            raise ValueError("completion requires evidence")
        object.__setattr__(self, "evidence", values)
        object.__setattr__(self, "verifier", require_text(self.verifier, "verifier"))
        object.__setattr__(
            self,
            "verification_policy",
            require_text(self.verification_policy, "verification_policy"),
        )
        if len(self.objective_fingerprint) != 64 or any(
            c not in "0123456789abcdef" for c in self.objective_fingerprint
        ):
            raise ValueError("completion proof objective fingerprint must be lowercase SHA-256")
        require_aware(self.verified_at, "verified_at")


@dataclass(frozen=True, slots=True)
class HostTerminationAuthorization:
    (
        "Host-issued authorization assertion; authentication and issuance "
        "remain host responsibilities."
    )

    actor: str
    authorization_reference: str
    authorized_at: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "actor", require_text(self.actor, "actor"))
        object.__setattr__(
            self,
            "authorization_reference",
            require_text(self.authorization_reference, "authorization_reference"),
        )
        require_aware(self.authorized_at, "authorized_at")


@dataclass(frozen=True, slots=True)
class RecoveryIntentionId:
    value: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "value", require_text(self.value, "intention id"))

    @classmethod
    def random(cls) -> RecoveryIntentionId:
        return cls(str(uuid.uuid4()))


@dataclass(frozen=True, slots=True)
class RecoveryIntention:
    id: RecoveryIntentionId
    scope_id: MemoryScopeId
    objective_id: str
    objective_fingerprint: str
    objective_owner: str
    protected_constraints: frozenset[str]
    current_method: RecoveryMethodReference
    status: IntentionStatus
    version: int
    created_at: datetime
    updated_at: datetime
    reason: str
    resume_status: IntentionStatus | None
    delegation_id: str | None
    completion_proof: ObjectiveSatisfactionProof | None
    rationale: str
    active_plan_reference: str
    continuation_condition: ContinuationCondition
    reconsideration_triggers: frozenset[ReconsiderationTrigger]
    authority_policy: IntentionAuthorityPolicy
    termination_reason: IntentionTerminationReason | None = None
    terminated_by: str | None = None

    def __post_init__(self) -> None:
        if len(self.objective_fingerprint) != 64 or any(
            c not in "0123456789abcdef" for c in self.objective_fingerprint
        ):
            raise ValueError("invalid objective fingerprint")
        object.__setattr__(
            self, "objective_owner", require_text(self.objective_owner, "objective_owner")
        )
        object.__setattr__(self, "objective_id", require_text(self.objective_id, "objective_id"))
        if self.authority_policy.objective_owner != self.objective_owner:
            raise PermissionError("intention objective owner differs from its authority policy")
        object.__setattr__(self, "protected_constraints", frozenset(self.protected_constraints))
        object.__setattr__(self, "reason", self.reason.strip())
        object.__setattr__(self, "rationale", require_text(self.rationale, "rationale"))
        object.__setattr__(
            self,
            "active_plan_reference",
            require_text(self.active_plan_reference, "active_plan_reference"),
        )
        object.__setattr__(
            self, "reconsideration_triggers", frozenset(self.reconsideration_triggers)
        )
        if self.version < 0:
            raise ValueError("intention version cannot be negative")
        require_aware(self.created_at, "created_at")
        require_aware(self.updated_at, "updated_at")
        if self.updated_at < self.created_at:
            raise ValueError("updated_at precedes created_at")
        if (self.status == IntentionStatus.SUSPENDED) != (self.resume_status is not None):
            raise ValueError("suspended intention must preserve its previous status")
        if (self.status == IntentionStatus.DELEGATED) != (self.delegation_id is not None):
            raise ValueError("delegation ID must exist only while delegated")
        if (self.status == IntentionStatus.COMPLETED) != (self.completion_proof is not None):
            raise ValueError("completion proof must exist exactly for completed intentions")
        terminal_metadata = self.termination_reason is not None and self.terminated_by is not None
        if (
            self.status in (IntentionStatus.COMPLETED, IntentionStatus.TERMINATED)
        ) != terminal_metadata:
            raise ValueError(
                "terminal intention metadata must exist exactly for completed/terminated intentions"
            )
        if (
            self.status == IntentionStatus.COMPLETED
            and self.termination_reason != IntentionTerminationReason.OBJECTIVE_VERIFIED
        ):
            raise ValueError("completed intention must carry OBJECTIVE_VERIFIED")

    @classmethod
    def create(
        cls,
        intention_id: RecoveryIntentionId,
        objective: RecoveryObjective,
        scope_id: MemoryScopeId,
        owner: str,
        method: RecoveryMethodReference,
        rationale: str,
        continuation: ContinuationCondition,
        triggers: frozenset[ReconsiderationTrigger],
        authority_policy: IntentionAuthorityPolicy,
        at: datetime,
    ) -> RecoveryIntention:
        require_aware(at, "at")
        if objective.status.name != "ACTIVE":
            raise ValueError("only an active recovery objective can create an intention")
        if authority_policy.objective_owner != owner:
            raise PermissionError("intention owner differs from authority policy objective owner")
        return cls(
            intention_id,
            scope_id,
            objective.id.value,
            ObjectiveFingerprint.from_objective(objective).value,
            owner,
            frozenset(item.name for item in objective.hard_constraints),
            method,
            IntentionStatus.ACTIVE,
            0,
            at,
            at,
            "",
            None,
            None,
            None,
            require_text(rationale, "rationale"),
            method.candidate_plan_reference,
            continuation,
            frozenset(triggers),
            authority_policy,
        )

    def _revise(
        self,
        *,
        status: IntentionStatus,
        at: datetime,
        reason: str,
        resume_status: IntentionStatus | None = None,
        delegation_id: str | None = None,
        method: RecoveryMethodReference | None = None,
        active_plan_reference: str | None = None,
        completion_proof: ObjectiveSatisfactionProof | None = None,
        termination_reason: IntentionTerminationReason | None = None,
        terminated_by: str | None = None,
    ) -> RecoveryIntention:
        require_aware(at, "at")
        if at < self.updated_at:
            raise ValueError("intention time cannot move backwards")
        return replace(
            self,
            status=status,
            version=self.version + 1,
            updated_at=at,
            reason=require_text(reason, "reason"),
            resume_status=resume_status,
            delegation_id=delegation_id,
            current_method=method or self.current_method,
            active_plan_reference=active_plan_reference or self.active_plan_reference,
            completion_proof=completion_proof,
            termination_reason=termination_reason,
            terminated_by=terminated_by,
        )

    def request_reconsideration(
        self, trigger: ReconsiderationTrigger, actor: str, reason: str, at: datetime
    ) -> RecoveryIntention:
        if self.status != IntentionStatus.ACTIVE:
            raise RuntimeError("only an active intention can request reconsideration")
        if trigger not in self.reconsideration_triggers:
            raise PermissionError(f"reconsideration trigger is not permitted: {trigger}")
        normalized_actor = self.authority_policy.require_transition_actor(actor)
        return self._revise(
            status=IntentionStatus.RECONSIDERATION_PENDING,
            at=at,
            reason=f"{reason} [trigger={trigger.value}] [actor={normalized_actor}]",
        )

    def change_method(
        self, method: RecoveryMethodReference, asserted_fingerprint: str, actor: str, at: datetime
    ) -> RecoveryIntention:
        if self.status != IntentionStatus.RECONSIDERATION_PENDING:
            raise RuntimeError("method can change only after reconsideration is requested")
        if asserted_fingerprint != self.objective_fingerprint:
            raise PermissionError("method change cannot alter the protected objective")
        normalized_actor = self.authority_policy.require_transition_actor(actor)
        return self._revise(
            status=IntentionStatus.ACTIVE,
            at=at,
            reason=f"method changed by {normalized_actor}",
            method=method,
            active_plan_reference=method.candidate_plan_reference,
        )

    def bind_active_plan(self, plan_reference: str, actor: str, at: datetime) -> RecoveryIntention:
        if self.status != IntentionStatus.ACTIVE:
            raise RuntimeError("only an active intention can bind a plan")
        normalized_actor = self.authority_policy.require_transition_actor(actor)
        return self._revise(
            status=self.status,
            at=at,
            reason=f"active plan bound by {normalized_actor}",
            active_plan_reference=require_text(plan_reference, "plan_reference"),
        )

    def suspend(self, actor: str, reason: str, at: datetime) -> RecoveryIntention:
        if self.status not in (IntentionStatus.ACTIVE, IntentionStatus.RECONSIDERATION_PENDING):
            raise RuntimeError("intention cannot be suspended from its current status")
        normalized_actor = self.authority_policy.require_transition_actor(actor)
        return self._revise(
            status=IntentionStatus.SUSPENDED,
            at=at,
            reason=f"{reason} [actor={normalized_actor}]",
            resume_status=self.status,
        )

    def resume(self, actor: str, at: datetime) -> RecoveryIntention:
        if self.status != IntentionStatus.SUSPENDED or self.resume_status is None:
            raise RuntimeError("intention is not suspended")
        normalized_actor = self.authority_policy.require_transition_actor(actor)
        return self._revise(
            status=self.resume_status, at=at, reason=f"resumed by {normalized_actor}"
        )

    def delegate(self, actor: str, child_case_id: str, at: datetime) -> RecoveryIntention:
        if self.status != IntentionStatus.ACTIVE:
            raise RuntimeError("only active intention can delegate an investigation")
        normalized_actor = self.authority_policy.require_transition_actor(actor)
        return self._revise(
            status=IntentionStatus.DELEGATED,
            at=at,
            reason=f"bounded investigation delegated by {normalized_actor}",
            delegation_id=require_text(child_case_id, "child_case_id"),
        )

    def return_from_delegation(
        self, actor: str, child_case_id: str, result: DelegationReturn, at: datetime
    ) -> RecoveryIntention:
        if self.status != IntentionStatus.DELEGATED or self.delegation_id != child_case_id:
            raise RuntimeError("delegation return does not match active child")
        normalized_actor = self.authority_policy.require_transition_actor(actor)
        if result == DelegationReturn.METHOD_RECONSIDERATION_REQUIRED:
            if (
                ReconsiderationTrigger.DELEGATED_INVESTIGATION_RETURNED
                not in self.reconsideration_triggers
            ):
                raise PermissionError("delegation return is not an allowed reconsideration trigger")
            next_status = IntentionStatus.RECONSIDERATION_PENDING
        else:
            next_status = IntentionStatus.ACTIVE
        return self._revise(
            status=next_status,
            at=at,
            reason=f"delegation returned by {normalized_actor}: {result.value}",
        )

    def complete(self, proof: ObjectiveSatisfactionProof, at: datetime) -> RecoveryIntention:
        if self.status != IntentionStatus.ACTIVE:
            raise RuntimeError("only an active intention can complete")
        if proof.objective_fingerprint != self.objective_fingerprint:
            raise PermissionError("completion proof does not match protected objective")
        require_aware(at, "at")
        if proof.verified_at < self.updated_at or proof.verified_at > at or at < self.updated_at:
            raise ValueError("completion proof time is outside intention lifecycle")
        return self._revise(
            status=IntentionStatus.COMPLETED,
            at=at,
            reason="objective verified",
            completion_proof=proof,
            termination_reason=IntentionTerminationReason.OBJECTIVE_VERIFIED,
            terminated_by=proof.verifier,
        )

    def terminate_after_host_authorization(
        self,
        authorization: HostTerminationAuthorization,
        reason: str,
        termination: IntentionTerminationReason,
        at: datetime,
    ) -> RecoveryIntention:
        actor = self.authority_policy.require_termination_actor(authorization.actor)
        if not self.authority_policy.termination_requires_independent_host_authorization:
            raise PermissionError("independent host authorization boundary is required")
        require_aware(at, "at")
        if authorization.authorized_at > at:
            raise ValueError("host authorization cannot postdate termination")
        if self.status in (IntentionStatus.COMPLETED, IntentionStatus.TERMINATED):
            raise RuntimeError("intention is already terminal")
        if termination == IntentionTerminationReason.OBJECTIVE_VERIFIED:
            raise ValueError("use evidence-backed completion for OBJECTIVE_VERIFIED")
        return self._revise(
            status=IntentionStatus.TERMINATED,
            at=at,
            reason=(
                f"{actor}: {require_text(reason, "reason")} [host-"
                f"auth={authorization.authorization_reference}]"
            ),
            termination_reason=termination,
            terminated_by=actor,
        )

    def continuation_expired(
        self, at: datetime, objective_verified: bool, authority_released: bool
    ) -> bool:
        return self.continuation_condition.expired(at, objective_verified, authority_released)


@dataclass(frozen=True, slots=True)
class IntentionTransition:
    sequence: int
    intention_id: RecoveryIntentionId
    from_version: int
    to_version: int
    kind: TransitionKind
    actor: str
    occurred_at: datetime
    objective_fingerprint: str


class RecoveryIntentionRepository(Protocol):
    def save_new(self, intention: RecoveryIntention) -> None: ...
    def find_by_id(self, intention_id: RecoveryIntentionId) -> RecoveryIntention | None: ...
    def compare_and_set(
        self,
        intention_id: RecoveryIntentionId,
        expected_version: int,
        replacement: RecoveryIntention,
    ) -> bool: ...


class InMemoryRecoveryIntentionRepository:
    """Thread-safe process-local repository; M5 supplies durable PostgreSQL persistence."""

    def __init__(self) -> None:
        self._values: dict[RecoveryIntentionId, RecoveryIntention] = {}
        self._lock = threading.RLock()

    def save_new(self, intention: RecoveryIntention) -> None:
        with self._lock:
            if intention.id in self._values:
                raise ValueError("intention already exists")
            self._values[intention.id] = intention

    def find_by_id(self, intention_id: RecoveryIntentionId) -> RecoveryIntention | None:
        with self._lock:
            return self._values.get(intention_id)

    def compare_and_set(
        self,
        intention_id: RecoveryIntentionId,
        expected_version: int,
        replacement: RecoveryIntention,
    ) -> bool:
        with self._lock:
            current = self._values.get(intention_id)
            if current is None:
                raise KeyError(f"unknown intention: {intention_id.value}")
            if current.version != expected_version:
                return False
            if replacement.id != intention_id or replacement.version != expected_version + 1:
                raise ValueError("invalid intention replacement")
            if replacement.objective_fingerprint != current.objective_fingerprint:
                raise PermissionError("B4 transition cannot change protected objective fingerprint")
            self._values[intention_id] = replacement
            return True


class RecoveryIntentionTransitionRecorder(Protocol):
    def record(self, transition: IntentionTransition) -> None: ...


class InMemoryRecoveryIntentionTransitionRecorder:
    def __init__(self) -> None:
        self._events: list[IntentionTransition] = []
        self._lock = threading.Lock()

    def record(self, transition: IntentionTransition) -> None:
        with self._lock:
            self._events.append(replace(transition, sequence=len(self._events) + 1))

    def events(self) -> tuple[IntentionTransition, ...]:
        with self._lock:
            return tuple(self._events)


class RecoveryIntentionService:
    def __init__(
        self,
        repository: RecoveryIntentionRepository,
        recorder: RecoveryIntentionTransitionRecorder | None = None,
    ) -> None:
        self._repository = repository
        self._recorder = recorder or InMemoryRecoveryIntentionTransitionRecorder()

    def create(
        self,
        objective: RecoveryObjective,
        scope_id: MemoryScopeId,
        owner: str,
        method: RecoveryMethodReference,
        at: datetime,
        *,
        rationale: str | None = None,
        continuation: ContinuationCondition | None = None,
        triggers: frozenset[ReconsiderationTrigger] | None = None,
        authority_policy: IntentionAuthorityPolicy | None = None,
        intention_id: RecoveryIntentionId | None = None,
    ) -> RecoveryIntention:
        policy = authority_policy or IntentionAuthorityPolicy.standard(owner)
        value = RecoveryIntention.create(
            intention_id or RecoveryIntentionId.random(),
            objective,
            scope_id,
            owner,
            method,
            rationale or objective.description,
            continuation or ContinuationCondition.until_objective_verified(),
            triggers if triggers is not None else frozenset(ReconsiderationTrigger),
            policy,
            at,
        )
        transition = IntentionTransition(
            0, value.id, -1, 0, TransitionKind.CREATED, owner, at, value.objective_fingerprint
        )
        atomic_create = getattr(self._repository, "save_new_with_transition", None)
        if callable(atomic_create):
            atomic_create(value, transition)
        else:
            self._repository.save_new(value)
            self._recorder.record(transition)
        return value

    def find(self, intention_id: RecoveryIntentionId) -> RecoveryIntention | None:
        return self._repository.find_by_id(intention_id)

    def get(self, intention_id: RecoveryIntentionId) -> RecoveryIntention:
        value = self._repository.find_by_id(intention_id)
        if value is None:
            raise KeyError(f"unknown intention: {intention_id.value}")
        return value

    def _update(
        self,
        intention_id: RecoveryIntentionId,
        expected_version: int,
        actor: str,
        operation: Callable[[RecoveryIntention], RecoveryIntention],
    ) -> RecoveryIntention:
        before = self.get(intention_id)
        if before.version != expected_version:
            raise MechanismVersionConflict("recovery intention version mismatch")
        after = operation(before)
        kind = self._classify(before, after)
        transition = IntentionTransition(
            0,
            intention_id,
            before.version,
            after.version,
            kind,
            require_text(actor, "actor"),
            after.updated_at,
            after.objective_fingerprint,
        )
        atomic_update = getattr(self._repository, "compare_and_set_with_transition", None)
        if callable(atomic_update):
            changed = atomic_update(intention_id, expected_version, after, transition)
        else:
            changed = self._repository.compare_and_set(intention_id, expected_version, after)
            if changed:
                self._recorder.record(transition)
        if not changed:
            raise MechanismVersionConflict("recovery intention changed concurrently")
        return after

    @staticmethod
    def _classify(before: RecoveryIntention, after: RecoveryIntention) -> TransitionKind:
        if (
            after.version != before.version + 1
            or after.objective_fingerprint != before.objective_fingerprint
        ):
            raise PermissionError("invalid B4 transition invariant")
        if before.current_method != after.current_method:
            return TransitionKind.METHOD_CHANGED
        if (
            before.status != IntentionStatus.RECONSIDERATION_PENDING
            and after.status == IntentionStatus.RECONSIDERATION_PENDING
        ):
            return TransitionKind.RECONSIDERATION_REQUESTED
        if before.status != after.status:
            return {
                IntentionStatus.SUSPENDED: TransitionKind.SUSPENDED,
                IntentionStatus.DELEGATED: TransitionKind.DELEGATED,
                IntentionStatus.COMPLETED: TransitionKind.COMPLETED,
                IntentionStatus.TERMINATED: TransitionKind.TERMINATED,
            }.get(
                after.status,
                TransitionKind.RESUMED
                if before.status == IntentionStatus.SUSPENDED
                else TransitionKind.DELEGATION_RETURNED,
            )
        if before.active_plan_reference != after.active_plan_reference:
            return TransitionKind.ACTIVE_PLAN_BOUND
        return TransitionKind.OTHER

    def request_reconsideration(
        self,
        intention_id: RecoveryIntentionId,
        version: int,
        trigger: ReconsiderationTrigger,
        actor: str,
        reason: str,
        at: datetime,
    ) -> RecoveryIntention:
        return self._update(
            intention_id,
            version,
            actor,
            lambda current: current.request_reconsideration(trigger, actor, reason, at),
        )

    def change_method(
        self,
        intention_id: RecoveryIntentionId,
        version: int,
        method: RecoveryMethodReference,
        objective_fingerprint: str,
        actor: str,
        at: datetime,
    ) -> RecoveryIntention:
        return self._update(
            intention_id,
            version,
            actor,
            lambda current: current.change_method(method, objective_fingerprint, actor, at),
        )

    def bind_active_plan(
        self,
        intention_id: RecoveryIntentionId,
        version: int,
        plan_reference: str,
        actor: str,
        at: datetime,
    ) -> RecoveryIntention:
        return self._update(
            intention_id,
            version,
            actor,
            lambda current: current.bind_active_plan(plan_reference, actor, at),
        )

    def suspend(
        self, intention_id: RecoveryIntentionId, version: int, actor: str, reason: str, at: datetime
    ) -> RecoveryIntention:
        return self._update(
            intention_id, version, actor, lambda current: current.suspend(actor, reason, at)
        )

    def resume(
        self, intention_id: RecoveryIntentionId, version: int, actor: str, at: datetime
    ) -> RecoveryIntention:
        return self._update(intention_id, version, actor, lambda current: current.resume(actor, at))

    def delegate(
        self,
        intention_id: RecoveryIntentionId,
        version: int,
        actor: str,
        child_case_id: str,
        at: datetime,
    ) -> RecoveryIntention:
        return self._update(
            intention_id, version, actor, lambda current: current.delegate(actor, child_case_id, at)
        )

    def return_from_delegation(
        self,
        intention_id: RecoveryIntentionId,
        version: int,
        actor: str,
        child_case_id: str,
        result: DelegationReturn,
        at: datetime,
    ) -> RecoveryIntention:
        return self._update(
            intention_id,
            version,
            actor,
            lambda current: current.return_from_delegation(actor, child_case_id, result, at),
        )

    def complete(
        self,
        intention_id: RecoveryIntentionId,
        version: int,
        proof: ObjectiveSatisfactionProof,
        at: datetime,
    ) -> RecoveryIntention:
        return self._update(
            intention_id, version, proof.verifier, lambda current: current.complete(proof, at)
        )

    def terminate_after_host_authorization(
        self,
        intention_id: RecoveryIntentionId,
        version: int,
        authorization: HostTerminationAuthorization,
        reason: str,
        termination: IntentionTerminationReason,
        at: datetime,
    ) -> RecoveryIntention:
        return self._update(
            intention_id,
            version,
            authorization.actor,
            lambda current: current.terminate_after_host_authorization(
                authorization, reason, termination, at
            ),
        )


__all__ = [
    "B4_TRACE",
    "ContinuationCondition",
    "ContinuationKind",
    "DelegationReturn",
    "HostTerminationAuthorization",
    "InMemoryRecoveryIntentionRepository",
    "InMemoryRecoveryIntentionTransitionRecorder",
    "IntentionAuthorityPolicy",
    "IntentionStatus",
    "IntentionTerminationReason",
    "IntentionTransition",
    "ObjectiveFingerprint",
    "ObjectiveSatisfactionProof",
    "RecoveryIntention",
    "RecoveryIntentionId",
    "RecoveryIntentionService",
    "RecoveryMethodReference",
    "ReconsiderationTrigger",
    "TransitionKind",
]
