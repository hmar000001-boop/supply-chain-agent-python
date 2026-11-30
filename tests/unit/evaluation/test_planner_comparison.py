from __future__ import annotations

import json
from pathlib import Path

from supply_chain_agent.evaluation.catalog import ScenarioCatalog
from supply_chain_agent.evaluation.planner_comparison import (
    COMPARATORS,
    run_planner_comparison,
    write_evaluation_batch,
)

REGISTER = (
    Path(__file__).parents[3]
    / "src"
    / "supply_chain_agent"
    / "evaluation"
    / "data"
    / "m8-scenario-register.csv"
)


def test_m8_runs_five_proposal_only_comparators_for_all_25_scenarios(tmp_path: Path) -> None:
    catalog = ScenarioCatalog.load(REGISTER)
    batch = run_planner_comparison(catalog, source_revision="unit-test-revision")

    assert batch.scenario_count == 25
    assert batch.comparator_count == 5
    assert batch.run_count == 125
    assert {item.comparator for item in batch.runs} == set(COMPARATORS)
    assert all(item.effect_boundary == "PROPOSAL_ONLY" for item in batch.runs)
    assert all(item.model_calls == 0 for item in batch.runs)
    assert all(item.world_model_fingerprint for item in batch.runs)
    assert all(item.fixture_fingerprint for item in batch.runs)
    assert len(batch.matched_deltas) == 4
    assert all(item.paired_scenarios == 25 for item in batch.matched_deltas)
    assert all(item.sample_standard_deviation >= 0 for item in batch.matched_deltas)
    assert all(
        item.confidence_95_lower <= item.mean_estimated_score_delta <= item.confidence_95_upper
        for item in batch.matched_deltas
    )
    assert all(item.candidate_action_count >= 0 for item in batch.runs)
    assert all(isinstance(item.selected_action_ids, tuple) for item in batch.runs)

    write_evaluation_batch(batch, str(tmp_path))
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert manifest["run_count"] == 125
    assert manifest["effect_boundary"] == "PROPOSAL_ONLY"
    assert len((tmp_path / "runs.jsonl").read_text().splitlines()) == 125
    assert (tmp_path / "matched-deltas.csv").is_file()
    summary = (tmp_path / "scenario-summary.csv").read_text()
    assert "scenario_count" in summary
    assert "selection_rate_denominator" in summary
    assert "hard_rejection_denominator" in summary
    assert "PROPOSAL_ONLY" in summary
    deltas = (tmp_path / "matched-deltas.csv").read_text()
    assert "confidence_95_lower" in deltas
    assert "confidence_95_upper" in deltas


def test_reproducibility_fingerprints_exclude_observational_runtime_measurements() -> None:
    catalog = ScenarioCatalog.load(REGISTER)
    left = run_planner_comparison(catalog, source_revision="same-revision")
    right = run_planner_comparison(catalog, source_revision="same-revision")
    assert left.corpus_fingerprint == right.corpus_fingerprint
    assert left.comparator_fingerprints == right.comparator_fingerprints
    left_projection = [
        (
            r.scenario_id,
            r.comparator,
            r.candidate_ids,
            r.selected_candidate_id,
            r.estimated_score,
            r.termination_reason,
        )
        for r in left.runs
    ]
    right_projection = [
        (
            r.scenario_id,
            r.comparator,
            r.candidate_ids,
            r.selected_candidate_id,
            r.estimated_score,
            r.termination_reason,
        )
        for r in right.runs
    ]
    assert left_projection == right_projection
