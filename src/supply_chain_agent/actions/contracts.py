"""Typed action contracts shared by internal, perception and grounding actions."""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Protocol, TypeVar

from ..memory.common import require_aware, require_text


class ActionCategory(StrEnum):
    INTERNAL = "INTERNAL"
    PERCEPTION = "PERCEPTION"
    GROUNDING = "GROUNDING"


class ActionEffect(StrEnum):
    READ_ONLY = "READ_ONLY"
    INTERNAL_WRITE = "INTERNAL_WRITE"
    DOMAIN_WRITE = "DOMAIN_WRITE"


class Capability(StrEnum):
    MEMORY_RETRIEVE = "MEMORY_RETRIEVE"
    MEMORY_UPDATE_WORKING = "MEMORY_UPDATE_WORKING"
    MEMORY_RECORD_EPISODE = "MEMORY_RECORD_EPISODE"
    MEMORY_PROPOSE_SEMANTIC_FACT = "MEMORY_PROPOSE_SEMANTIC_FACT"
    MEMORY_STAGE_PROCEDURE = "MEMORY_STAGE_PROCEDURE"
    MEMORY_REVIEW = "MEMORY_REVIEW"
    REASONING_INVOKE = "REASONING_INVOKE"
    SUPPLY_CHAIN_READ = "SUPPLY_CHAIN_READ"
    SUPPLY_CHAIN_SIMULATE = "SUPPLY_CHAIN_SIMULATE"


@dataclass(frozen=True, slots=True, order=True)
class ActionId:
    value: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "value", require_text(self.value, "action id"))


@dataclass(frozen=True, slots=True, order=True)
class ResourceReference:
    type: str
    id: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "type", require_text(self.type, "resource type"))
        object.__setattr__(self, "id", require_text(self.id, "resource id"))

    def canonical(self) -> str:
        return f"{self.type}:{self.id}"


@dataclass(frozen=True, slots=True)
class CapabilityGrant:
    capability: Capability
    all_resources: bool
    resources: frozenset[ResourceReference] = frozenset()

    def __post_init__(self) -> None:
        if self.all_resources and self.resources:
            raise ValueError("all-resource grant cannot also list resources")
        if not self.all_resources and not self.resources:
            raise ValueError("scoped grant requires at least one resource")

    @classmethod
    def all(cls, capability: Capability) -> CapabilityGrant:
        return cls(capability, True)

    @classmethod
    def scoped(
        cls, capability: Capability, resources: Collection[ResourceReference]
    ) -> CapabilityGrant:
        return cls(capability, False, frozenset(resources))

    def covers(self, requested: frozenset[ResourceReference]) -> bool:
        return self.all_resources or bool(requested) and self.resources.issuperset(requested)


@dataclass(frozen=True, slots=True)
class ActionPrincipal:
    principal_id: str
    grants: frozenset[CapabilityGrant]

    def __post_init__(self) -> None:
        object.__setattr__(self, "principal_id", require_text(self.principal_id, "principal_id"))
        object.__setattr__(self, "grants", frozenset(self.grants))

    def is_authorized(
        self, capability: Capability, resources: frozenset[ResourceReference]
    ) -> bool:
        return any(
            grant.capability == capability and grant.covers(resources) for grant in self.grants
        )


@dataclass(frozen=True, slots=True)
class ActionContext:
    execution_id: str
    correlation_id: str
    principal: ActionPrincipal
    now: datetime
    idempotency_key: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "execution_id", require_text(self.execution_id, "execution_id"))
        object.__setattr__(
            self, "correlation_id", require_text(self.correlation_id, "correlation_id")
        )
        require_aware(self.now, "now")
        if self.idempotency_key is not None:
            normalized = self.idempotency_key.strip()
            object.__setattr__(self, "idempotency_key", normalized or None)


@dataclass(frozen=True, slots=True)
class ActionDescriptor:
    id: ActionId
    name: str
    description: str
    category: ActionCategory
    effect: ActionEffect
    required_capability: Capability
    idempotency_required: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", require_text(self.name, "action name"))
        object.__setattr__(
            self, "description", require_text(self.description, "action description")
        )
        if self.effect != ActionEffect.READ_ONLY and not self.idempotency_required:
            raise ValueError("state-changing actions must require an idempotency key")
        if self.category == ActionCategory.PERCEPTION and self.effect != ActionEffect.READ_ONLY:
            raise ValueError("perception actions must be read-only")
        if self.category == ActionCategory.GROUNDING and self.effect != ActionEffect.DOMAIN_WRITE:
            raise ValueError("grounding actions must declare a domain write")


@dataclass(frozen=True, slots=True)
class PreconditionCheck:
    allowed: bool
    code: str
    reason: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "code", require_text(self.code, "precondition code"))
        object.__setattr__(self, "reason", require_text(self.reason, "precondition reason"))

    @classmethod
    def pass_(cls) -> PreconditionCheck:
        return cls(True, "OK", "All action preconditions passed")

    @classmethod
    def reject(cls, code: str, reason: str) -> PreconditionCheck:
        return cls(False, code, reason)


