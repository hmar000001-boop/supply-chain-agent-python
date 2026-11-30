"""Deterministic, proposal-only comparison of the M8 planner strategies.

No comparator dispatches a supply-chain action. The only world transitions occur in
an isolated simulator copy owned by the planning world model. Runtime nanoseconds are
recorded as observations and are intentionally excluded from reproducibility claims.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import asdict, dataclass
from math import sqrt
from statistics import stdev
from time import perf_counter_ns

from ..planning.contracts import (
    PlanCandidate,
    PlanningRequest,
    PlanningResult,
    PlanningStatistics,
)
from ..planning.mcts import MctsParameters, MctsSearchPlanner
from ..planning.router import PlannerRouter
from ..planning.sequential import SequentialDecision, SequentialReasoningPlanner
from ..planning.tot import DeterministicThoughtActionRanker, ThoughtSearchPlanner
from ..planning.world_model import SimulatorPlanningWorldModel, build_candidate
from ..simulator.engine import SupplyChainSimulator
from .catalog import ScenarioCatalog
from .scenario_factory import (
    EVALUATOR_FINGERPRINT,
    WORLD_MODEL_FINGERPRINT,
    ScenarioFixture,
    _fingerprint,
    create_scenario_fixture,
)

COMPARATORS = (
    "COT_SEQUENTIAL",
    "TOT_BOUNDED_SEARCH",
    "RAP_INSPIRED_MCTS",
    "GREEDY_BASELINE",
    "HYBRID_ROUTER",
)
COMPARATOR_PROTOCOL = "m8-b1-planner-comparison-v1"


@dataclass(frozen=True, slots=True)
class ComparatorRun:
    scenario_id: str
    kind: str
    complexity: str
    fixture_profile: str
    comparator: str
    planner_id: str
    candidate_ids: tuple[str, ...]
    selected_candidate_id: str
    estimated_score: float
    estimated_fulfillment_progress: float
    estimated_aggregate_risk: float
    feasible_candidate_count: int
    candidate_action_count: int
    hard_rejection_count: int
    selected_action_ids: tuple[str, ...]
    selected_action_descriptor_ids: tuple[str, ...]
    termination_reason: str
    expansions: int
    evaluations: int
    model_calls: int
    rollouts: int
    elapsed_ns: int
    seed: int
    budget_profile: str
    fixture_fingerprint: str
    world_fingerprint: str
    world_model_fingerprint: str
    evaluator_fingerprint: str
    comparator_fingerprint: str
    effect_boundary: str = "PROPOSAL_ONLY"

    def to_dict(self) -> dict[str, object]:
        result = asdict(self)
        result["candidate_ids"] = list(self.candidate_ids)
        result["selected_action_ids"] = list(self.selected_action_ids)
        result["selected_action_descriptor_ids"] = list(self.selected_action_descriptor_ids)
        return result


@dataclass(frozen=True, slots=True)
class MatchedDelta:
    comparator: str
    against: str
    paired_scenarios: int
    mean_estimated_score_delta: float
    wins: int
    ties: int
    losses: int
    sample_standard_deviation: float
    standard_error: float
    confidence_95_lower: float
    confidence_95_upper: float


@dataclass(frozen=True, slots=True)
class EvaluationBatch:
    protocol: str
    source_revision: str
    scenario_count: int
    comparator_count: int
    run_count: int
    corpus_fingerprint: str
    world_model_fingerprint: str
    evaluator_fingerprint: str
    comparator_fingerprints: dict[str, str]
    runs: tuple[ComparatorRun, ...]
    matched_deltas: tuple[MatchedDelta, ...]

    def manifest(self) -> dict[str, object]:
        return {
            "protocol": self.protocol,
            "source_revision": self.source_revision,
            "scenario_count": self.scenario_count,
            "comparator_count": self.comparator_count,
            "run_count": self.run_count,
            "corpus_fingerprint": self.corpus_fingerprint,
            "world_model_fingerprint": self.world_model_fingerprint,
            "evaluator_fingerprint": self.evaluator_fingerprint,
            "comparator_fingerprints": self.comparator_fingerprints,
            "effect_boundary": "PROPOSAL_ONLY",
            "paired_baseline": "GREEDY_BASELINE",
            "paired_sample_size_per_comparator": self.scenario_count,
            "confidence_interval_method": (
                "Normal-approximation 95% interval for the paired mean estimated-score delta; "
                "descriptive only, without multiplicity correction."
            ),
            (
                "runtime_measurement_note"
            ): "elapsed_ns is observational and is not deterministic across machines or runs",
            "evidence_limit": (
                "Planner-only fixture evaluation. It does not validate full graph lifecycle, "
                "approval, actual effects, restart recovery, or downstream fulfillment."
            ),
        }


def _best(candidates: tuple[PlanCandidate, ...]) -> PlanCandidate | None:
    if not candidates:
        return None
    return sorted(candidates, key=lambda item: (-item.evaluation.score, item.candidate_id))[0]


class _DeterministicSequentialProvider:
    model_backed = False

    def decide(self, request, state, available_actions):
        if not available_actions:
            return SequentialDecision(None, (), "No simulator-feasible action remains.")
        chosen = sorted(
            available_actions,
            key=lambda item: (-item.estimated_utility, item.risk_estimate, item.planning_action_id),
        )[0]
        return SequentialDecision(
            chosen.planning_action_id,
            chosen.supporting_evidence,
            "Deterministic utility/risk ordering; no model call was made.",
        )


def _greedy_baseline(
    request: PlanningRequest, world_model: SimulatorPlanningWorldModel
) -> tuple[PlanCandidate, ...]:
    """Evaluation-only one-step greedy baseline, not an application planner."""
    state = world_model.initial_state(request)
    candidates: list[PlanCandidate] = []
    for action in world_model.available_actions(request, state):
        next_state = world_model.apply(request, state, action)
        if next_state is None:
            continue
        evaluation = world_model.evaluate(request, next_state)
        candidate = build_candidate(
            request,
            next_state,
            (
                "Evaluation-only greedy baseline: one feasible simulator transition "
                "ranked by proposal score."
            ),
            world_model,
            evaluation,
        )
        if candidate is not None:
            candidates.append(candidate)
    best = _best(tuple(candidates))
    return (best,) if best else ()


def _budget_config(request: PlanningRequest) -> dict[str, object]:
    budget = request.budget
    # Exclude the wall-clock deadline: it is a run-time safety stop, not an experimental setting.
    return {
        "max_depth": budget.max_depth,
        "max_expansions": budget.max_expansions,
        "max_evaluations": budget.max_evaluations,
        "max_model_calls": budget.max_model_calls,
        "max_rollouts": budget.max_rollouts,
        "max_candidates": budget.max_candidates,
        "max_runtime_seconds": budget.max_runtime.total_seconds(),
    }


def _new_planners(fixture: ScenarioFixture):
    world_model = SimulatorPlanningWorldModel(SupplyChainSimulator())
    sequential = SequentialReasoningPlanner(world_model, _DeterministicSequentialProvider())
    tot = ThoughtSearchPlanner(world_model, DeterministicThoughtActionRanker())
    mcts = MctsSearchPlanner(
        world_model, MctsParameters(deterministic_seed=fixture.definition.seed)
    )
    router = PlannerRouter(sequential, tot, mcts)
    return world_model, sequential, tot, mcts, router


def _compare_one(
    fixture: ScenarioFixture,
    comparator: str,
    planner_callable: Callable[[], PlanningResult | tuple[PlanCandidate, ...]],
    planner_id: str,
    comparator_config: object,
) -> ComparatorRun:
    started = perf_counter_ns()
    raw = planner_callable()
    elapsed = perf_counter_ns() - started
    if isinstance(raw, PlanningResult):
        candidates = raw.candidates
        stats = raw.statistics
        termination = raw.termination_reason.value
        actual_planner_id = raw.planner_id.value
    else:
        candidates = raw
        stats = PlanningStatistics(expansions=len(candidates), evaluations=len(candidates))
        termination = "COMPLETED" if candidates else "NO_FEASIBLE_CANDIDATES"
        actual_planner_id = planner_id
    selected = _best(candidates)
    rejected = 0
    world_model = SimulatorPlanningWorldModel(SupplyChainSimulator())
    initial = world_model.initial_state(fixture.planning_request)
    available_actions = world_model.available_actions(fixture.planning_request, initial)
    for action in available_actions:
        next_state = world_model.apply(fixture.planning_request, initial, action)
        if (
            next_state is None
            or not world_model.evaluate(fixture.planning_request, next_state).feasible
        ):
            rejected += 1
    return ComparatorRun(
        scenario_id=fixture.definition.scenario_id,
        kind=fixture.definition.kind,
        complexity=fixture.planning_request.complexity.value,
        fixture_profile=fixture.definition.fixture_profile,
        comparator=comparator,
        planner_id=actual_planner_id,
        candidate_ids=tuple(candidate.candidate_id for candidate in candidates),
        selected_candidate_id=selected.candidate_id if selected else "",
        estimated_score=selected.evaluation.score if selected else 0.0,
        estimated_fulfillment_progress=selected.evaluation.expected_fulfillment_progress
        if selected
        else 0.0,
        estimated_aggregate_risk=selected.evaluation.aggregate_risk if selected else 0.0,
        feasible_candidate_count=len(candidates),
        candidate_action_count=len(available_actions),
        hard_rejection_count=rejected,
        selected_action_ids=tuple(action.planning_action_id for action in selected.actions)
        if selected
        else (),
        selected_action_descriptor_ids=tuple(action.descriptor_id for action in selected.actions)
        if selected
        else (),
        termination_reason=termination,
        expansions=stats.expansions,
        evaluations=stats.evaluations,
        model_calls=stats.model_calls,
        rollouts=stats.rollouts,
        elapsed_ns=elapsed,
        seed=fixture.definition.seed,
        budget_profile=fixture.definition.budget_profile,
        fixture_fingerprint=fixture.fixture_fingerprint,
        world_fingerprint=fixture.world_fingerprint,
        world_model_fingerprint=WORLD_MODEL_FINGERPRINT,
        evaluator_fingerprint=EVALUATOR_FINGERPRINT,
        comparator_fingerprint=_fingerprint(
            {"protocol": COMPARATOR_PROTOCOL, "name": comparator, "config": comparator_config}
        ),
    )


def run_planner_comparison(
    catalog: ScenarioCatalog,
    *,
    source_revision: str = "UNPINNED_WORKTREE",
) -> EvaluationBatch:
    """Run five paired proposal comparators across each registered scenario fixture."""
    if not source_revision.strip():
        raise ValueError("source_revision cannot be blank")
    fixtures = tuple(create_scenario_fixture(item) for item in catalog.scenarios)
    runs: list[ComparatorRun] = []
    comparator_fingerprints: dict[str, str] = {}
    for fixture in fixtures:
        world_model, sequential, tot, mcts, router = _new_planners(fixture)
        request = fixture.planning_request
        options = (
            (
                "COT_SEQUENTIAL",
                lambda planner=sequential, req=request: planner.plan(req),
                sequential.id.value,
                {"provider": "deterministic-utility-risk", "budget": _budget_config(request)},
            ),
            (
                "TOT_BOUNDED_SEARCH",
                lambda planner=tot, req=request: planner.plan(req),
                tot.id.value,
                {
                    "ranker": "deterministic-utility-risk",
                    "branching_factor": 2,
                    "beam_width": 4,
                    "budget": _budget_config(request),
                },
            ),
            (
                "RAP_INSPIRED_MCTS",
                lambda planner=mcts, req=request: planner.plan(req),
                mcts.id.value,
                {
                    "seed": fixture.definition.seed,
                    "rollout_depth": 4,
                    "budget": _budget_config(request),
                },
            ),
            (
                "GREEDY_BASELINE",
                lambda req=request, wm=world_model: _greedy_baseline(req, wm),
                "GREEDY_BASELINE",
                {"depth": 1, "rank": "simulator-score-then-id"},
            ),
            (
                "HYBRID_ROUTER",
                lambda planner=router, req=request: planner.plan(req),
                "HYBRID_ROUTER",
                {
                    "routing": "complexity-aware-policy-over-cot-tot-mcts",
                    "budget": _budget_config(request),
                },
            ),
        )
        for name, callable_, planner_id, config in options:
            run = _compare_one(fixture, name, callable_, planner_id, config)
            runs.append(run)
    greedy_by_scenario = {
        item.scenario_id: item for item in runs if item.comparator == "GREEDY_BASELINE"
    }
    deltas: list[MatchedDelta] = []
    for comparator in COMPARATORS:
        if comparator == "GREEDY_BASELINE":
            continue
        paired = [
            item
            for item in runs
            if item.comparator == comparator and item.scenario_id in greedy_by_scenario
        ]
        differences = [
            item.estimated_score - greedy_by_scenario[item.scenario_id].estimated_score
            for item in paired
        ]
        count = len(differences)
        average = sum(differences) / count if count else 0.0
        sample_sd = stdev(differences) if count > 1 else 0.0
        standard_error = sample_sd / sqrt(count) if count else 0.0
        interval_margin = 1.96 * standard_error
        deltas.append(
            MatchedDelta(
                comparator,
                "GREEDY_BASELINE",
                count,
                average,
                sum(value > 1e-12 for value in differences),
                sum(abs(value) <= 1e-12 for value in differences),
                sum(value < -1e-12 for value in differences),
                sample_sd,
                standard_error,
                average - interval_margin,
                average + interval_margin,
            )
        )
    corpus_fingerprint = _fingerprint(
        tuple((item.definition.scenario_id, item.fixture_fingerprint) for item in fixtures)
    )
    # One batch-level fingerprint per comparator must cover every scenario-specific
    # parameterization (including seed and budget profile), not merely the last fixture.
    comparator_fingerprints = {
        comparator: _fingerprint(
            {
                "protocol": COMPARATOR_PROTOCOL,
                "comparator": comparator,
                "scenario_configurations": sorted(
                    (item.scenario_id, item.comparator_fingerprint)
                    for item in runs
                    if item.comparator == comparator
                ),
            }
        )
        for comparator in COMPARATORS
    }
    return EvaluationBatch(
        COMPARATOR_PROTOCOL,
        source_revision,
        len(fixtures),
        len(COMPARATORS),
        len(runs),
        corpus_fingerprint,
        WORLD_MODEL_FINGERPRINT,
        EVALUATOR_FINGERPRINT,
        comparator_fingerprints,
        tuple(runs),
        tuple(deltas),
    )


def write_evaluation_batch(batch: EvaluationBatch, output_directory: str) -> None:
    """Write machine-readable evidence: manifest, per-run JSONL and matched CSV."""
    import csv
    from pathlib import Path

    target = Path(output_directory)
    target.mkdir(parents=True, exist_ok=True)
    (target / "manifest.json").write_text(
        json.dumps(batch.manifest(), indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (target / "runs.jsonl").write_text(
        "".join(json.dumps(run.to_dict(), sort_keys=True) + "\n" for run in batch.runs),
        encoding="utf-8",
    )
    with (target / "matched-deltas.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(
            stream,
            fieldnames=tuple(asdict(batch.matched_deltas[0]).keys())
            if batch.matched_deltas
            else (),
        )
        if batch.matched_deltas:
            writer.writeheader()
            writer.writerows(asdict(item) for item in batch.matched_deltas)

    summary_rows: list[dict[str, object]] = []
    grouping = sorted({(item.kind, item.complexity, item.comparator) for item in batch.runs})
    for kind, complexity, comparator in grouping:
        selected = [
            item
            for item in batch.runs
            if item.kind == kind and item.complexity == complexity and item.comparator == comparator
        ]
        total = len(selected)
        summary_rows.append(
            {
                "kind": kind,
                "complexity": complexity,
                "comparator": comparator,
                "scenario_count": total,
                "selected_candidate_count": sum(
                    bool(item.selected_candidate_id) for item in selected
                ),
                "selection_rate_denominator": total,
                "no_candidate_count": sum(not item.selected_candidate_id for item in selected),
                "estimated_score_sum": sum(item.estimated_score for item in selected),
                "estimated_score_denominator": total,
                "mean_estimated_score": sum(item.estimated_score for item in selected) / total
                if total
                else 0.0,
                "mean_estimated_fulfillment_progress": sum(
                    item.estimated_fulfillment_progress for item in selected
                )
                / total
                if total
                else 0.0,
                "mean_estimated_aggregate_risk": sum(
                    item.estimated_aggregate_risk for item in selected
                )
                / total
                if total
                else 0.0,
                "hard_rejection_count": sum(item.hard_rejection_count for item in selected),
                "hard_rejection_denominator": sum(item.candidate_action_count for item in selected),
                "candidate_action_count": sum(item.candidate_action_count for item in selected),
                "expansions": sum(item.expansions for item in selected),
                "evaluations": sum(item.evaluations for item in selected),
                "rollouts": sum(item.rollouts for item in selected),
                "model_calls": sum(item.model_calls for item in selected),
                "effect_boundary": "PROPOSAL_ONLY",
            }
        )
    with (target / "scenario-summary.csv").open("w", encoding="utf-8", newline="") as stream:
        fields = tuple(summary_rows[0]) if summary_rows else ()
        writer = csv.DictWriter(stream, fieldnames=fields)
        if summary_rows:
            writer.writeheader()
            writer.writerows(summary_rows)
