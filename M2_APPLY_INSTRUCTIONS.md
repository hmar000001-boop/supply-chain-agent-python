# Apply M2 change-set (GitHub-only workflow)

This archive is a **change-only patch** against the Python repository after M1 has been applied.
It does not contain the whole repository.

1. Download `M2_MEMORY_ACTIONS_PLANNING_CHANGESET_ONLY.zip`.
2. Open the ZIP and add its contents to the root of your existing `supply-chain-agent-python`
   repository using GitHub's upload-files interface. Preserve the relative directory paths.
3. When GitHub reports files with the same paths, replace those files. New files should be added.
4. **Do not delete or replace** your existing `.github/workflows/ci.yml`, `uv.lock`, `pyproject.toml`,
   `.env.example`, or any M0/M1 files not listed in the change manifest.
5. Commit the changes to your default working branch and allow GitHub Actions to run.
6. Send the complete CI result (or the first failing job log) for review.

The archive contains the manifest `M2_CHANGESET_MANIFEST.csv`. It lists every included file and
whether it is added or modified relative to the M1 repository baseline.

M2 is not accepted until the full GitHub Actions workflow is green. The local test report is included
for transparency; local Ruff and remote CI were not executed by this authoring environment.
