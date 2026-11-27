# M0 CI Fix 002 — Ruff import ordering

**Reported CI failure:** 2026-11-27, `uv run ruff check .`

## Finding

Ruff reported `I001` in `tests/integration/test_postgres_checkpoint_resume.py`. The two imports from
`langgraph` were not in isort order: `langgraph.types` appeared before `langgraph.checkpoint.postgres`.

## Correction

The imports are now ordered as follows:

```python
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.types import Command
```

No runtime behavior or test logic changed.

## Validation status

The source change is verified by inspection and Python AST compilation. Ruff itself could not be rerun
in the editing environment because Ruff and the project's locked dependencies are not available in the
local cache and package-index DNS access is unavailable. GitHub Actions must rerun `uv run ruff check .`
and the subsequent format, unit, and PostgreSQL integration steps. This fix does not establish M0
acceptance or a green CI result.

## Files changed

- `tests/integration/test_postgres_checkpoint_resume.py`
- `README.md`
- `docs/M0_VALIDATION_REPORT.md`
- `docs/M0_CHANGESET_MANIFEST.csv`
- `docs/M0_CI_FIX_002_RUFF_IMPORT_ORDER.md`
