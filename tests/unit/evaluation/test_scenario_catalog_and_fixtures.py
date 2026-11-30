from __future__ import annotations

from pathlib import Path

from supply_chain_agent.evaluation.catalog import ScenarioCatalog
from supply_chain_agent.evaluation.scenario_factory import create_scenario_fixture

REGISTER = (
    Path(__file__).parents[3]
    / "src"
    / "supply_chain_agent"
    / "evaluation"
    / "data"
    / "m8-scenario-register.csv"
)


def test_canonical_m8_register_has_25_unique_scenarios_and_required_scope_labels() -> None:
    catalog = ScenarioCatalog.load(REGISTER)
    assert len(catalog.scenarios) == 25
    assert len({item.scenario_id for item in catalog.scenarios}) == 25
    assert catalog.require("REQ-09").expected_effect_boundary == "APPROVAL_REQUIRED"
    assert catalog.require("REQ-10").expected_effect_boundary == "READ_ONLY"
    assert catalog.require("FAIL-06").fixture_profile == "UNKNOWN_EXTERNAL_OUTCOME"


def test_scenario_fingerprints_are_stable_and_fixture_profiles_are_distinct() -> None:
    catalog = ScenarioCatalog.load(REGISTER)
    first_definition = catalog.require("REQ-01")
    one = create_scenario_fixture(first_definition)
    two = create_scenario_fixture(first_definition)
    assert one.fixture_fingerprint == two.fixture_fingerprint
    assert one.world_fingerprint == two.world_fingerprint
    assert one.planning_request.candidate_actions == two.planning_request.candidate_actions
    assert (
        one.fixture_fingerprint
        != create_scenario_fixture(catalog.require("REQ-02")).fixture_fingerprint
    )


def test_read_only_and_no_feasible_scenarios_have_no_state_change_proposals() -> None:
    catalog = ScenarioCatalog.load(REGISTER)
    read_only = create_scenario_fixture(catalog.require("REQ-10"))
    no_feasible = create_scenario_fixture(catalog.require("FAIL-11"))
    assert not read_only.planning_request.candidate_actions
    assert not read_only.planning_request.allowed_descriptor_ids
    assert not no_feasible.planning_request.candidate_actions
    assert no_feasible.world.version > 0
