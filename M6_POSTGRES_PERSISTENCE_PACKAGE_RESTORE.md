# M6 PostgreSQL persistence package restoration

## Why this patch is required

The latest GitHub Actions run confirms that `composition.py` is present but its direct dependency
`persistence/migration_runner.py` is missing. The previous correction restored only `composition.py`,
which was incomplete. The M5 persistence package is a cohesive unit: its package initializer imports
the migration runner and all PostgreSQL adapters, and the composition module imports those adapters.
Restoring only one file can therefore expose another missing-module error at the next import.

## Apply from a phone using GitHub

1. Extract this ZIP while preserving folder paths.
2. Upload/replace the included files at the repository root.
3. Do not replace `.github/workflows/ci.yml`, `pyproject.toml`, `uv.lock`, or `.python-version`.
4. Commit and push the restored files.
5. Rerun GitHub Actions.

## Included

- The complete canonical `src/supply_chain_agent/persistence/` subtree from the original M5 change-set,
  including `migration_runner.py`, adapter modules and all five SQL migrations.
- The five M5 mechanism package initializers that export the repository protocols consumed by adapters.
- The M5 persistence unit and PostgreSQL integration test modules.
- A strengthened import regression test that verifies composition and the five-version migration
  manifest are importable without opening a database connection.

The source files are restored byte-for-byte from the original M5 ZIP. The strengthened import test
is newly authored for this recovery patch. This patch does not change runtime behavior or dependencies.
