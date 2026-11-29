# M6 PostgreSQL composition import fix

## Root cause

The M6 PostgreSQL-backed REQ-09 test imported
` supply_chain_agent.persistence.composition` at module scope. Pytest imports test modules
while collecting tests, before it applies `-m "not integration"`. Consequently, the regular
non-PostgreSQL stage attempted to import a PostgreSQL composition module while it was only
collecting (and would later deselect) that integration test.

The reported checkout also lacked `src/supply_chain_agent/persistence/composition.py`. That is
not an optional M6 helper: it is part of the M5 persistence change-set and supplies the
PostgreSQL repository bundle and LangGraph checkpointer context used by M6.

## Changes

1. Restore `src/supply_chain_agent/persistence/composition.py` byte-for-byte from the M5
   persistence change-set.
2. Move the `postgres_langgraph_checkpointer` import inside the M6 PostgreSQL integration test.
   The non-PostgreSQL test stage can collect and deselect the test without importing the
   PostgreSQL graph helper. The integration stage still imports the real function and fails
   normally if the required helper or database is unavailable.
3. Add a small unit regression test confirming the M5 composition helpers are importable without
   opening a database connection.

## Apply

Extract this ZIP into the root of `supply-chain-agent-python`, preserving relative paths and
allowing the included files to replace existing ones. Commit and push through GitHub.

Do not replace `uv.lock`, `pyproject.toml`, `.python-version`, or `.github/workflows/ci.yml`.

## Validation limits

The restored source is identical to the canonical M5 file. Python compilation, AST parsing and
module-import checks are performed on this patch. Real LangGraph checkpointer and PostgreSQL
execution remain GitHub Actions acceptance checks.
