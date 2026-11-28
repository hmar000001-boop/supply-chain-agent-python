# M3 validation report

**Status:** M3 implementation prepared; GitHub Actions validation pending.

## Local verification

Command:

```bash
PYTHONPATH=src python -m pytest -q \
  tests/unit/domain tests/unit/simulator tests/unit/memory \
  tests/unit/actions tests/unit/planning tests/unit/mechanisms
```

Result: **145 passed**.

| Suite | Tests | Result |
|---|---:|---|
| M1 domain and simulator | 35 | PASS |
| M2 memory, actions and planning | 38 | PASS |
| M3 B1/B2/B3/B4/B6 mechanisms | 72 | PASS |
| **Combined** | **145** | **PASS** |

Additional local checks:

- Python source and test modules compile successfully with Python 3.13.
- All source and test modules parse successfully with `ast.parse`.
- ZIP contents and SHA-256 will be verified after packaging.

## Not claimed as locally verified

Ruff is not installed in the authoring environment and package-index DNS is unavailable. Ruff lint and
format checks therefore have not been executed locally. The existing GitHub Actions workflow is the
source of truth for Ruff and the full application gate; its automatic formatting correction must remain
in place. The local environment also has no PostgreSQL service. M0's LangGraph/LangChain/PostgreSQL proof
suite must be rerun by GitHub Actions against the combined repository.

## Implementation boundaries

- M3 repositories are in-memory reference adapters. Durable PostgreSQL persistence and recovery are M5.
- B3 operational workspace admission and broadcast are implemented. The Java evaluation-only coalition
  feedback-policy trainer/holdout/activation path is an M6 evaluation extension and is not claimed here.
- B5/GraSP is not implemented.
- No live ERP/WMS, supplier or carrier side effects are performed.
- Unit tests and CI do not establish production readiness, scientific replication or adaptive performance.

## Acceptance gate

M3 is accepted only after GitHub Actions passes the complete existing workflow on the combined M0+M1+M2+M3
repository, including Ruff, all non-PostgreSQL tests, PostgreSQL integration and the framework proof tests.
