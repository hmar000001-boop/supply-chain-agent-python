# M0 Ruff auto-commit correction — change-only patch

Files to add/replace:
- `.github/workflows/ci.yml` — replace the temporary-workspace failure guard with a narrowly scoped formatter commit and an explicit verification dispatch.
- `docs/CI_RUFF_AUTOCOMMIT_FIX.md` — explains the cause, behavior, permissions, PR exception and acceptance gate.

No Python source, test behavior, `pyproject.toml`, `uv.lock`, Java source or LaTeX source is changed by this patch.
