# M0 CI Fix 003 — Ruff formatter

**Reported CI failure:** 2026-11-27, `uv run ruff format --check .`

## Finding

GitHub Actions reported that `tests/unit/test_langgraph_proof_of_fit.py` would be reformatted. The log did not
include the formatter diff. The project config sets a 100-character line length; the source contained one
93-character assertion comparing the returned capability-scope reference to its input value.

## Correction

The expected capability-scope reference is first assigned to a local variable, then compared in a shorter
assertion. This preserves the exact assertion and runtime behavior while keeping the line well below Ruff's
default and configured line lengths.

## Validation

- Python bytecode compilation: PASS.
- Python AST parsing: PASS.
- No source line exceeds 88 characters except existing docstrings/comments, which are not reformatted as
  executable code by the formatter.
- Ruff formatter: NOT RUN locally. Ruff is not installed/cached and package-index DNS access is unavailable.
- GitHub Actions: rerun required to confirm `uv run ruff format --check .`.

Reaching the formatter step in the supplied CI log indicates the preceding dependency-lock, dependency sync,
and Ruff lint steps completed in that run. It does not establish that tests or the full workflow pass.

## Files changed

- `tests/unit/test_langgraph_proof_of_fit.py`
- `README.md`
- `docs/M0_VALIDATION_REPORT.md`
