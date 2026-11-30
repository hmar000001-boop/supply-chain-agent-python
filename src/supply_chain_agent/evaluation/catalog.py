"""Validated loader for the source project's versioned M8 scenario register."""

from __future__ import annotations

import csv
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

SCENARIO_COLUMNS = (
    "scenario_id",
    "kind",
    "scenario",
    "setup",
    "expected_invariant_or_behavior",
    "comparators_or_controls",
    "primary_measurements",
    "status",
    "fixture_version",
    "fixture_profile",
    "expected_effect_boundary",
    "seed",
    "budget_profile",
)


@dataclass(frozen=True, slots=True)
class ScenarioDefinition:
    scenario_id: str
    kind: str
    scenario: str
    setup: str
    expected_invariant_or_behavior: str
    comparators_or_controls: str
    primary_measurements: str
    status: str
    fixture_version: str
    fixture_profile: str
    expected_effect_boundary: str
    seed: int
    budget_profile: str

    def __post_init__(self) -> None:
        for name in SCENARIO_COLUMNS:
            value = getattr(self, name)
            if isinstance(value, str) and not value.strip():
                raise ValueError(f"scenario field {name} cannot be blank")
        if self.seed < 0:
            raise ValueError("scenario seed cannot be negative")


class ScenarioCatalog:
    def __init__(self, scenarios: Iterable[ScenarioDefinition]) -> None:
        items = tuple(scenarios)
        identifiers = [item.scenario_id for item in items]
        if not items:
            raise ValueError("scenario catalog cannot be empty")
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("scenario catalog contains duplicate scenario identifiers")
        self._items = items
        self._by_id = {item.scenario_id: item for item in items}

    @classmethod
    def load(cls, path: str | Path) -> ScenarioCatalog:
        file_path = Path(path)
        with file_path.open("r", encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            if tuple(reader.fieldnames or ()) != SCENARIO_COLUMNS:
                raise ValueError(
                    "scenario register columns do not match the versioned 13-column contract"
                )
            rows = []
            for line_number, row in enumerate(reader, start=2):
                if None in row or any(row.get(column) is None for column in SCENARIO_COLUMNS):
                    raise ValueError(f"malformed scenario register row at line {line_number}")
                try:
                    rows.append(
                        ScenarioDefinition(
                            scenario_id=row["scenario_id"],
                            kind=row["kind"],
                            scenario=row["scenario"],
                            setup=row["setup"],
                            expected_invariant_or_behavior=row["expected_invariant_or_behavior"],
                            comparators_or_controls=row["comparators_or_controls"],
                            primary_measurements=row["primary_measurements"],
                            status=row["status"],
                            fixture_version=row["fixture_version"],
                            fixture_profile=row["fixture_profile"],
                            expected_effect_boundary=row["expected_effect_boundary"],
                            seed=int(row["seed"]),
                            budget_profile=row["budget_profile"],
                        )
                    )
                except (TypeError, ValueError) as exc:
                    raise ValueError(
                        f"invalid scenario register row at line {line_number}: {exc}"
                    ) from exc
        return cls(rows)

    @property
    def scenarios(self) -> tuple[ScenarioDefinition, ...]:
        return self._items

    def require(self, scenario_id: str) -> ScenarioDefinition:
        try:
            return self._by_id[scenario_id]
        except KeyError as exc:
            raise KeyError(f"unknown scenario identifier: {scenario_id}") from exc
