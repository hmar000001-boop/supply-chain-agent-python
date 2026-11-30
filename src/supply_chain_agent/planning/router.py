"""Complexity-aware planner routing; routing is not itself a planning algorithm."""

from __future__ import annotations

from .contracts import (
    Planner,
    PlannerId,
    PlanningComplexity,
    PlanningRequest,
    PlanningResult,
)


class PlannerRouter:
    def __init__(self, sequential: Planner, tot: Planner, mcts: Planner) -> None:
        planners = {planner.id: planner for planner in (sequential, tot, mcts)}
        if len(planners) != 3:
            raise ValueError("planner router requires exactly one instance of each strategy")
        self._planners = planners

    def select(self, request: PlanningRequest) -> PlannerId:
        if request.complexity == PlanningComplexity.LOW:
            return PlannerId.COT_SEQUENTIAL
        if request.complexity == PlanningComplexity.HIGH and request.budget.max_rollouts > 0:
            return PlannerId.RAP_INSPIRED_MCTS
        return PlannerId.TOT_BOUNDED_SEARCH

    def plan(self, request: PlanningRequest) -> PlanningResult:
        selected = self.select(request)
        result = self._planners[selected].plan(request)
        explanations = {
            PlannerId.COT_SEQUENTIAL: (
                "Low branching/low complexity selected the sequential "
                "baseline."
            ),
            PlannerId.TOT_BOUNDED_SEARCH: (
                "Moderate branching selected bounded ToT-inspired "
                "search."
            ),
            PlannerId.RAP_INSPIRED_MCTS: (
                "Higher complexity with rollout budget selected "
                "RAP-inspired MCTS."
            ),
        }
        return PlanningResult(
            result.planner_id,
            result.candidates,
            result.termination_reason,
            result.statistics,
            explanations[selected] + " " + result.selection_explanation,
            result.trace,
        )
