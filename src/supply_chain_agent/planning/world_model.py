"""Deterministic simulator-backed planning world model and candidate replay validator."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Callable

from ..domain.common import DomainViolation
from ..domain.world import SupplyChainSnapshot
from ..simulator.engine import SupplyChainSimulator
from .contracts import (
    PlanCandidate,
    PlanEvaluation,
    PlanningAction,
    PlanningRequest,
    PlanningState,
)


class SimulatorPlanningWorldModel:
    def __init__(
        self,
        simulator: SupplyChainSimulator | None = None,
        goal_scorer: Callable[[PlanningRequest, PlanningState], float] | None = None,
    ) -> None:
        self._simulator = simulator or SupplyChainSimulator()
        self._goal_scorer = goal_scorer or self._default_goal_scorer

    def initial_state(self, request: PlanningRequest) -> PlanningState:
        if not isinstance(request.initial_world, SupplyChainSnapshot):
            raise TypeError("planning request initial_world must be a SupplyChainSnapshot")
        return PlanningState(
            request.objective.id,
            request.initial_world.version,
            request.initial_world,
            (),
            request.evidence,
        )

    def available_actions(
        self, request: PlanningRequest, state: PlanningState
    ) -> tuple[PlanningAction, ...]:
        used = {action.planning_action_id for action in state.action_path}
        return tuple(
            action
            for action in request.candidate_actions
            if action.planning_action_id not in used
            and action.descriptor_id in request.allowed_descriptor_ids
            and set(action.supporting_evidence).issubset(set(request.evidence))
        )

    def apply(
        self, request: PlanningRequest, state: PlanningState, action: PlanningAction
    ) -> PlanningState | None:
        allowed = self.available_actions(request, state)
        if action not in allowed:
            return None
        try:
            result = self._simulator.simulate(state.world, action.command)
        except (DomainViolation, ValueError, KeyError):
            return None
        return state.advance(result.snapshot, action)

    def evaluate(self, request: PlanningRequest, state: PlanningState) -> PlanEvaluation:
        violations: list[str] = []
        try:
            replayed = request.initial_world
            for action in state.action_path:
                if action.descriptor_id not in request.allowed_descriptor_ids:
                    violations.append(
                        f"action {action.planning_action_id} is outside the trusted action set"
                    )
                    break
                if not set(action.supporting_evidence).issubset(set(request.evidence)):
                    violations.append(
                        f"action {action.planning_action_id} cites untrusted evidence"
                    )
                    break
                replayed = self._simulator.simulate(replayed, action.command).snapshot
            if not violations and replayed != state.world:
                violations.append("candidate state does not match deterministic simulator replay")
        except (DomainViolation, ValueError, KeyError) as exc:
            violations.append(f"deterministic simulator replay failed: {type(exc).__name__}: {exc}")

        aggregate_risk = 1.0
        if state.action_path:
            survival = 1.0
            for action in state.action_path:
                survival *= 1.0 - action.risk_estimate
            aggregate_risk = 1.0 - survival
        if aggregate_risk > request.max_aggregate_risk:
            violations.append("candidate exceeds the hard aggregate-risk threshold")

        if violations:
            return PlanEvaluation(
                False,
                0.0,
                0.0,
                aggregate_risk,
                any(action.requires_approval for action in state.action_path),
                tuple(violations),
            )
        estimated_progress = 1.0
        if state.action_path:
            remaining = 1.0
            for action in state.action_path:
                remaining *= 1.0 - action.estimated_utility
            estimated_progress = 1.0 - remaining
        score = self._goal_scorer(request, state)
        if not 0.0 <= score <= 1.0:
            raise ValueError("goal scorer must return a value in [0,1]")
        return PlanEvaluation(
            feasible=bool(state.action_path),
            score=score if state.action_path else 0.0,
            expected_fulfillment_progress=estimated_progress,
            aggregate_risk=aggregate_risk,
            approval_required=any(action.requires_approval for action in state.action_path),
            violations=() if state.action_path else ("empty plan is not a candidate",),
        )

    @staticmethod
    def _default_goal_scorer(request: PlanningRequest, state: PlanningState) -> float:
        """A proposal score based on task-scale action estimates, not measured outcomes."""
        if not state.action_path:
            return 0.0
        progress = 1.0
        for action in state.action_path:
            progress *= 1.0 - action.estimated_utility
        aggregate_risk = 1.0 - math.prod(1.0 - action.risk_estimate for action in state.action_path)
        return max(0.0, min(1.0, (1.0 - progress) * (1.0 - aggregate_risk)))


def candidate_identifier(request: PlanningRequest, state: PlanningState) -> str:
    action_ids = [action.planning_action_id for action in state.action_path]
    payload = json.dumps(
        {
            "execution": request.execution_id,
            "objective": request.objective.id,
            "root_version": state.root_world_version,
            "actions": action_ids,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:20]


def build_candidate(
    request: PlanningRequest,
    state: PlanningState,
    rationale: str,
    model: SimulatorPlanningWorldModel,
    evaluation: PlanEvaluation | None = None,
) -> PlanCandidate | None:
    # Callers pass the evaluation already charged to their planner budget. This avoids
    # hidden, uncounted evaluations while constructing a candidate record.
    evaluation = evaluation or model.evaluate(request, state)
    if not evaluation.feasible:
        return None
    assumptions = tuple(
        dict.fromkeys(item for action in state.action_path for item in action.assumptions)
    )
    return PlanCandidate(
        candidate_identifier(request, state),
        request.objective.id,
        state.action_path,
        state.evidence,
        assumptions,
        rationale,
        evaluation,
        state.world,
        state.root_world_version,
    )
