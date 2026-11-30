"""Framework-neutral contracts for the LangGraph cognitive-cycle controller.

The graph owns sequencing and interrupt/checkpoint behavior. Implementations of
CognitiveCycleOperations delegate to CoALA services, B1/B2/B3/B4/B6 mechanisms,
planners, domain authority and repositories; those services remain independently testable.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, fields
from enum import StrEnum
from typing import Protocol


def _required(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} cannot be blank")
    return value.strip()


def _optional(value: str | None) -> str:
    return value.strip() if isinstance(value, str) else ""


def _unit(value: float, name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0.0 <= value <= 1.0:
        raise ValueError(f"{name} must be in [0, 1]")


class InterpretationOutcome(StrEnum):
    READY = "READY"
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"
    OUT_OF_SCOPE = "OUT_OF_SCOPE"
    UNKNOWN = "UNKNOWN"


class EvidenceDisposition(StrEnum):
    READY = "READY"
    NEEDS_EXTERNAL_EVIDENCE = "NEEDS_EXTERNAL_EVIDENCE"
    IMPASSE = "IMPASSE"
    FAILED = "FAILED"


class EvidenceAcceptance(StrEnum):
    ACCEPTED = "ACCEPTED"
    IMPASSE = "IMPASSE"
    REJECTED = "REJECTED"


class WorkspaceDisposition(StrEnum):
    ADMITTED = "ADMITTED"
    INCOMPLETE = "INCOMPLETE"
    INSUFFICIENT_CAPACITY = "INSUFFICIENT_CAPACITY"
    FAILED = "FAILED"


class EvaluationDisposition(StrEnum):
    SELECTED = "SELECTED"
    NEEDS_MORE_SEARCH = "NEEDS_MORE_SEARCH"
    NEEDS_EVIDENCE = "NEEDS_EVIDENCE"
    IMPASSE = "IMPASSE"
    NO_FEASIBLE_CANDIDATE = "NO_FEASIBLE_CANDIDATE"


class ImpasseDisposition(StrEnum):
    RESOLVED = "RESOLVED"
    UNRESOLVED = "UNRESOLVED"
    ESCALATE = "ESCALATE"


class IntentionAction(StrEnum):
    CONTINUE = "CONTINUE"
    RECONSIDER = "RECONSIDER"
    CHANGE_METHOD = "CHANGE_METHOD"
    SUSPEND = "SUSPEND"
    ESCALATE = "ESCALATE"
    TERMINATE = "TERMINATE"


class MetaControlAction(StrEnum):
    CONTINUE = "CONTINUE"
    REQUEST_EVIDENCE = "REQUEST_EVIDENCE"
    REDUCE_COMPUTATION = "REDUCE_COMPUTATION"
    INTERRUPT_FOR_HUMAN = "INTERRUPT_FOR_HUMAN"
    STOP = "STOP"


class HumanControlAction(StrEnum):
    CONTINUE = "CONTINUE"
    PROVIDE_EVIDENCE = "PROVIDE_EVIDENCE"
    REDUCE_COMPUTATION = "REDUCE_COMPUTATION"
    ABORT = "ABORT"


class AuthorizationDisposition(StrEnum):
    NO_APPROVAL_REQUIRED = "NO_APPROVAL_REQUIRED"
    REQUIRES_APPROVAL = "REQUIRES_APPROVAL"
    DENIED = "DENIED"


class ApprovalDisposition(StrEnum):
    APPROVED = "APPROVED"
    DENIED = "DENIED"
    EXPIRED = "EXPIRED"
    INVALID = "INVALID"
    NOT_FOUND = "NOT_FOUND"


class RevalidationDisposition(StrEnum):
    VALID = "VALID"
    STALE = "STALE"
    DENIED = "DENIED"
    NEEDS_EVIDENCE = "NEEDS_EVIDENCE"


class ExecutionDisposition(StrEnum):
    SUCCEEDED = "SUCCEEDED"
    UNKNOWN_OUTCOME = "UNKNOWN_OUTCOME"
    REJECTED = "REJECTED"
    FAILED = "FAILED"


class ObservationDisposition(StrEnum):
    OBJECTIVE_SATISFIED = "OBJECTIVE_SATISFIED"
    RECONSIDER = "RECONSIDER"
    NEEDS_EVIDENCE = "NEEDS_EVIDENCE"
    NOT_VERIFIED = "NOT_VERIFIED"


class WorkingMemoryUpdateDisposition(StrEnum):
    UPDATED = "UPDATED"
    CONFLICT = "CONFLICT"
    FAILED = "FAILED"


@dataclass(frozen=True, slots=True)
class UncertaintyReference:
    assessment_id: str
    version: int
    execution_id: str
    memory_scope_id: str

    def __post_init__(self) -> None:
        for name in ("assessment_id", "execution_id", "memory_scope_id"):
            object.__setattr__(self, name, _required(getattr(self, name), name))
        if self.version < 1:
            raise ValueError("uncertainty assessment version must be positive")


@dataclass(frozen=True, slots=True)
class CycleContext:
    request_id: str
    execution_id: str
    memory_scope_id: str
    request: str
    normalized_intent: str = ""
    summary: str = ""
    clarification_context: str = ""
    clarification_response_id: str = ""
    clarification_round: int = 0
    working_memory_id: str = ""
    working_memory_version: int = 0
    evidence_set_id: str = ""
    evidence_request_count: int = 0
    evidence_response_id: str = ""
    workspace_snapshot_id: str = ""
    intention_id: str = ""
    intention_version: int = 0
    planning_method_id: str = ""
    planning_candidate_plan_reference: str = ""
    intention_objective_fingerprint: str = ""
    planner_budget_scale_percent: int = 100
    planner_budget_downshift_reason: str = ""
    planner_id: str = ""
    planner_session_id: str = ""
    candidate_set_id: str = ""
    planning_round: int = 0
    planner_candidate_count: int = 0
    planner_termination_reason: str = ""
    reconsideration_count: int = 0
    meta_control_round: int = 0
    selected_candidate_id: str = ""
    impasse_case_id: str = ""
    impasse_investigation_reference: str = ""
    recovery_procedure_draft_id: str = ""
    approval_id: str = ""
    approval_response_id: str = ""
    approver_id: str = ""
    approval_decision: str = ""
    approval_evidence_reference: str = ""
    human_control_response_id: str = ""
    human_control_actor_id: str = ""
    human_control_audit_reference: str = ""
    human_control_actor_audit_id: str = ""
    state_changing_candidate: bool = False
    uncertainty_assessment_id: str = ""
    uncertainty_assessment_version: int = 0
    evidence_maximum_uncertainty: float = 0.0
    meta_control_maximum_uncertainty: float = 0.0
    execution_operation_id: str = ""
    execution_result_reference: str = ""
    observation_id: str = ""
    observation_disposition: str = ""
    observation_memory_retry_count: int = 0
    decision_status: str = "CREATED"
    last_reason: str = ""

    def __post_init__(self) -> None:
        for name in ("request_id", "execution_id", "memory_scope_id", "request"):
            object.__setattr__(self, name, _required(getattr(self, name), name))
        for field in fields(self):
            value = getattr(self, field.name)
            if isinstance(value, str):
                object.__setattr__(self, field.name, value.strip())
        if not 1 <= self.planner_budget_scale_percent <= 100:
            raise ValueError("planner budget scale must be in [1, 100]")
        if self.planner_budget_scale_percent == 100 and self.planner_budget_downshift_reason:
            raise ValueError("unchanged planner budget cannot carry a downshift reason")
        counters = (
            self.clarification_round,
            self.working_memory_version,
            self.evidence_request_count,
            self.intention_version,
            self.planning_round,
            self.planner_candidate_count,
            self.reconsideration_count,
            self.meta_control_round,
            self.uncertainty_assessment_version,
            self.observation_memory_retry_count,
        )
        if any(value < 0 for value in counters):
            raise ValueError("cycle counters and versions cannot be negative")
        if self.planning_method_id and not self.planning_candidate_plan_reference:
            raise ValueError(
                "planning method and candidate-plan reference must be supplied together"
            )
        if self.planning_candidate_plan_reference and not self.planning_method_id:
            raise ValueError("candidate-plan reference requires a planning method")
        if self.intention_objective_fingerprint:
            if not re.fullmatch(r"[0-9a-f]{64}", self.intention_objective_fingerprint):
                raise ValueError("intention objective fingerprint must be lowercase SHA-256 hex")
            if not self.intention_id:
                raise ValueError("absent intention cannot carry an objective fingerprint")
        _unit(self.evidence_maximum_uncertainty, "evidence_maximum_uncertainty")
        _unit(self.meta_control_maximum_uncertainty, "meta_control_maximum_uncertainty")
        if bool(self.uncertainty_assessment_id) != (self.uncertainty_assessment_version > 0):
            raise ValueError(
                "uncertainty assessment ID and positive version must be supplied together"
            )

    @classmethod
    def from_state(cls, state: Mapping[str, object]) -> CycleContext:
        values = {field.name: state.get(field.name, field.default) for field in fields(cls)}
        return cls(**values)  # type: ignore[arg-type]

    def require_uncertainty_reference(self) -> UncertaintyReference:
        if not self.uncertainty_assessment_id or self.uncertainty_assessment_version < 1:
            raise RuntimeError("current B6 uncertainty assessment reference is required")
        return UncertaintyReference(
            self.uncertainty_assessment_id,
            self.uncertainty_assessment_version,
            self.execution_id,
            self.memory_scope_id,
        )

    def child_context(
        self, *, case_id: str = "", investigation_reference: str = ""
    ) -> CycleContext:
        """Create the restricted B2 view; omit request text, objective and method authority."""
        return CycleContext(
            request_id=self.request_id,
            execution_id=self.execution_id,
            memory_scope_id=self.memory_scope_id,
            request="B2 child investigation",
            working_memory_id=self.working_memory_id,
            working_memory_version=self.working_memory_version,
            evidence_set_id=self.evidence_set_id,
            evidence_request_count=self.evidence_request_count,
            evidence_response_id=self.evidence_response_id,
            workspace_snapshot_id=self.workspace_snapshot_id,
            intention_id=self.intention_id,
            intention_version=self.intention_version,
            planner_id=self.planner_id,
            planner_session_id=self.planner_session_id,
            candidate_set_id=self.candidate_set_id,
            planning_round=self.planning_round,
            planner_candidate_count=self.planner_candidate_count,
            selected_candidate_id=self.selected_candidate_id,
            impasse_case_id=case_id or self.impasse_case_id,
            impasse_investigation_reference=investigation_reference
            or self.impasse_investigation_reference,
            uncertainty_assessment_id=self.uncertainty_assessment_id,
            uncertainty_assessment_version=self.uncertainty_assessment_version,
            last_reason=self.last_reason,
        )


@dataclass(frozen=True, slots=True)
class InterpretationResult:
    outcome: InterpretationOutcome
    normalized_intent: str
    summary: str

    def __post_init__(self) -> None:
        if not isinstance(self.outcome, InterpretationOutcome):
            raise TypeError("outcome must be an InterpretationOutcome")
        object.__setattr__(
            self, "normalized_intent", _required(self.normalized_intent, "normalized_intent")
        )
        object.__setattr__(self, "summary", _required(self.summary, "summary"))


@dataclass(frozen=True, slots=True)
class RequestInterpretationRequest:
    """Bounded input passed to the framework-specific request interpreter."""

    original_text: str
    clarification_context: str = ""
    clarification_round: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(self, "original_text", _required(self.original_text, "original_text"))
        object.__setattr__(self, "clarification_context", _optional(self.clarification_context))
        if len(self.original_text) > 8_000 or len(self.clarification_context) > 8_000:
            raise ValueError("request interpretation input exceeds 8000 characters")
        if self.clarification_round < 0:
            raise ValueError("clarification_round cannot be negative")


class RequestInterpreter(Protocol):
    """Application-facing port implemented by LangChain or a deterministic test adapter."""

    def interpret(self, request: RequestInterpretationRequest) -> InterpretationResult: ...


@dataclass(frozen=True, slots=True)
class ContextLoaded:
    working_memory_id: str
    working_memory_version: int
    intention_id: str = ""
    intention_version: int = 0
    planning_method_id: str = ""
    planning_candidate_plan_reference: str = ""
    intention_objective_fingerprint: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "working_memory_id", _required(self.working_memory_id, "working_memory_id")
        )
        object.__setattr__(self, "intention_id", _optional(self.intention_id))
        object.__setattr__(self, "planning_method_id", _optional(self.planning_method_id))
        object.__setattr__(
            self,
            "planning_candidate_plan_reference",
            _optional(self.planning_candidate_plan_reference),
        )
        object.__setattr__(
            self, "intention_objective_fingerprint", _optional(self.intention_objective_fingerprint)
        )
        if self.working_memory_version < 0 or self.intention_version < 0:
            raise ValueError("memory and intention versions cannot be negative")
        if bool(self.planning_method_id) != bool(self.planning_candidate_plan_reference):
            raise ValueError("B4 method and candidate-plan reference must be supplied together")
        if self.intention_objective_fingerprint and not re.fullmatch(
            r"[0-9a-f]{64}", self.intention_objective_fingerprint
        ):
            raise ValueError("intention objective fingerprint must be lowercase SHA-256 hex")
        if not self.intention_id and (
            self.intention_version
            or self.planning_method_id
            or self.intention_objective_fingerprint
        ):
            raise ValueError("absent intention cannot carry a version or method binding")


@dataclass(frozen=True, slots=True)
class EvidenceRetrieved:
    disposition: EvidenceDisposition
    evidence_set_id: str
    maximum_uncertainty: float
    reason: str
    working_memory_id: str = ""
    working_memory_version: int = 0

    def __post_init__(self) -> None:
        if not isinstance(self.disposition, EvidenceDisposition):
            raise TypeError("disposition must be an EvidenceDisposition")
        object.__setattr__(self, "evidence_set_id", _optional(self.evidence_set_id))
        object.__setattr__(self, "working_memory_id", _optional(self.working_memory_id))
        object.__setattr__(self, "reason", _required(self.reason, "reason"))
        _unit(self.maximum_uncertainty, "maximum_uncertainty")
        if self.working_memory_version < 0 or (
            not self.working_memory_id and self.working_memory_version
        ):
            raise ValueError("working-memory identity/version must be supplied together")
        if self.disposition == EvidenceDisposition.READY and not self.evidence_set_id:
            raise ValueError("ready retrieval requires an evidence-set reference")


@dataclass(frozen=True, slots=True)
class EvidenceAccepted:
    acceptance: EvidenceAcceptance
    evidence_set_id: str
    reason: str

    def __post_init__(self) -> None:
        if not isinstance(self.acceptance, EvidenceAcceptance):
            raise TypeError("acceptance must be an EvidenceAcceptance")
        object.__setattr__(self, "evidence_set_id", _optional(self.evidence_set_id))
        object.__setattr__(self, "reason", _required(self.reason, "reason"))
        if self.acceptance == EvidenceAcceptance.ACCEPTED and not self.evidence_set_id:
            raise ValueError("accepted evidence requires an evidence-set reference")


@dataclass(frozen=True, slots=True)
class WorkspacePrepared:
    disposition: WorkspaceDisposition
    workspace_snapshot_id: str
    reason: str

    def __post_init__(self) -> None:
        if not isinstance(self.disposition, WorkspaceDisposition):
            raise TypeError("disposition must be a WorkspaceDisposition")
        object.__setattr__(self, "workspace_snapshot_id", _optional(self.workspace_snapshot_id))
        object.__setattr__(self, "reason", _required(self.reason, "reason"))
        if (
            self.disposition in (WorkspaceDisposition.ADMITTED, WorkspaceDisposition.INCOMPLETE)
            and not self.workspace_snapshot_id
        ):
            raise ValueError("admitted or partial workspace requires a snapshot reference")


@dataclass(frozen=True, slots=True)
class PlanningPrepared:
    planner_id: str
    planner_session_id: str
    candidate_set_id: str
    candidate_count: int
    termination_reason: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "planner_id", _required(self.planner_id, "planner_id"))
        object.__setattr__(
            self, "planner_session_id", _required(self.planner_session_id, "planner_session_id")
        )
        object.__setattr__(self, "candidate_set_id", _optional(self.candidate_set_id))
        object.__setattr__(
            self, "termination_reason", _required(self.termination_reason, "termination_reason")
        )
        if self.candidate_count < 0 or (self.candidate_count and not self.candidate_set_id):
            raise ValueError(
                "non-empty candidate set requires a reference and count cannot be negative"
            )


@dataclass(frozen=True, slots=True)
class CandidateEvaluation:
    disposition: EvaluationDisposition
    selected_candidate_id: str
    reason: str

    def __post_init__(self) -> None:
        if not isinstance(self.disposition, EvaluationDisposition):
            raise TypeError("disposition must be an EvaluationDisposition")
        object.__setattr__(self, "selected_candidate_id", _optional(self.selected_candidate_id))
        object.__setattr__(self, "reason", _required(self.reason, "reason"))
        if (self.disposition == EvaluationDisposition.SELECTED) != bool(self.selected_candidate_id):
            raise ValueError("only a selected evaluation may carry a selected candidate reference")


@dataclass(frozen=True, slots=True)
class ImpasseOpened:
    case_id: str
    reason: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "case_id", _required(self.case_id, "case_id"))
        object.__setattr__(self, "reason", _required(self.reason, "reason"))


@dataclass(frozen=True, slots=True)
class ImpasseInvestigated:
    investigation_reference: str
    summary: str

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "investigation_reference",
            _required(self.investigation_reference, "investigation_reference"),
        )
        object.__setattr__(self, "summary", _required(self.summary, "summary"))


@dataclass(frozen=True, slots=True)
class ImpasseResolved:
    disposition: ImpasseDisposition
    findings_reference: str
    reason: str
    recovery_procedure_draft_id: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.disposition, ImpasseDisposition):
            raise TypeError("disposition must be an ImpasseDisposition")
        object.__setattr__(self, "findings_reference", _optional(self.findings_reference))
        object.__setattr__(self, "reason", _required(self.reason, "reason"))
        object.__setattr__(
            self, "recovery_procedure_draft_id", _optional(self.recovery_procedure_draft_id)
        )
        if self.disposition == ImpasseDisposition.RESOLVED and not self.findings_reference:
            raise ValueError("resolved impasse requires validated findings")
        if self.disposition != ImpasseDisposition.RESOLVED and self.recovery_procedure_draft_id:
            raise ValueError("unresolved impasse cannot emit a reusable procedure draft")


@dataclass(frozen=True, slots=True)
class IntentionGovernance:
    action: IntentionAction
    intention_id: str
    intention_version: int
    reason: str
    planning_method_id: str = ""
    planning_candidate_plan_reference: str = ""
    intention_objective_fingerprint: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.action, IntentionAction):
            raise TypeError("action must be an IntentionAction")
        for name in ("intention_id", "reason"):
            object.__setattr__(self, name, _required(getattr(self, name), name))
        for name in (
            "planning_method_id",
            "planning_candidate_plan_reference",
            "intention_objective_fingerprint",
        ):
            object.__setattr__(self, name, _optional(getattr(self, name)))
        if self.intention_version < 0:
            raise ValueError("intention version cannot be negative")
        if bool(self.planning_method_id) != bool(self.planning_candidate_plan_reference):
            raise ValueError("method and plan reference must be supplied together")
        if self.intention_objective_fingerprint and not re.fullmatch(
            r"[0-9a-f]{64}", self.intention_objective_fingerprint
        ):
            raise ValueError("objective fingerprint must be lowercase SHA-256 hex")


@dataclass(frozen=True, slots=True)
class PlannerBudgetDownshift:
    policy_id: str
    reduction_percent: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "policy_id", _required(self.policy_id, "policy_id"))
        if not 1 <= self.reduction_percent <= 90:
            raise ValueError("planner budget reduction must be in [1, 90]")


@dataclass(frozen=True, slots=True)
class MetaControlDecision:
    action: MetaControlAction
    explanation: str
    maximum_uncertainty: float
    planner_budget_downshift: PlannerBudgetDownshift | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.action, MetaControlAction):
            raise TypeError("action must be a MetaControlAction")
        object.__setattr__(self, "explanation", _required(self.explanation, "explanation"))
        _unit(self.maximum_uncertainty, "maximum_uncertainty")
        if (self.action == MetaControlAction.REDUCE_COMPUTATION) != (
            self.planner_budget_downshift is not None
        ):
            raise ValueError("REDUCE_COMPUTATION requires exactly one typed budget downshift")


@dataclass(frozen=True, slots=True)
class HumanControlResolution:
    action: HumanControlAction
    actor_id: str
    response_reference: str
    reason: str

    def __post_init__(self) -> None:
        if not isinstance(self.action, HumanControlAction):
            raise TypeError("action must be a HumanControlAction")
        for name in ("actor_id", "response_reference", "reason"):
            object.__setattr__(self, name, _required(getattr(self, name), name))


@dataclass(frozen=True, slots=True)
class AuthorizationPrepared:
    disposition: AuthorizationDisposition
    state_changing: bool
    approval_id: str
    reason: str

    def __post_init__(self) -> None:
        if not isinstance(self.disposition, AuthorizationDisposition):
            raise TypeError("disposition must be an AuthorizationDisposition")
        object.__setattr__(self, "approval_id", _optional(self.approval_id))
        object.__setattr__(self, "reason", _required(self.reason, "reason"))
        if (
            self.state_changing
            and self.disposition == AuthorizationDisposition.NO_APPROVAL_REQUIRED
        ):
            raise PermissionError("state-changing candidate cannot bypass explicit approval")
        if (self.disposition == AuthorizationDisposition.REQUIRES_APPROVAL) != bool(
            self.state_changing and self.approval_id
        ):
            raise ValueError(
                "approval-required outcome must bind a state-changing candidate to an approval ID"
            )
        if self.disposition == AuthorizationDisposition.NO_APPROVAL_REQUIRED and self.approval_id:
            raise ValueError("no-approval decision cannot carry an approval ID")


@dataclass(frozen=True, slots=True)
class ApprovalResolved:
    disposition: ApprovalDisposition
    approval_id: str
    candidate_id: str
    candidate_set_id: str
    intention_id: str
    intention_version: int
    approver_id: str
    evidence_reference: str
    reason: str

    def __post_init__(self) -> None:
        if not isinstance(self.disposition, ApprovalDisposition):
            raise TypeError("disposition must be an ApprovalDisposition")
        for name in ("approval_id", "candidate_id", "candidate_set_id", "intention_id", "reason"):
            object.__setattr__(self, name, _required(getattr(self, name), name))
        object.__setattr__(self, "approver_id", _optional(self.approver_id))
        object.__setattr__(self, "evidence_reference", _optional(self.evidence_reference))
        if self.intention_version < 0:
            raise ValueError("intention version cannot be negative")
        if self.disposition == ApprovalDisposition.APPROVED and (
            not self.approver_id or not self.evidence_reference
        ):
            raise ValueError("approved response requires approver identity and evidence reference")


@dataclass(frozen=True, slots=True)
class PlanRevalidation:
    disposition: RevalidationDisposition
    reason: str

    def __post_init__(self) -> None:
        if not isinstance(self.disposition, RevalidationDisposition):
            raise TypeError("disposition must be a RevalidationDisposition")
        object.__setattr__(self, "reason", _required(self.reason, "reason"))


@dataclass(frozen=True, slots=True)
class AuthorizedExecution:
    disposition: ExecutionDisposition
    operation_id: str
    result_reference: str
    reason: str

    def __post_init__(self) -> None:
        if not isinstance(self.disposition, ExecutionDisposition):
            raise TypeError("disposition must be an ExecutionDisposition")
        object.__setattr__(self, "operation_id", _required(self.operation_id, "operation_id"))
        object.__setattr__(self, "result_reference", _optional(self.result_reference))
        object.__setattr__(self, "reason", _required(self.reason, "reason"))


@dataclass(frozen=True, slots=True)
class ExternalObservation:
    disposition: ObservationDisposition
    observation_id: str
    evidence_set_id: str
    reason: str

    def __post_init__(self) -> None:
        if not isinstance(self.disposition, ObservationDisposition):
            raise TypeError("disposition must be an ObservationDisposition")
        object.__setattr__(self, "observation_id", _required(self.observation_id, "observation_id"))
        object.__setattr__(self, "evidence_set_id", _optional(self.evidence_set_id))
        object.__setattr__(self, "reason", _required(self.reason, "reason"))


@dataclass(frozen=True, slots=True)
class WorkingMemoryUpdated:
    disposition: WorkingMemoryUpdateDisposition
    working_memory_id: str
    working_memory_version: int
    reason: str

    def __post_init__(self) -> None:
        if not isinstance(self.disposition, WorkingMemoryUpdateDisposition):
            raise TypeError("disposition must be a WorkingMemoryUpdateDisposition")
        object.__setattr__(self, "working_memory_id", _optional(self.working_memory_id))
        object.__setattr__(self, "reason", _required(self.reason, "reason"))
        if self.working_memory_version < 0:
            raise ValueError("working-memory version cannot be negative")
        if self.disposition == WorkingMemoryUpdateDisposition.UPDATED and (
            not self.working_memory_id or self.working_memory_version < 1
        ):
            raise ValueError("updated working memory requires an ID and positive version")


@dataclass(frozen=True, slots=True)
class EpisodeRecorded:
    episode_id: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "episode_id", _required(self.episode_id, "episode_id"))


class CognitiveCycleOperations(Protocol):
    """Host adapter composing memory, mechanisms, planners, domain authority and persistence."""

    def interpret(self, context: CycleContext) -> InterpretationResult: ...
    def record_clarification(self, context: CycleContext) -> None: ...
    def load_context(self, context: CycleContext) -> ContextLoaded: ...
    def assess_uncertainty(
        self, context: CycleContext, trigger_id: str
    ) -> UncertaintyReference: ...
    def retrieve_evidence(self, context: CycleContext) -> EvidenceRetrieved: ...
    def accept_external_evidence(self, context: CycleContext) -> EvidenceAccepted: ...
    def prepare_workspace(self, context: CycleContext) -> WorkspacePrepared: ...
    def propose_candidates(self, context: CycleContext) -> PlanningPrepared: ...
    def evaluate_candidates(self, context: CycleContext) -> CandidateEvaluation: ...
    def open_impasse(self, context: CycleContext) -> ImpasseOpened: ...
    def investigate_impasse(self, context: CycleContext) -> ImpasseInvestigated: ...
    def validate_impasse_return(self, context: CycleContext) -> ImpasseResolved: ...
    def govern_intention(self, context: CycleContext) -> IntentionGovernance: ...
    def govern_meta_control(self, context: CycleContext) -> MetaControlDecision: ...
    def resolve_human_control(self, context: CycleContext) -> HumanControlResolution: ...
    def prepare_authorization(self, context: CycleContext) -> AuthorizationPrepared: ...
    def resolve_approval(self, context: CycleContext) -> ApprovalResolved: ...
    def revalidate_plan(self, context: CycleContext) -> PlanRevalidation: ...
    def execute_authorized_candidate(self, context: CycleContext) -> AuthorizedExecution: ...
    def observe_and_reconcile(self, context: CycleContext) -> ExternalObservation: ...
    def update_working_memory_from_observation(
        self, context: CycleContext, observation: ExternalObservation
    ) -> WorkingMemoryUpdated: ...
    def update_working_memory_from_stored_observation(
        self, context: CycleContext
    ) -> WorkingMemoryUpdated: ...
    def record_outcome_episode(self, context: CycleContext) -> EpisodeRecorded: ...
    def record_escalation(self, context: CycleContext, reason: str) -> None: ...
