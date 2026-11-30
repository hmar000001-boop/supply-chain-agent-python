Ruff automatic-cleanup proposal — change-only workflow update
============================================================

This ZIP contains only:
- .github/workflows/ci.yml (the workflow update)
- ci-workflow.patch (the exact workflow diff)
- this application note

It does NOT contain the Python repository or application source files.

Apply
-----
1. Extract this ZIP into the ROOT of the existing supply-chain-agent-python
   repository, preserving paths and replacing .github/workflows/ci.yml.
2. Review ci-workflow.patch.
3. Commit and push the workflow update.
4. Open the resulting GitHub Actions run.
5. Wait for the normal compile, unit/framework, REQ-09, M8 evaluation and
   PostgreSQL integration steps to finish. The workflow runs Ruff formatting
   and safe fixes before those validation steps.
6. Download the artifact named ruff-autofix-proposal-<run number> and upload
   that ZIP here.

What this run does
------------------
- Captures pre-cleanup Ruff findings.
- Runs `uv run ruff format .`.
- Runs `uv run ruff check . --fix` using Ruff's default safe fixes only.
- It does NOT use `--unsafe-fixes`.
- Captures post-cleanup findings and formatter verification.
- Exports only the changed tracked files under src/ and tests/ as
  ruff-autofix.patch, plus the list/statistics of changed paths.
- Runs the existing application validation steps against the formatted and
  safely autofixed working tree.

Important
---------
The GitHub runner does not commit or push any Python source changes. The patch
is a review proposal. Upload the artifact so the patch and residual findings
can be inspected before applying any source changes to the repository.
Remaining lint violations are reported but are not strict-gated yet.
