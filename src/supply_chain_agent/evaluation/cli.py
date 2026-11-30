"""Command-line entry point for the reproducible M8 planner-only evaluation."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from .catalog import ScenarioCatalog
from .planner_comparison import run_planner_comparison, write_evaluation_batch


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run proposal-only M8 planner comparison")
    parser.add_argument(
        "--scenario-register",
        type=Path,
        default=Path(__file__).with_name("data") / "m8-scenario-register.csv",
    )
    parser.add_argument("--output", type=Path, default=Path("build/m8-evaluation"))
    parser.add_argument(
        "--source-revision", default=os.environ.get("GITHUB_SHA", "UNPINNED_WORKTREE")
    )
    args = parser.parse_args(argv)
    catalog = ScenarioCatalog.load(args.scenario_register)
    batch = run_planner_comparison(catalog, source_revision=args.source_revision)
    write_evaluation_batch(batch, str(args.output))
    print(
        f"M8 planner-only comparison complete: {batch.scenario_count} scenarios, "
        f"{batch.comparator_count} comparators, {batch.run_count} proposal runs. "
        f"Output: {args.output}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
