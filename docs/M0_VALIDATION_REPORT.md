# M0 Validation Report — Python Foundation

**Review date:** 2026-11-27  
**Status:** PARTIALLY VERIFIED — M0 IS NOT ACCEPTED  
**Scope:** initial repository foundation, Java-to-Python mapping, and framework proof-of-fit harness

## Summary

The initial Python repository structure, source-to-Python mapping, architecture decisions, proof tests,
and CI workflow have been prepared. Static syntax and configuration checks pass. The decisive
framework and PostgreSQL tests could not execute in this environment because the required packages
are not installed, package-index access is unavailable, and no local PostgreSQL/Docker service exists.

No framework integration, database persistence, lint, format, or remote CI result is represented as
passing.

## Results

| Check | Result | Detail |
|---|---|---|
| Python source compilation | PASS | `python -m compileall -q src tests` |
| Project metadata parsing | PASS | `pyproject.toml` parsed with Python `tomllib` |
| GitHub Actions YAML syntax | PASS, syntax only | Parsed by local YAML parser; its YAML 1.1 loader maps the unquoted GitHub key `on` to boolean `true`, which is a parser-version quirk, not a GitHub Actions validation. |
| LangGraph proof tests | BLOCKED | Pytest collection reports `ModuleNotFoundError: langgraph`. |
| LangChain structured-output proof | BLOCKED | Pytest collection reports `ModuleNotFoundError: langchain_openai`. |
| PostgreSQL checkpoint/resume | BLOCKED | LangGraph/Psycopg packages and a PostgreSQL service are unavailable locally. |
| Ruff lint and format | BLOCKED | Ruff is not installed and cannot be downloaded in this session. |
| Dependency lock generation | BLOCKED | `uv lock --offline` reports required packages are not cached. Online resolution also failed because package-index DNS access is unavailable. |
| Remote GitHub Actions | NOT RUN | No GitHub remote/repository or CI run has been created for this scaffold. |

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

1. Run `uv lock` with access to the configured Python package index and review/commit `uv.lock`.
2. Run `uv sync --all-groups --locked` on Python 3.13.
3. Run Ruff lint and formatting checks.
4. Run all non-integration proof tests.
5. Run the PostgreSQL checkpointer interrupt/resume test against PostgreSQL 16.
6. Push the repository and obtain a green GitHub Actions run.
7. Review actual framework versions and any API differences surfaced by the executed tests; update
   the proof harness if needed, then rerun the complete checks.

The CI workflow deliberately runs `uv lock --check` and `uv sync --locked`, so a missing or stale
lockfile blocks acceptance rather than silently resolving a different dependency graph.

## Scope assurance

This milestone creates only the Python project foundation and framework proof-of-fit harness. It does
not yet implement the supply-chain domain, simulator, CoALA memory services, Fan & Lan mechanisms,
planning algorithms, authoritative PostgreSQL application repositories, or the complete runtime.
Those belong to M1–M6.
