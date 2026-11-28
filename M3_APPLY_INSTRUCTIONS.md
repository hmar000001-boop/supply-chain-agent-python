# M3 change-set application instructions

This is a **change-only** archive for the existing `supply-chain-agent-python` repository.

## Apply through GitHub on mobile

1. Download and extract `M3_FAN_LAN_MECHANISMS_CHANGESET_ONLY.zip`.
2. In the GitHub repository, upload the extracted files while preserving their directory paths.
3. For paths listed as `MODIFIED`, replace the existing file. For paths listed as `ADDED`, create the new file.
4. Do not delete existing files that are not listed in `M3_CHANGESET_MANIFEST.csv`.
5. Commit the changes to the same branch that contains the accepted M0 workflow and the M1/M2 changes.
6. Open GitHub Actions and allow the existing CI workflow to run. It may apply the existing automatic Ruff formatting correction and create a formatting commit before its clean verification run.
7. Send the complete run result, including any failed step logs.

## Files that must be preserved

This archive deliberately does not contain or replace:

- `.github/workflows/ci.yml`
- `uv.lock`
- `pyproject.toml`
- `.python-version`
- `.env.example`

Do not replace these with files from an older M0/M1/M2 ZIP. In particular, keep the currently green CI workflow and the committed dependency lockfile.

## Acceptance

The local focused test run passed 145 tests, but this is not M3 acceptance. M3 remains pending until GitHub Actions verifies the complete repository, including existing M0 LangGraph/LangChain/PostgreSQL proof tests, M1/M2 tests, M3 tests, Ruff lint/format and database integration.
