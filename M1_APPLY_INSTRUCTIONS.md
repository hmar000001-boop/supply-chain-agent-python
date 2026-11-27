# Applying the M1 change-only package

This archive is a change-set for the existing `supply-chain-agent-python` repository, not a
replacement copy of the complete repository.

1. Add each file marked `Added` in `docs/M1_CHANGESET_MANIFEST.csv` at the same path.
2. Replace each file marked `Modified` with the version in this archive.
3. Do not delete files that are not listed in the manifest.
4. Keep the existing committed `uv.lock`, `pyproject.toml`, `.github/workflows/ci.yml`, and other M0
   files. This M1 archive intentionally does not contain or replace the workflow or dependency lock.
5. Commit the M1 change-set and push it to the branch that runs Python CI.
6. Allow the configured CI formatter correction (if any) to finish and inspect the final run. The
   M1 milestone is accepted only after the full workflow is green.

The archive includes the M1 code, regression tests, coverage map, validation report, and a file
manifest. It does not include `.venv`, bytecode, pytest caches, generated artifacts, or Git history.
