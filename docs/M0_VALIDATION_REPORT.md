# M0 Validation Report — Python Foundation

**Review date:** 2026-11-27  
**Status:** PARTIALLY VERIFIED — M0 IS NOT ACCEPTED (lock bootstrap and Ruff import-order corrections prepared)  
**Scope:** initial repository foundation, Java-to-Python mapping, and framework proof-of-fit harness

## Summary

The initial Python repository structure, source-to-Python mapping, architecture decisions, proof tests,
and CI workflow have been prepared. Static syntax and configuration checks pass. The first GitHub Actions
run exposed a packaging omission: the repository did not contain `uv.lock`, while CI required it with
`uv lock --check`. The workflow has now been corrected to bootstrap a real lock on the first run, continue with locked
installation and tests, upload the generated file as an artifact even if a later test fails, and enforce
strict checking after that generated lock is committed. The decisive
framework and PostgreSQL tests have not yet been independently confirmed in this environment.

No framework integration, database persistence, lint, format, or complete remote CI result is represented as
passing. The subsequent user-reported CI run progressed beyond dependency setup and reported one Ruff `I001`
import-order finding in `tests/integration/test_postgres_checkpoint_resume.py`; that import order has been corrected
in the current source change-set, but Ruff has not been rerun against the corrected file in this environment.

## Results

| Check | Result | Detail |
|---|---|---|
| Python source compilation | PASS | `python -m compileall -q src tests` |
| Project metadata parsing | PASS | `pyproject.toml` parsed with Python `tomllib` |
| GitHub Actions YAML syntax | PASS, syntax only | Parsed by local YAML parser; its YAML 1.1 loader maps the unquoted GitHub key `on` to boolean `true`, which is a parser-version quirk, not a GitHub Actions validation. |
| LangGraph proof tests | BLOCKED | Pytest collection reports `ModuleNotFoundError: langgraph`. |
| LangChain structured-output proof | BLOCKED | Pytest collection reports `ModuleNotFoundError: langchain_openai`. |
| PostgreSQL checkpoint/resume | BLOCKED | LangGraph/Psycopg packages and a PostgreSQL service are unavailable locally. |
| Ruff lint and format | PENDING REMOTE RECHECK | User-reported CI identified `I001` in the PostgreSQL integration test; import order corrected in this change-set. Local Ruff is unavailable, so the correction still requires a GitHub Actions rerun. |
| Dependency lock generation | BLOCKED LOCALLY | `uv lock --offline` reports required packages are not cached. Online resolution failed because package-index DNS access is unavailable. The first GitHub Actions run can now generate and upload the real lock. |
| Remote GitHub Actions | PARTIAL | First run exposed missing `uv.lock`; bootstrap workflow was prepared. A later user-provided run progressed to `ruff check` and reported `I001`; current change-set corrects that import ordering. Full CI is still not green/confirmed. |

## Exact commands attempted

```bash
python -m compileall -q src tests
python -m pytest -q -m "not integration"
uv lock --offline
```

The compile command completed successfully. Pytest stopped during collection because framework
imports were unavailable; no test body executed. The offline lock command could not resolve the
pinned dependencies from cache.

## Required steps before M0 acceptance

1. Push the corrected workflow. On the first successful dependency-resolution run, download the
   `uv-lock-bootstrap-*` artifact from GitHub Actions and commit its `uv.lock` at the repository root.
2. Confirm a subsequent run executes `uv lock --check` against the committed lock.
3. Run/confirm `uv sync --all-groups --locked` on Python 3.13.
4. Apply the Ruff `I001` import-order correction in this change-set, then rerun Ruff lint and formatting checks.
5. Run all non-integration proof tests.
6. Run the PostgreSQL checkpointer interrupt/resume test against PostgreSQL 16.
7. Review actual framework versions and any API differences surfaced by the executed tests; update
   the proof harness if needed, then rerun the complete checks.

The CI workflow now has an explicitly temporary first-run bootstrap path. If `uv.lock` exists, it runs
`uv lock --check`; if it is absent, it runs `uv lock`, proceeds with `uv sync --locked` and the tests, then
uploads the generated file as an artifact (also when a later test fails). M0 is still not accepted until that
artifact is committed and a later run proves that strict committed-lock validation succeeds.

## Scope assurance

This milestone creates only the Python project foundation and framework proof-of-fit harness. It does
not yet implement the supply-chain domain, simulator, CoALA memory services, Fan & Lan mechanisms,
planning algorithms, authoritative PostgreSQL application repositories, or the complete runtime.
Those belong to M1–M6.