class ActionFailureCode(StrEnum):
    UNKNOWN_ACTION = "UNKNOWN_ACTION"
    INPUT_TYPE_MISMATCH = "INPUT_TYPE_MISMATCH"
    OUTPUT_TYPE_MISMATCH = "OUTPUT_TYPE_MISMATCH"
    AUTHORIZATION_DENIED = "AUTHORIZATION_DENIED"
    PRECONDITION_FAILED = "PRECONDITION_FAILED"
    INVALID_INPUT = "INVALID_INPUT"
    NOT_FOUND = "NOT_FOUND"
    CONFLICT = "CONFLICT"
    RESOURCE_BUDGET_EXHAUSTED = "RESOURCE_BUDGET_EXHAUSTED"
    MISSING_IDEMPOTENCY_KEY = "MISSING_IDEMPOTENCY_KEY"
    IDEMPOTENCY_KEY_REUSED = "IDEMPOTENCY_KEY_REUSED"
    OPERATION_IN_PROGRESS = "OPERATION_IN_PROGRESS"
    PREVIOUS_ATTEMPT_FAILED = "PREVIOUS_ATTEMPT_FAILED"
    UNKNOWN_OUTCOME = "UNKNOWN_OUTCOME"
    TRANSIENT_FAILURE = "TRANSIENT_FAILURE"
    PERMANENT_FAILURE = "PERMANENT_FAILURE"


class ActionStatus(StrEnum):
    SUCCEEDED = "SUCCEEDED"
    REJECTED = "REJECTED"
    FAILED = "FAILED"
    IN_PROGRESS = "IN_PROGRESS"
    ALREADY_COMPLETED = "ALREADY_COMPLETED"


@dataclass(frozen=True, slots=True)
class ActionFailure:
    code: ActionFailureCode
    message: str
    retryable: bool = False
    outcome_unknown: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "message", require_text(self.message, "failure message"))
        if self.outcome_unknown and self.retryable:
            raise ValueError("unknown outcomes must not be marked retryable")


@dataclass(frozen=True, slots=True)
class ActionReceipt:
    action_id: ActionId
    operation_id: str
    principal_id: str
    correlation_id: str
    started_at: datetime
    completed_at: datetime
    result_reference: str | None = None
    attributes: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for name in ("operation_id", "principal_id", "correlation_id"):
            object.__setattr__(self, name, require_text(getattr(self, name), name))
        require_aware(self.started_at, "started_at")
        require_aware(self.completed_at, "completed_at")
        if self.completed_at < self.started_at:
            raise ValueError("completed_at precedes started_at")
        object.__setattr__(self, "attributes", MappingProxyType(dict(self.attributes)))


@dataclass(frozen=True, slots=True)
class ActionResult[OutputT]:
    status: ActionStatus
    value: OutputT | None = None
    failure: ActionFailure | None = None
    receipt: ActionReceipt | None = None

    def __post_init__(self) -> None:
        if self.status == ActionStatus.SUCCEEDED:
            if self.value is None or self.receipt is None or self.failure is not None:
                raise ValueError("successful action result requires value and receipt only")
        elif self.status == ActionStatus.ALREADY_COMPLETED:
            if self.receipt is None or self.value is not None or self.failure is not None:
                raise ValueError("duplicate result contains receipt only")
        elif self.failure is None or self.value is not None or self.receipt is not None:
            raise ValueError("unsuccessful result requires failure only")


InputT = TypeVar("InputT")
OutputT = TypeVar("OutputT")


class ActionHandler(Protocol[InputT, OutputT]):
    @property
    def descriptor(self) -> ActionDescriptor: ...
    @property
    def input_type(self) -> type[InputT]: ...
    @property
    def output_type(self) -> type[OutputT]: ...
    def resources(self, value: InputT) -> frozenset[ResourceReference]: ...
    def precondition(self, context: ActionContext, value: InputT) -> PreconditionCheck: ...
    def execute(self, context: ActionContext, value: InputT) -> OutputT: ...
    def fingerprint(self, value: InputT) -> str: ...
    def result_reference(self, output: OutputT) -> str | None: ...


class ActionExecutionError(Exception):
    def __init__(
        self,
        code: ActionFailureCode,
        message: str,
        retryable: bool = False,
        outcome_unknown: bool = False,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable
        self.outcome_unknown = outcome_unknown


@dataclass(frozen=True, slots=True)
class ActionLedgerKey:
    principal_id: str
    action_id: ActionId
    idempotency_key: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "principal_id", require_text(self.principal_id, "principal_id"))
        object.__setattr__(
            self, "idempotency_key", require_text(self.idempotency_key, "idempotency_key")
        )


class LedgerState(StrEnum):
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    UNKNOWN_OUTCOME = "UNKNOWN_OUTCOME"


@dataclass(frozen=True, slots=True)
class LedgerEntry:
    fingerprint: str
    operation_id: str
    state: LedgerState
    receipt: ActionReceipt | None = None
    failure: ActionFailure | None = None
    started_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class LedgerInspection:
    status: str
    entry: LedgerEntry | None = None


class Clock(Protocol):
    def __call__(self) -> datetime: ...


ActionResources = Callable[[InputT], Collection[ResourceReference]]
