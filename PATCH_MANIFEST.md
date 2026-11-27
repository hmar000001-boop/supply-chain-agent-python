# CI Ruff formatting recovery — change-only patch

Files:
- `.github/workflows/ci.yml` — use the exact lock-resolved Ruff formatter in GitHub Actions, upload the corrected file(s) as an artifact, and require the source change to be committed.
- `docs/CI_RUFF_FORMAT_RECOVERY.md` — instructions and acceptance criteria.

No application source, test logic, dependency versions, lockfile, or Java repository files are changed by this patch.
