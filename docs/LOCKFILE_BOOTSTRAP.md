# First-run dependency lock bootstrap

The repository is intentionally not shipped with a hand-written or fabricated `uv.lock`. A valid lock
must be resolved from the actual Python package index so it contains the complete compatible dependency
graph and artifact hashes.

## First GitHub Actions run

When `uv.lock` is missing, `.github/workflows/ci.yml` runs `uv lock` once in the hosted runner. If
resolution succeeds, the workflow continues with `uv sync --all-groups --locked` and the test steps,
then uploads the resulting file as an artifact named `uv-lock-bootstrap-<run number>`. The upload step
runs even if a later test step fails, so the resolved lock can still be retrieved for review.

1. Open the successful GitHub Actions run.
2. Download the `uv-lock-bootstrap-*` artifact.
3. Extract `uv.lock` into the repository root, beside `pyproject.toml`.
4. Commit and push `uv.lock` without editing its generated contents.

The artifact is retained for 14 days. If the first run fails before resolving dependencies, no lock
artifact will be available; fix the package-index or resolver failure and rerun.

## Subsequent runs

Once `uv.lock` is committed, CI runs `uv lock --check` and `uv sync --all-groups --locked`. A stale
lock or a changed project dependency declaration then fails CI until the lock is regenerated and
committed intentionally.

## Local alternative

With Python 3.13, `uv` installed, and access to the configured package index:

```bash
uv lock
uv lock --check
uv sync --all-groups --locked
```

Do not claim fully reproducible dependency installation until the generated `uv.lock` is committed.
