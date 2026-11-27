# M0 correction: commit Ruff formatting from CI

## Failure being corrected

The previous workflow ran `uv run ruff format .` successfully and packaged the corrected Python file(s), but then deliberately failed in the `Require Ruff formatting changes to be committed` step. The changed source existed only in the ephemeral GitHub Actions workspace and was not part of the repository commit. This was a workflow handoff failure, not a Ruff formatting failure.

## New behavior

On a successful push or manual workflow dispatch:

1. CI runs the exact Ruff version installed from the committed `uv.lock`.
2. If formatting is needed, CI applies `ruff format .` and verifies `ruff format --check .` succeeds.
3. CI runs the unit/framework tests and PostgreSQL integration tests against the formatted workspace.
4. If those checks pass, CI commits only the Python files changed by Ruff and pushes that formatting-only commit to the same branch.
5. Because a push made with `GITHUB_TOKEN` does not start another push-triggered workflow, CI explicitly dispatches `ci.yml` against that branch.
6. The second run checks out the committed revision. Ruff should report no changes; the complete suite must pass on that committed revision for M0 to be accepted.

The formatter correction artifact is still uploaded for audit and recovery. The user no longer needs to download, edit, or re-upload the formatted Python source when the workflow has permission to push.

## Permissions

The workflow now requests `contents: write` to push the formatting-only commit and `actions: write` to dispatch the verification run. The commit is limited to Python files reported as changed by Ruff. No application logic, dependency declaration, or lockfile is changed by this correction.

## Pull requests

Automatic commits are intentionally disabled for `pull_request` events, especially because forked pull requests must not receive write credentials. Such runs retain the formatted-file artifact and fail with an explicit message. Pushes to `main`/`master` and manual dispatches use the automatic correction flow.

## Acceptance

This workflow patch is not itself evidence that M0 is green. Acceptance requires the subsequent CI run on the automatically committed formatting revision to pass every step, including dependency lock verification, Ruff lint/format, LangGraph/LangChain tests, PostgreSQL integration and the full job.
