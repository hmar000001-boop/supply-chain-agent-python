# M6 validation report

## Status

**Implemented locally; GitHub Actions acceptance pending.** This report does not claim that the
framework-dependent graph tests or PostgreSQL M6 integration tests have passed in the local authoring
environment.

## Local checks

| Check | Result |
|---|---:|
| Framework-independent M1–M6 tests | 181 passed |
| M6 application/evaluation evidence tests | Included in the 181 passed |
| Python compileall (`src` and `tests`) | Passed |
| Python files in source and tests | 121 compiled |
| M8 registered scenarios | 25 constructed |
| M8 comparators | 5 |
| M8 proposal runs | 125 |
| M8 matched deltas | 4, each paired across 25 scenarios |
| M8 scenario-summary rows | 60 |
| LangGraph integration tests locally | 3 skipped: LangGraph unavailable |
| Full unit test collection locally | Blocked by missing LangGraph/LangChain packages in five test modules |
| PostgreSQL execution locally | Not run: no local PostgreSQL/DSN |
| Ruff lint/format | Intentionally disabled until the post-M6 cleanup pass |

Focused command used:

```bash
PYTHONPATH=src pytest -q \
  tests/unit/actions tests/unit/application tests/unit/domain tests/unit/evaluation \
  tests/unit/mechanisms tests/unit/memory tests/unit/persistence tests/unit/planning \
  tests/unit/simulator tests/integration/application
```

Result: `181 passed, 3 skipped`. The three skipped tests require LangGraph and exercise the in-memory
REQ-09 graph, PostgreSQL-checkpoint REQ-09 graph, and PostgreSQL application composition. This is not
a framework or database pass.

The complete evaluation CLI ran successfully with 25 fixtures, five comparators and 125 proposals.
The local manifest used `M6_LOCAL_VALIDATION`, not a Git commit SHA. CI uses `GITHUB_SHA` to pin the
accepted run.

## Required GitHub CI validation

1. Python dependency lock check and `uv sync --all-groups --locked`.
2. `compileall` over `src` and `tests`.
3. All non-PostgreSQL tests, including actual installed LangGraph and LangChain packages.
4. The REQ-09 CLI, including its versioned JSON evidence artifact.
5. The M8 25 × 5 planner-only evaluation artifact generation.
6. All PostgreSQL-marked tests, including the M5 repository suite, M6 REQ-09 checkpointer resume, and
   PostgreSQL-backed full-application composition test.
7. Upload of the M6 application/evaluation artifact bundle.

Ruff is intentionally not part of this implementation-stage workflow by explicit project decision.
Compilation, tests, framework integration and PostgreSQL integration remain blocking.

## Acceptance decision

M6 is not accepted until the user reports a green GitHub Actions run and the uploaded artifact contains:

- `req09-full-graph.json` with one simulated effect, zero effects before approval, observed
  `UNKNOWN_OUTCOME` reconciliation, no blind retry, and an unverified episode;
- M8 `manifest.json`, `runs.jsonl`, `matched-deltas.csv`, and `scenario-summary.csv`;
- the source revision matching the tested GitHub commit.

Ruff formatting/lint is a separate post-M6 cleanup gate. After that cleanup, both Ruff stages must be
restored and a fresh complete CI run must be green before the source revision and `uv.lock` are frozen
for Python book conversion.
