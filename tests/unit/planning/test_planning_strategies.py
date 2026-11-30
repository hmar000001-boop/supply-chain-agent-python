from __future__ import annotations

import unittest
from datetime import UTC, datetime, timedelta

from supply_chain_agent.domain.identifiers import ReservationId
from supply_chain_agent.memory.common import EvidenceReference
from supply_chain_agent.planning.contracts import (
    PlannerBudget,
    PlannerId,
    PlannerTerminationReason,
    PlanningAction,
    PlanningComplexity,
    PlanningObjective,
    PlanningRequest,
)
from supply_chain_agent.planning.mcts import MctsParameters, MctsSearchPlanner
from supply_chain_agent.planning.router import PlannerRouter
from supply_chain_agent.planning.sequential import (
    ScriptedSequentialDecisionProvider,
    SequentialDecision,
    SequentialReasoningPlanner,
)
from supply_chain_agent.planning.tot import ThoughtSearchPlanner, ToTParameters
from supply_chain_agent.planning.world_model import SimulatorPlanningWorldModel
from supply_chain_agent.simulator.commands import ReserveInventory
from tests.support.scenarios import LINE, LOT, NOW, ORDER, q, world

EVIDENCE = EvidenceReference("simulator-snapshot", "snapshot-v0")


def planning_actions() -> tuple[PlanningAction, ...]:
    first = ReserveInventory(
        "plan-reserve-1",
        ReservationId("PLAN-RES-1"),
        ORDER,
        LINE,
        LOT,
        q("10"),
        NOW + timedelta(minutes=1),
    )
    second = ReserveInventory(
        "plan-reserve-2",
        ReservationId("PLAN-RES-2"),
        ORDER,
        LINE,
        LOT,
        q("5"),
        NOW + timedelta(minutes=2),
    )
    return (
        PlanningAction(
            first.command_id,
            "supply-chain.simulate.command",
            "Reserve ten units",
            first,
            0.55,
            0.08,
            (EVIDENCE,),
            ("Lot remains available.",),
            True,
        ),
        PlanningAction(
            second.command_id,
            "supply-chain.simulate.command",
            "Reserve five units",
            second,
            0.35,
            0.06,
            (EVIDENCE,),
            (),
            False,
        ),
    )


def request(
    actions: tuple[PlanningAction, ...] | None = None,
    complexity: PlanningComplexity = PlanningComplexity.MODERATE,
    max_risk: float = 1.0,
    budget: PlannerBudget | None = None,
) -> PlanningRequest:
    return PlanningRequest(
        "planning-exec-1",
        PlanningObjective("restore-order", "Restore customer order fulfillment"),
        world(),
        (EVIDENCE,),
        frozenset({"supply-chain.simulate.command"}),
        budget
        or PlannerBudget(
            max_depth=3,
            max_expansions=20,
            max_evaluations=30,
            max_model_calls=5,
            max_rollouts=12,
            max_candidates=8,
            max_runtime=timedelta(seconds=5),
            deadline=datetime.now(UTC) + timedelta(hours=1),
        ),
        max_risk,
        complexity,
        actions if actions is not None else planning_actions(),
        NOW,
    )


