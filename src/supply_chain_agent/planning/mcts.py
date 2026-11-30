"""Seeded, simulator-grounded MCTS-inspired search with bounded random rollouts."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from datetime import datetime, timezone, UTC
from time import perf_counter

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
class MctsParameters:
    exploration_coefficient: float = 1.41421356237
    rollout_depth: int = 4
    deterministic_seed: int = 73

    def __post_init__(self) -> None:
        if not math.isfinite(self.exploration_coefficient) or self.exploration_coefficient <= 0:
            raise ValueError("exploration_coefficient must be positive and finite")
        if self.rollout_depth < 1:
            raise ValueError("rollout_depth must be positive")


@dataclass(slots=True)
class _Node:
    node_id: str
    state: object
    parent: _Node | None = None
    incoming_action_id: str | None = None
    children: list[_Node] = field(default_factory=list)
    attempted_action_ids: set[str] = field(default_factory=set)
    visits: int = 0
    total_reward: float = 0.0

    @property
    def mean_reward(self) -> float:
        return self.total_reward / self.visits if self.visits else 0.0


class MctsSearchPlanner:
    id = PlannerId.RAP_INSPIRED_MCTS

    def __init__(
        self, world_model: PlanningWorldModel, parameters: MctsParameters | None = None
    ) -> None:
        self._world_model = world_model
        self._parameters = parameters if parameters is not None else MctsParameters()

    def plan(self, request: PlanningRequest) -> PlanningResult:
        started = perf_counter()
        randomizer = random.Random(self._parameters.deterministic_seed)
        root_state = self._world_model.initial_state(request)
        root = _Node("root", root_state)
        nodes = {"root": root}
        candidates = {}
        expansions = evaluations = rollouts = pruned = backtracks = 0
        reason = PlannerTerminationReason.SEARCH_BUDGET_EXHAUSTED

        root_actions = self._world_model.available_actions(request, root_state)
        if not root_actions:
            return PlanningResult(
                self.id,
                (),
                PlannerTerminationReason.NO_AVAILABLE_ACTIONS,
                PlanningStatistics(elapsed_seconds=perf_counter() - started),
                "No domain-grounded action is available; no rollout budget was spent.",
                (),
            )

        while rollouts < request.budget.max_rollouts:
            if (
                self._expired(request, started)
                or expansions >= request.budget.max_expansions
                or evaluations >= request.budget.max_evaluations
            ):
                reason = PlannerTerminationReason.SEARCH_BUDGET_EXHAUSTED
                break
            selected, selection_expansions, selection_pruned, budget_exhausted = (
                self._select_and_expand(
                    request,
                    root,
                    nodes,
                    randomizer,
                    request.budget.max_expansions - expansions,
                )
            )
            expansions += selection_expansions
            pruned += selection_pruned
            if selected is None:
                if budget_exhausted or expansions >= request.budget.max_expansions:
                    reason = PlannerTerminationReason.SEARCH_BUDGET_EXHAUSTED
                elif pruned:
                    reason = PlannerTerminationReason.NO_FEASIBLE_CANDIDATES
                else:
                    reason = PlannerTerminationReason.NO_AVAILABLE_ACTIONS
                break
            rollout_state = selected.state
            rollout_steps = 0
            while (
                rollout_steps < self._parameters.rollout_depth
                and rollout_state.depth < request.budget.max_depth
            ):
                available = self._world_model.available_actions(request, rollout_state)
                if not available:
                    break
                if expansions >= request.budget.max_expansions or self._expired(request, started):
                    break
                choices = sorted(available, key=lambda action: action.planning_action_id)
                action = randomizer.choice(choices)
                next_state = self._world_model.apply(request, rollout_state, action)
                expansions += 1
                if next_state is None:
                    pruned += 1
                    break
                rollout_state = next_state
                rollout_steps += 1
            if evaluations >= request.budget.max_evaluations:
                reason = PlannerTerminationReason.SEARCH_BUDGET_EXHAUSTED
                break
            evaluation = self._world_model.evaluate(request, rollout_state)
            evaluations += 1
            rollouts += 1
            reward = evaluation.score if evaluation.feasible and rollout_state.action_path else 0.0
            if evaluation.feasible and rollout_state.action_path:
                candidate = build_candidate(
                    request,
                    rollout_state,
                    (
                        "Seeded MCTS-inspired rollout evaluated against deterministic simulator "
                        "transitions."
                    ),
                    self._world_model,
                    evaluation,
                )
                if candidate is not None:
                    candidates[candidate.candidate_id] = candidate
            else:
                pruned += 1
            self._backpropagate(selected, reward)
            if self._expired(request, started):
                reason = PlannerTerminationReason.SEARCH_BUDGET_EXHAUSTED
                break
        else:
            reason = PlannerTerminationReason.COMPLETED

        if not candidates and reason == PlannerTerminationReason.COMPLETED:
            reason = PlannerTerminationReason.NO_FEASIBLE_CANDIDATES
        ordered = tuple(
            sorted(
                candidates.values(), key=lambda item: (-item.evaluation.score, item.candidate_id)
            )[: request.budget.max_candidates]
        )
        trace = tuple(
            PlannerTraceNode(
                node.node_id,
                node.parent.node_id if node.parent else None,
                node.incoming_action_id,
                node.state.depth,
                node.mean_reward,
                node.visits,
                "EXPANDED" if node.children else "OPEN",
                tuple(child.node_id for child in node.children),
            )
            for node in sorted(
                nodes.values(), key=lambda current: (current.state.depth, current.node_id)
            )
        )
        stats = PlanningStatistics(
            expansions, evaluations, 0, rollouts, pruned, backtracks, perf_counter() - started
        )
        return PlanningResult(
            self.id,
            ordered,
            reason,
            stats,
            (
                "RAP-inspired, domain-grounded MCTS adaptation (not a faithful RAP reproduction): "
                "seeded action expansion, UCT selection, bounded rollouts and reward "
                "backpropagation. The simulator determines modeled world transitions."
            ),
            trace,
        )

    def _select_and_expand(
        self,
        request,
        root,
        nodes,
        randomizer,
        expansion_budget: int,
    ) -> tuple[_Node | None, int, int, bool]:
        """Select one node and account for every attempted state expansion.

        Returns (selected node, expansion attempts, rejected transitions, budget exhausted).
        Invalid simulator transitions consume the same expansion budget as valid ones;
        otherwise an arbitrarily large invalid action set could bypass the planner limit.
        """
        current = root
        expansions = pruned = 0
        while True:
            if current.state.depth >= request.budget.max_depth:
                return current, expansions, pruned, False
            available = self._world_model.available_actions(request, current.state)
            untried = [
                action
                for action in available
                if action.planning_action_id not in current.attempted_action_ids
            ]
            if untried:
                if expansions >= expansion_budget:
                    return None, expansions, pruned, True
                action = randomizer.choice(
                    sorted(untried, key=lambda item: item.planning_action_id)
                )
                current.attempted_action_ids.add(action.planning_action_id)
                expansions += 1
                next_state = self._world_model.apply(request, current.state, action)
                if next_state is None:
                    pruned += 1
                    continue
                node_id = "/".join(item.planning_action_id for item in next_state.action_path)
                child = nodes.get(node_id)
                if child is None:
                    child = _Node(node_id, next_state, current, action.planning_action_id)
                    nodes[node_id] = child
                    current.children.append(child)
                return child, expansions, pruned, False
            if not current.children:
                return (current if current.state.action_path else None), expansions, pruned, False
            current = max(
                current.children,
                key=lambda child: (
                    float("inf")
                    if child.visits == 0
                    else child.mean_reward
                    + self._parameters.exploration_coefficient
                    * math.sqrt(math.log(max(1, current.visits)) / child.visits),
                    child.node_id,
                ),
            )

    @staticmethod
    def _backpropagate(node: _Node, reward: float) -> None:
        current: _Node | None = node
        while current is not None:
            current.visits += 1
            current.total_reward += reward
            current = current.parent

    @staticmethod
    def _expired(request: PlanningRequest, started: float) -> bool:
        return (
            perf_counter() - started >= request.budget.max_runtime.total_seconds()
            or datetime.now(UTC) >= request.budget.deadline
        )
