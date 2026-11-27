# M2 validation report

## Status

**Implemented locally; awaiting the repository's GitHub Actions CI run.** M0 was accepted based on the
user's confirmation of a green GitHub Actions run. The M2 patch assumes the M1 change-set has been
applied to the repository. M1's separate GitHub CI acceptance was not independently confirmed in
the supplied conversation; the full CI run after M2 application must therefore verify the combined
M1+M2 repository state.

## Local validation performed

Command:

```bash
PYTHONPATH=.:src pytest -q tests/unit/memory tests/unit/actions tests/unit/planning tests/unit/domain tests/unit/simulator
```

Result:

```text
73 passed
```

Breakdown:

| Suite | Tests | Result |
|---|---:|---|
| M1 domain | 15 | PASS |
| M1 simulator | 20 | PASS |
| M2 memory | 16 | PASS |
| M2 actions | 11 | PASS |
| M2 planning | 11 | PASS |
| **Combined focused suite** | **73** | **PASS** |

Additional validation:

- `python -m compileall -q src tests`: passed.
- AST parsing of all 65 Python source and test files: passed.
- Ruff lint/format: not executed locally because Ruff is not installed/cached and package-index
  access is unavailable in this authoring environment. GitHub Actions remains authoritative for
  Ruff and the complete repository workflow.
- M0 LangGraph/LangChain proof tests and PostgreSQL checkpoint integration were not rerun in this
  local focused command. They remain in the existing repository CI and must remain green after M2
  is applied.

## Corrections made during M2 verification

- Semantic timeline replacement now accepts only the exact staged proposal records, validates their
  revisions under the repository lock, and atomically supersedes the source while activating all
  segments.
- Historical procedural lookup returns a now-retired version when it was active at the requested
  knowledge time.
- Episode review metadata now follows the Java lifecycle: verified/rejected records clear
  unverified retention; rejected episodes retain review metadata/evidence and are not purged as
  unverified; superseded episodes preserve their original verification metadata.
- Episode, semantic-fact and procedure timestamps must exactly match their provenance recording time.
- Semantic replacement facts now retain a `supersedes_id` reference to the replaced fact.
- MCTS counts rejected simulator expansion attempts against the hard expansion budget.
- Working-memory typed values reject invalid runtime Python types instead of relying only on hints.

## Remaining acceptance checks

The change-set is accepted only after GitHub Actions reports green for the full repository, including
lock consistency, Ruff lint/format, M0 LangGraph/LangChain proofs, PostgreSQL checkpoint integration,
and the complete M1+M2 unit suites. No production-readiness claim follows from this CI result.