class SequentialPlanningTests(unittest.TestCase):
    def setUp(self) -> None:
        self.model = SimulatorPlanningWorldModel()
        self.actions = planning_actions()

    def test_sequential_strategy_builds_one_linear_proposal_with_replayable_world(self) -> None:
        provider = ScriptedSequentialDecisionProvider(
            (
                SequentialDecision(self.actions[0].planning_action_id, (EVIDENCE,), "First action"),
                SequentialDecision(
                    self.actions[1].planning_action_id, (EVIDENCE,), "Second action"
                ),
                SequentialDecision(None, (), "Stop after two steps"),
            )
        )
        result = SequentialReasoningPlanner(self.model, provider).plan(request(self.actions))
        self.assertEqual(PlannerId.COT_SEQUENTIAL, result.planner_id)
        self.assertEqual(1, len(result.candidates))
        candidate = result.candidates[0]
        self.assertEqual((self.actions[0], self.actions[1]), candidate.actions)
        self.assertEqual(2, candidate.final_world.version)
        self.assertTrue(candidate.evaluation.approval_required)
        self.assertEqual(2, result.statistics.expansions)
        self.assertEqual(2, result.statistics.evaluations)
        self.assertEqual(PlannerTerminationReason.NO_AVAILABLE_ACTIONS, result.termination_reason)
        # Planning is a proposal only; it did not mutate the caller's immutable initial snapshot.
        self.assertEqual(0, request(self.actions).initial_world.version)

    def test_sequential_strategy_rejects_action_outside_current_trusted_set(self) -> None:
        provider = ScriptedSequentialDecisionProvider(
            (SequentialDecision("not-an-allowed-action", (), "Fabricated action"),)
        )
        result = SequentialReasoningPlanner(self.model, provider).plan(request(self.actions))
        self.assertEqual(PlannerTerminationReason.INVALID_PROPOSAL, result.termination_reason)
        self.assertEqual((), result.candidates)

    def test_sequential_strategy_rejects_evidence_not_supplied_by_request(self) -> None:
        fabricated = EvidenceReference("document", "not-provided")
        provider = ScriptedSequentialDecisionProvider(
            (
                SequentialDecision(
                    self.actions[0].planning_action_id, (fabricated,), "Unsupported citation"
                ),
            )
        )
        result = SequentialReasoningPlanner(self.model, provider).plan(request(self.actions))
        self.assertEqual(PlannerTerminationReason.INVALID_PROPOSAL, result.termination_reason)


class ThoughtSearchTests(unittest.TestCase):
    def test_tot_search_is_bounded_and_returns_only_simulator_replayable_candidates(self) -> None:
        selected = request(
            budget=PlannerBudget(
                3,
                8,
                12,
                0,
                0,
                5,
                timedelta(seconds=5),
                datetime.now(UTC) + timedelta(hours=1),
            )
        )
        planner = ThoughtSearchPlanner(
            SimulatorPlanningWorldModel(),
            parameters=ToTParameters(branching_factor=2, beam_width=3),
        )
        result = planner.plan(selected)
        self.assertEqual(PlannerId.TOT_BOUNDED_SEARCH, result.planner_id)
        self.assertTrue(result.candidates)
        self.assertLessEqual(result.statistics.expansions, selected.budget.max_expansions)
        self.assertLessEqual(result.statistics.evaluations, selected.budget.max_evaluations)
        self.assertLessEqual(len(result.candidates), selected.budget.max_candidates)
        simulator = SimulatorPlanningWorldModel()
        for candidate in result.candidates:
            self.assertTrue(
                simulator.evaluate(
                    selected,
                    simulator_state_for(candidate, selected, simulator),
                ).feasible
            )
            self.assertEqual(
                candidate.root_world_version + len(candidate.actions), candidate.final_world.version
            )

    def test_request_rejects_candidate_action_outside_allowlist_or_evidence_scope(self) -> None:
        action = planning_actions()[0]
        with self.assertRaises(PermissionError):
            PlanningRequest(
                "bad-allowlist",
                PlanningObjective("o", "objective"),
                world(),
                (EVIDENCE,),
                frozenset(),
                request().budget,
                candidate_actions=(action,),
            )
        fabricated = PlanningAction(
            action.planning_action_id,
            action.descriptor_id,
            action.description,
            action.command,
            action.estimated_utility,
            action.risk_estimate,
            (EvidenceReference("untrusted", "e-99"),),
            action.assumptions,
        )
        with self.assertRaises(PermissionError):
            request((fabricated,))


def simulator_state_for(candidate, selected, simulator):
    state = simulator.initial_state(selected)
    for action in candidate.actions:
        state = simulator.apply(selected, state, action)
        if state is None:
            raise AssertionError("candidate contains an action that deterministic replay rejects")
    return state


