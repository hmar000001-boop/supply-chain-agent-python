RUFF REMOVAL — CHANGE-ONLY PACKAGE

Target repository path:
  .github/workflows/ci.yml

This package replaces the workflow file using the exact workflow you pasted,
with all three Ruff-related blocks removed:
  1. Run Ruff formatting and lint checks
  2. Upload Ruff diagnostics
  3. Enforce Ruff checks

No other repository files are included or changed.

The following checks are preserved:
  - dependency lock verification/bootstrap
  - dependency installation
  - Python compileall
  - non-PostgreSQL unit/framework tests
  - REQ-09 deterministic walkthrough
  - M8 planner evaluation
  - PostgreSQL integration tests
  - M6 evidence artifact upload
  - bootstrapped uv.lock artifact upload

IMPORTANT:
Use the ZIP as a replacement/update package at the repository root.
The file must overwrite .github/workflows/ci.yml, not be added under a
nested duplicate directory. After the app pushes the change, inspect the
new commit's .github/workflows/ci.yml on GitHub. Search that file for
"Ruff": there should be no matches.
