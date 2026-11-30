"""ToT-inspired bounded breadth/beam search over structured simulator actions."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone, UTC
from time import perf_counter
from typing import Protocol

from .contracts import (
    PlannerId,
    PlannerTerminationReason,
    PlannerTraceNode,
    PlanningAction,
    PlanningRequest,
    PlanningResult,
    PlanningStatistics,
    PlanningWorldModel,
)
from .world_model import build_candidate


class ThoughtActionRanker(Protocol):
    def rank(
        self, request: PlanningRequest, state, actions: tuple[PlanningAction, ...]
    ) -> tuple[PlanningAction, ...]: ...


class DeterministicThoughtActionRanker:
    def rank(self, request, state, actions):
        return tuple(
            sorted(
                actions,
                key=lambda action: (
                    -action.estimated_utility,
                    action.risk_estimate,
                    action.planning_action_id,
                ),
            )
        )


@dataclass(frozen=True, slots=True)
class ToTParameters:
    branching_factor: int = 2
    beam_width: int = 4

    def __post_init__(self) -> None:
        if self.branching_factor < 1 or self.beam_width < 1:
            raise ValueError("ToT branching_factor and beam_width must be positive")


class ThoughtSearchPlanner:
    id = PlannerId.TOT_BOUNDED_SEARCH

    def __init__(
        self,
        world_model: PlanningWorldModel,
        ranker: ThoughtActionRanker | None = None,
        parameters: ToTParameters | None = None,
    ) -> None:
        self._world_model = world_model
        self._ranker = ranker or DeterministicThoughtActionRanker()
        self._parameters = parameters if parameters is not None else ToTParameters()

    def plan(self, request: PlanningRequest) -> PlanningResult:
        started = perf_counter()
        root = self._world_model.initial_state(request)
        frontier = [root]
        candidates = {}
        trace: list[PlannerTraceNode] = []
        expansions = evaluations = pruned = backtracks = 0
        reason = PlannerTerminationReason.COMPLETED
        reached_depth = False
        stop = False

        while frontier and not stop:
            next_frontier = []
            frontier.sort(
                key=lambda state: (
                    -self._path_score(state.action_path),
                    self._path_id(state.action_path),
                )
            )
            for state in frontier:
                if self._expired(request, started):
                    stop = True
                    reason = PlannerTerminationReason.SEARCH_BUDGET_EXHAUSTED
                    break
                if state.depth >= request.budget.max_depth:
                    reached_depth = True
                    backtracks += 1
                    continue
                available = self._world_model.available_actions(request, state)
                if not available:
                    backtracks += 1
                    continue
                ranked = self._ranker.rank(request, state, available)
                if len(ranked) != len(available) or {
                    item.planning_action_id for item in ranked
                } != {item.planning_action_id for item in available}:
                    reason = PlannerTerminationReason.INVALID_PROPOSAL
                    stop = True
                    break
                branch = ranked[: self._parameters.branching_factor]
                pruned += len(ranked) - len(branch)
                for action in branch:
                    if (
                        expansions >= request.budget.max_expansions
                        or evaluations >= request.budget.max_evaluations
                    ):
                        stop = True
                        reason = PlannerTerminationReason.SEARCH_BUDGET_EXHAUSTED
                        break
                    child = self._world_model.apply(request, state, action)
                    expansions += 1
                    if child is None:
                        pruned += 1
                        continue
                    evaluation = self._world_model.evaluate(request, child)
                    evaluations += 1
                    child_id = self._path_id(child.action_path)
                    trace.append(
                        PlannerTraceNode(
                            child_id,
                            self._path_id(state.action_path) if state.depth else "root",
                            action.planning_action_id,
                            child.depth,
                            evaluation.score,
                            0,
                            "RETAINED" if evaluation.feasible else "INFEASIBLE",
                        )
                    )
                    if evaluation.feasible:
                        candidate = build_candidate(
                            request,
                            child,
                            f"ToT-inspired structured successor evaluated at depth {child.depth}.",
                            self._world_model,
                            evaluation,
                        )
                        if candidate is not None:
                            candidates[candidate.candidate_id] = candidate
                        if child.depth < request.budget.max_depth:
                            next_frontier.append(child)
                    else:
                        pruned += 1
                if stop:
                    break
            next_frontier.sort(
                key=lambda state: (
                    -self._path_score(state.action_path),
                    self._path_id(state.action_path),
                )
            )
            if len(next_frontier) > self._parameters.beam_width:
                pruned += len(next_frontier) - self._parameters.beam_width
                next_frontier = next_frontier[: self._parameters.beam_width]
            frontier = next_frontier

        if not stop:
            if not candidates:
                reason = (
                    PlannerTerminationReason.NO_FEASIBLE_CANDIDATES
                    if expansions
                    else PlannerTerminationReason.NO_AVAILABLE_ACTIONS
                )
            elif reached_depth:
                reason = PlannerTerminationReason.MAX_DEPTH_REACHED
            else:
                reason = PlannerTerminationReason.COMPLETED
        ordered = tuple(
            sorted(
                candidates.values(), key=lambda item: (-item.evaluation.score, item.candidate_id)
            )[: request.budget.max_candidates]
        )
        stats = PlanningStatistics(
            expansions, evaluations, 0, 0, pruned, backtracks, perf_counter() - started
        )
        return PlanningResult(
            self.id,
            ordered,
            reason,
            stats,
            (
                "ToT-inspired bounded search: ranked successors, deterministic simulation, "
                "branching limits and beam pruning. It is not a claim of a complete "
                "Tree-of-Thought reproduction."
            ),
            tuple(trace),
        )

    @staticmethod
    def _path_score(actions: Sequence[PlanningAction]) -> float:
        remaining = 1.0
        for action in actions:
            remaining *= 1.0 - action.estimated_utility
        return 1.0 - remaining

    @staticmethod
    def _path_id(actions: Sequence[PlanningAction]) -> str:
        return "/".join(action.planning_action_id for action in actions) or "root"

    @staticmethod
    def _expired(request: PlanningRequest, started: float) -> bool:
        return (
            perf_counter() - started >= request.budget.max_runtime.total_seconds()
            or datetime.now(UTC) >= request.budget.deadline
        )