class MctsTests(unittest.TestCase):
    def test_seeded_mcts_is_reproducible_and_respects_expansion_and_rollout_budgets(self) -> None:
        selected = request(
            complexity=PlanningComplexity.HIGH,
            budget=PlannerBudget(
                3, 30, 20, 0, 8, 6, timedelta(seconds=5), datetime.now(UTC) + timedelta(hours=1)
            ),
        )
        first = MctsSearchPlanner(SimulatorPlanningWorldModel(), MctsParameters(1.2, 2, 19)).plan(
            selected
        )
        second = MctsSearchPlanner(SimulatorPlanningWorldModel(), MctsParameters(1.2, 2, 19)).plan(
            selected
        )
        self.assertEqual(PlannerId.RAP_INSPIRED_MCTS, first.planner_id)
        self.assertLessEqual(first.statistics.expansions, selected.budget.max_expansions)
        self.assertLessEqual(first.statistics.evaluations, selected.budget.max_evaluations)
        self.assertLessEqual(first.statistics.rollouts, selected.budget.max_rollouts)
        self.assertEqual(
            tuple(candidate.candidate_id for candidate in first.candidates),
            tuple(candidate.candidate_id for candidate in second.candidates),
        )
        self.assertEqual(first.statistics.rollouts, second.statistics.rollouts)

    def test_mcts_counts_rejected_simulator_expansions_against_the_hard_budget(self) -> None:
        class RejectingWorldModel(SimulatorPlanningWorldModel):
            def __init__(self) -> None:
                super().__init__()
                self.apply_calls = 0

            def apply(self, selected_request, state, action):
                self.apply_calls += 1
                return None

        selected = request(
            complexity=PlanningComplexity.HIGH,
            budget=PlannerBudget(
                3, 1, 10, 0, 5, 5, timedelta(seconds=5), datetime.now(UTC) + timedelta(hours=1)
            ),
        )
        model = RejectingWorldModel()
        result = MctsSearchPlanner(model).plan(selected)
        self.assertEqual(1, model.apply_calls)
        self.assertEqual(1, result.statistics.expansions)
        self.assertEqual(
            PlannerTerminationReason.SEARCH_BUDGET_EXHAUSTED, result.termination_reason
        )

    def test_mcts_spends_no_rollouts_when_no_domain_action_is_available(self) -> None:
        selected = request(actions=(), complexity=PlanningComplexity.HIGH)
        result = MctsSearchPlanner(SimulatorPlanningWorldModel()).plan(selected)
        self.assertEqual(PlannerTerminationReason.NO_AVAILABLE_ACTIONS, result.termination_reason)
        self.assertEqual(0, result.statistics.rollouts)
        self.assertEqual(0, result.statistics.expansions)


class PlannerGovernanceTests(unittest.TestCase):
    def test_hard_aggregate_risk_threshold_makes_candidate_infeasible(self) -> None:
        selected = request(max_risk=0.05)
        model = SimulatorPlanningWorldModel()
        state = model.initial_state(selected)
        next_state = model.apply(selected, state, selected.candidate_actions[0])
        self.assertIsNotNone(next_state)
        evaluation = model.evaluate(selected, next_state)
        self.assertFalse(evaluation.feasible)
        self.assertIn("candidate exceeds the hard aggregate-risk threshold", evaluation.violations)

    def test_compute_downshift_never_increases_structural_authority(self) -> None:
        budget = request().budget
        downshifted = budget.scale_compute_resources(25)
        self.assertEqual(budget.max_depth, downshifted.max_depth)
        self.assertEqual(budget.max_candidates, downshifted.max_candidates)
        self.assertLessEqual(downshifted.max_expansions, budget.max_expansions)
        self.assertLessEqual(downshifted.max_evaluations, budget.max_evaluations)
        self.assertLessEqual(downshifted.max_rollouts, budget.max_rollouts)
        self.assertEqual(budget.deadline, downshifted.deadline)

    def test_complexity_router_selects_three_independent_strategies(self) -> None:
        actions = planning_actions()
        model = SimulatorPlanningWorldModel()
        sequential = SequentialReasoningPlanner(
            model,
            ScriptedSequentialDecisionProvider((SequentialDecision(None),)),
        )
        tot = ThoughtSearchPlanner(model)
        mcts = MctsSearchPlanner(model)
        router = PlannerRouter(sequential, tot, mcts)
        self.assertEqual(
            PlannerId.COT_SEQUENTIAL, router.select(request(actions, PlanningComplexity.LOW))
        )
        self.assertEqual(
            PlannerId.TOT_BOUNDED_SEARCH,
            router.select(request(actions, PlanningComplexity.MODERATE)),
        )
        self.assertEqual(
            PlannerId.RAP_INSPIRED_MCTS, router.select(request(actions, PlanningComplexity.HIGH))
        )


if __name__ == "__main__":
    unittest.main()
