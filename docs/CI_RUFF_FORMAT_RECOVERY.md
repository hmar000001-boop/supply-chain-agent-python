# CI-assisted Ruff formatting recovery

## Why this temporary workflow behavior exists

The GitHub Actions log reports that `tests/unit/test_langgraph_proof_of_fit.py` would be reformatted, but the log does not include Ruff's proposed diff. The earlier manual edit did not apply Ruff's formatter and therefore did not resolve the finding.

This change makes GitHub Actions itself run the exact Ruff version resolved by the repository's `uv.lock`:

1. Run `ruff format --check .`.
2. If formatting is needed, run `ruff format .` in the temporary runner workspace.
3. Re-run `ruff format --check .` to prove the formatter output is clean.
4. Package only Python files actually changed by Ruff into the `ruff-format-correction-<run number>` artifact, preserving their repository paths.
5. Run the existing test steps against the formatted workspace.
6. Fail the final source-commit guard while the formatter changes remain uncommitted in the runner. This is intentional: a green CI must mean the repository itself contains the formatted files, not merely that a temporary runner modified them.

## What to do when the artifact appears

From the failed GitHub Actions run, download the artifact named `ruff-format-correction-<run number>`. It is a `.tar.gz` archive containing the formatted source file(s) at their repository-relative paths and `PATCH_FILES.txt`.

The user can upload the archive here. I will inspect its exact contents and prepare the minimal source-only correction ZIP. No local Python, uv, Ruff, terminal, or PC is required.

Alternatively, the formatted files can be copied into the repository using GitHub's web interface and committed. The next CI run should pass the formatting guard if no other Ruff formatting changes are required.

## Acceptance rule

The formatter artifact is diagnostic and corrective output, not an accepted source change. M0 remains open until the formatted file(s) are committed and the complete GitHub Actions workflow is green.
