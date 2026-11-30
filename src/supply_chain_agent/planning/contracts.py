"""Framework-independent contracts for bounded, simulator-backed planning strategies."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Protocol

from ..memory.common import EvidenceReference, require_aware, require_text, unique_preserving_order
from ..simulator.commands import SimulationCommand


class PlannerId(StrEnum):
    COT_SEQUENTIAL = "COT_SEQUENTIAL"
    TOT_BOUNDED_SEARCH = "TOT_BOUNDED_SEARCH"
    RAP_INSPIRED_MCTS = "RAP_INSPIRED_MCTS"


class PlannerTerminationReason(StrEnum):
    COMPLETED = "COMPLETED"
    STOPPED_BY_STRATEGY = "STOPPED_BY_STRATEGY"
    INVALID_PROPOSAL = "INVALID_PROPOSAL"
    SEARCH_BUDGET_EXHAUSTED = "SEARCH_BUDGET_EXHAUSTED"
    NO_AVAILABLE_ACTIONS = "NO_AVAILABLE_ACTIONS"
    NO_FEASIBLE_CANDIDATES = "NO_FEASIBLE_CANDIDATES"
    MAX_DEPTH_REACHED = "MAX_DEPTH_REACHED"


class PlanningComplexity(StrEnum):
    LOW = "LOW"
    MODERATE = "MODERATE"
    HIGH = "HIGH"


@dataclass(frozen=True, slots=True)
class PlannerBudget:
    max_depth: int
    max_expansions: int
    max_evaluations: int
    max_model_calls: int
    max_rollouts: int
    max_candidates: int
    max_runtime: timedelta
    deadline: datetime

    def __post_init__(self) -> None:
        if min(self.max_depth, self.max_expansions, self.max_evaluations, self.max_candidates) < 1:
            raise ValueError("structural planner limits must be positive")
        if self.max_model_calls < 0 or self.max_rollouts < 0:
            raise ValueError("model-call and rollout limits cannot be negative")
        if self.max_runtime <= timedelta(0):
            raise ValueError("max_runtime must be positive")
        require_aware(self.deadline, "deadline")

    def scale_compute_resources(self, scale_percent: int) -> PlannerBudget:
        if not 1 <= scale_percent <= 100:
            raise ValueError("planner compute scale must be in [1,100]")
        if scale_percent == 100:
            return self
        return PlannerBudget(
            self.max_depth,
            max(1, self.max_expansions * scale_percent // 100),
            max(1, self.max_evaluations * scale_percent // 100),
            self.max_model_calls * scale_percent // 100,
            self.max_rollouts * scale_percent // 100,
            self.max_candidates,
            max(timedelta(milliseconds=1), self.max_runtime * scale_percent / 100),
            self.deadline,
        )


@dataclass(frozen=True, slots=True)
class PlanningAction:
    planning_action_id: str
    descriptor_id: str
    description: str
    command: SimulationCommand
    estimated_utility: float
    risk_estimate: float
    supporting_evidence: tuple[EvidenceReference, ...] = ()
    assumptions: tuple[str, ...] = ()
    requires_approval: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "planning_action_id", require_text(self.planning_action_id, "planning_action_id")
        )
        object.__setattr__(self, "descriptor_id", require_text(self.descriptor_id, "descriptor_id"))
        object.__setattr__(self, "description", require_text(self.description, "description"))
        if self.planning_action_id != self.command.command_id:
            raise ValueError("planning_action_id must equal simulator command_id")
        if not 0.0 <= self.estimated_utility <= 1.0:
            raise ValueError("estimated_utility must be in [0,1]")
        if not 0.0 <= self.risk_estimate <= 1.0:
            raise ValueError("risk_estimate must be in [0,1]")
        object.__setattr__(
            self, "supporting_evidence", unique_preserving_order(self.supporting_evidence)
        )
        object.__setattr__(
            self,
            "assumptions",
            tuple(dict.fromkeys(require_text(item, "assumption") for item in self.assumptions)),
        )


@dataclass(frozen=True, slots=True)
class PlanningObjective:
    id: str
    description: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "id", require_text(self.id, "objective id"))
        object.__setattr__(
            self, "description", require_text(self.description, "objective description")
        )


@dataclass(frozen=True, slots=True)
class PlanningRequest:
    execution_id: str
    objective: PlanningObjective
    initial_world: object
    evidence: tuple[EvidenceReference, ...]
    allowed_descriptor_ids: frozenset[str]
    budget: PlannerBudget
    max_aggregate_risk: float = 1.0
    complexity: PlanningComplexity = PlanningComplexity.MODERATE
    candidate_actions: tuple[PlanningAction, ...] = ()
    requested_at: datetime | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "execution_id", require_text(self.execution_id, "execution_id"))
        object.__setattr__(self, "evidence", unique_preserving_order(self.evidence))
        object.__setattr__(
            self,
            "allowed_descriptor_ids",
            frozenset(
                require_text(item, "allowed descriptor id") for item in self.allowed_descriptor_ids
            ),
        )
        object.__setattr__(self, "candidate_actions", tuple(self.candidate_actions))
        if not 0.0 <= self.max_aggregate_risk <= 1.0:
            raise ValueError("max_aggregate_risk must be in [0,1]")
        if self.requested_at is not None:
            require_aware(self.requested_at, "requested_at")
        ids = [action.planning_action_id for action in self.candidate_actions]
        if len(ids) != len(set(ids)):
            raise ValueError("candidate action identifiers must be unique")
        if any(
            action.descriptor_id not in self.allowed_descriptor_ids
            for action in self.candidate_actions
        ):
            raise PermissionError(
                "candidate action is not present in the trusted allowed action set"
            )
        supplied_evidence = set(self.evidence)
        if any(
            not set(action.supporting_evidence).issubset(supplied_evidence)
            for action in self.candidate_actions
        ):
            raise PermissionError(
                "candidate action cites evidence outside the trusted planning request"
            )


@dataclass(frozen=True, slots=True)
class PlanningState:
    objective_id: str
    root_world_version: int
    world: object
    action_path: tuple[PlanningAction, ...] = ()
    evidence: tuple[EvidenceReference, ...] = ()

    def __post_init__(self) -> None:
        if self.root_world_version < 0:
            raise ValueError("root_world_version cannot be negative")
        if self.world.version != self.root_world_version + len(self.action_path):
            raise ValueError("world version must advance exactly once per action in the path")
        ids = [action.planning_action_id for action in self.action_path]
        if len(ids) != len(set(ids)):
            raise ValueError("an action identifier cannot occur twice in one plan path")
        object.__setattr__(self, "action_path", tuple(self.action_path))
        object.__setattr__(self, "evidence", unique_preserving_order(self.evidence))

    @property
    def depth(self) -> int:
        return len(self.action_path)

    def advance(self, next_world: object, action: PlanningAction) -> PlanningState:
        return PlanningState(
            self.objective_id,
            self.root_world_version,
            next_world,
            (*self.action_path, action),
            unique_preserving_order((*self.evidence, *action.supporting_evidence)),
        )


@dataclass(frozen=True, slots=True)
class PlanEvaluation:
    feasible: bool
    score: float
    expected_fulfillment_progress: float
    aggregate_risk: float
    approval_required: bool
    violations: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for name in ("score", "expected_fulfillment_progress", "aggregate_risk"):
            value = getattr(self, name)
            if not 0.0 <= value <= 1.0:
                raise ValueError(f"{name} must be in [0,1]")
        object.__setattr__(self, "violations", tuple(self.violations))
        if self.feasible and self.violations:
            raise ValueError("feasible evaluation cannot contain hard violations")
        if not self.feasible and (not self.violations or self.score != 0.0):
            raise ValueError("infeasible evaluation requires violations and a zero score")


@dataclass(frozen=True, slots=True)
class PlanCandidate:
    candidate_id: str
    objective_id: str
    actions: tuple[PlanningAction, ...]
    supporting_evidence: tuple[EvidenceReference, ...]
    assumptions: tuple[str, ...]
    concise_rationale: str
    evaluation: PlanEvaluation
    final_world: object
    root_world_version: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "candidate_id", require_text(self.candidate_id, "candidate_id"))
        object.__setattr__(self, "objective_id", require_text(self.objective_id, "objective_id"))
        object.__setattr__(
            self, "concise_rationale", require_text(self.concise_rationale, "concise_rationale")
        )
        if not self.actions:
            raise ValueError("plan candidate must contain at least one action")
        object.__setattr__(self, "actions", tuple(self.actions))
        object.__setattr__(
            self, "supporting_evidence", unique_preserving_order(self.supporting_evidence)
        )
        object.__setattr__(self, "assumptions", tuple(dict.fromkeys(self.assumptions)))
        if self.final_world.version != self.root_world_version + len(self.actions):
            raise ValueError("candidate final world version does not match its action count")


@dataclass(frozen=True, slots=True)
class PlanningStatistics:
    expansions: int = 0
    evaluations: int = 0
    model_calls: int = 0
    rollouts: int = 0
    pruned_branches: int = 0
    backtracks: int = 0
    elapsed_seconds: float = 0.0


@dataclass(frozen=True, slots=True)
class PlannerTraceNode:
    node_id: str
    parent_id: str | None
    action_id: str | None
    depth: int
    score: float
    visits: int
    disposition: str
    children: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PlanningResult:
    planner_id: PlannerId
    candidates: tuple[PlanCandidate, ...]
    termination_reason: PlannerTerminationReason
    statistics: PlanningStatistics
    selection_explanation: str
    trace: tuple[PlannerTraceNode, ...] = ()


class PlanningWorldModel(Protocol):
    def initial_state(self, request: PlanningRequest) -> PlanningState: ...
    def available_actions(
        self, request: PlanningRequest, state: PlanningState
    ) -> tuple[PlanningAction, ...]: ...
    def apply(
        self, request: PlanningRequest, state: PlanningState, action: PlanningAction
    ) -> PlanningState | None: ...
    def evaluate(self, request: PlanningRequest, state: PlanningState) -> PlanEvaluation: ...


class Planner(Protocol):
    @property
    def id(self) -> PlannerId: ...
    def plan(self, request: PlanningRequest) -> PlanningResult: ...
