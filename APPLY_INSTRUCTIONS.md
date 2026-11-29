# Apply M6 PostgreSQL integration correction

1. Extract this ZIP at the repository root, preserving the `src/` and `tests/` paths.
2. Allow the included six source/test paths to be added or replaced.
3. Do not replace `uv.lock`, `pyproject.toml`, `.python-version`, or `.github/workflows/ci.yml`.
4. Commit and push the changes through GitHub.
5. Rerun the GitHub Actions workflow.

Expected effects:

- The CoALA episode insert stores a valid 64-character SHA-256 fingerprint.
- The fingerprint stays unchanged through episode verification and later idempotent retries.
- B2 recovery-procedure artifacts decode their canonical `evidence` array-of-pairs representation.
- Existing database migrations and persistence interfaces remain unchanged.

M6 remains open until the full PostgreSQL integration stage and complete CI are green.
