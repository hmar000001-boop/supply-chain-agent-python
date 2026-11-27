# M1 Validation Report — Domain Foundation and Deterministic Simulator

**Review date:** 2026-11-27  
**Status:** IMPLEMENTED LOCALLY; GitHub Actions validation pending.  
**Reference:** uploaded Java supply-chain application archive, SHA-256:
`8d2fd8eb0aef0ea65704349469619d789351ec7b085dd55a23d5041153f62d4c`.

## Local results

| Check | Result | Evidence |
|---|---|---|
| Domain unit tests | PASS | Included in the focused 35-test run |
| Simulator unit tests | PASS | Included in the focused 35-test run |
| Combined M1 test run | PASS | `35 passed in 0.13s` |
| Python compilation | PASS | `python -m compileall -q src tests` |
| AST parsing | PASS | 40 Python source/test files parsed |
| Configured line-length scan | PASS | No Python line exceeded 100 characters |
| Ruff lint | NOT RUN LOCALLY | Ruff executable/package is unavailable in this authoring environment |
| Ruff formatting | NOT RUN LOCALLY | Ruff executable/package is unavailable in this authoring environment |
| Full CI including M0 framework and PostgreSQL tests | PENDING | Must be confirmed by the user's GitHub Actions run |

The earlier first test command without `PYTHONPATH=src` could not import the source package. The
successful test run explicitly used `PYTHONPATH=src`; this is a local source-tree test invocation,
not a substitute for the CI-installed package test.

## Source coverage

The Python regression suite maps the Java domain value, snapshot, purchase-order and simulator tests.
Some related Java assertions are grouped into a single pytest function; additional tests cover the
Python public snapshot constructor and invalid map-key/entity identity. See
`M1_TEST_COVERAGE_MAP.md` for the method-level mapping.

## Scope and acceptance

M1 implements domain values and entities, typed identifiers, immutable/versioned snapshots,
cross-entity validation, all nine simulator commands, modeled effects, and the deterministic
transition engine. It does not implement memory, planning, mechanisms, graph runtime, database
repositories, or real external integrations.

M1 is not accepted until the changed repository passes GitHub Actions, including Ruff lint and
format, the 35 focused M1 tests, and the existing M0 framework/PostgreSQL suite.
