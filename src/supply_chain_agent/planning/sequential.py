"""Single-path, CoT-style sequential planning with strict action/evidence validation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone, UTC
from time import perf_counter
from typing import Protocol

from ..memory.common import EvidenceReference
from .contracts import (
    PlannerId,
    PlannerTerminationReason,
    PlannerTraceNode,
    PlanningRequest,
    PlanningResult,
    PlanningStatistics,
    PlanningWorldModel,
)
from .world_model import build_candidate


@dataclass(frozen=True, slots=True)
class SequentialDecision:
    action_id: str | None
    cited_evidence: tuple[EvidenceReference, ...] = ()
    explanation: str = ""


class SequentialDecisionProvider(Protocol):
    @property
    def model_backed(self) -> bool: ...
    def decide(self, request: PlanningRequest, state, available_actions) -> SequentialDecision: ...


class ScriptedSequentialDecisionProvider:
    """Deterministic test/demo provider; it does not call a model."""

    model_backed = False

    def __init__(self, decisions: tuple[SequentialDecision, ...]) -> None:
        self._decisions = iter(decisions)

    def decide(self, request, state, available_actions) -> SequentialDecision:
        try:
            return next(self._decisions)
        except StopIteration:
            return SequentialDecision(None, (), "scripted provider has no further step")


class SequentialReasoningPlanner:
    id = PlannerId.COT_SEQUENTIAL

    def __init__(
        self, world_model: PlanningWorldModel, provider: SequentialDecisionProvider
    ) -> None:
        self._world_model = world_model
        self._provider = provider

    def plan(self, request: PlanningRequest) -> PlanningResult:
        started = perf_counter()
        state = self._world_model.initial_state(request)
        expansions = evaluations = model_calls = pruned = 0
        trace = []
        reason = PlannerTerminationReason.COMPLETED
        explanation = "One linear action sequence; no branching or search-tree expansion."
        last_evaluation = None
        while state.depth < request.budget.max_depth:
            if self._expired(request, started):
                reason = PlannerTerminationReason.SEARCH_BUDGET_EXHAUSTED
                break
            available = self._world_model.available_actions(request, state)
            if not available:
                reason = PlannerTerminationReason.NO_AVAILABLE_ACTIONS
                break
            if self._provider.model_backed and model_calls >= request.budget.max_model_calls:
                reason = PlannerTerminationReason.SEARCH_BUDGET_EXHAUSTED
                break
            if self._provider.model_backed:
                model_calls += 1
            decision = self._provider.decide(request, state, available)
            if not isinstance(decision, SequentialDecision):
                reason = PlannerTerminationReason.INVALID_PROPOSAL
                explanation = "Decision provider returned an invalid proposal type."
                break
            if not set(decision.cited_evidence).issubset(set(request.evidence)):
                reason = PlannerTerminationReason.INVALID_PROPOSAL
                explanation = (
                    "Decision provider cited evidence outside the trusted planning request."
                )
                break
            if decision.action_id is None:
                reason = PlannerTerminationReason.STOPPED_BY_STRATEGY
                explanation = (
                    decision.explanation or "Strategy explicitly stopped; no action was invented."
                )
                break
            chosen = next(
                (action for action in available if action.planning_action_id == decision.action_id),
                None,
            )
            if chosen is None:
                reason = PlannerTerminationReason.INVALID_PROPOSAL
                explanation = (
                    f"Proposed action is not in the current trusted action set: "
                    f"{decision.action_id}"
                )
                break
            if (
                expansions >= request.budget.max_expansions
                or evaluations >= request.budget.max_evaluations
            ):
                reason = PlannerTerminationReason.SEARCH_BUDGET_EXHAUSTED
                break
            next_state = self._world_model.apply(request, state, chosen)
            expansions += 1
            if next_state is None:
                pruned += 1
                reason = PlannerTerminationReason.INVALID_PROPOSAL
                explanation = f"Simulator rejected proposed action: {chosen.planning_action_id}"
                break
            evaluation = self._world_model.evaluate(request, next_state)
            evaluations += 1
            if not evaluation.feasible:
                pruned += 1
                reason = PlannerTerminationReason.NO_FEASIBLE_CANDIDATES
                explanation = "The proposed sequence violates a hard planning constraint."
                state = next_state
                last_evaluation = evaluation
                break
            state = next_state
            last_evaluation = evaluation
            trace.append((state.depth, chosen.planning_action_id))
        else:
            reason = PlannerTerminationReason.MAX_DEPTH_REACHED

        candidate = None
        if state.action_path and reason != PlannerTerminationReason.INVALID_PROPOSAL:
            candidate = build_candidate(
                request,
                state,
                "CoT-style sequential proposal evaluated by deterministic simulator replay.",
                self._world_model,
                last_evaluation,
            )
        candidates = (candidate,) if candidate is not None else ()
        if (
            candidate is None
            and state.action_path
            and reason
            in (
                PlannerTerminationReason.COMPLETED,
                PlannerTerminationReason.MAX_DEPTH_REACHED,
                PlannerTerminationReason.STOPPED_BY_STRATEGY,
            )
        ):
            reason = PlannerTerminationReason.NO_FEASIBLE_CANDIDATES
        stats = PlanningStatistics(
            expansions,
            evaluations,
            model_calls,
            0,
            pruned,
            0,
            perf_counter() - started,
        )
        trace_nodes = tuple(
            PlannerTraceNode(
                f"depth-{depth}",
                None if depth == 1 else f"depth-{depth - 1}",
                action_id,
                depth,
                0.0,
                0,
                "LINEAR_STEP",
            )
            for depth, action_id in trace
        )
        return PlanningResult(self.id, candidates, reason, stats, explanation, trace_nodes)

    @staticmethod
    def _expired(request: PlanningRequest, started: float) -> bool:
        return (
            perf_counter() - started >= request.budget.max_runtime.total_seconds()
            or datetime.now(UTC) >= request.budget.deadline
        )
