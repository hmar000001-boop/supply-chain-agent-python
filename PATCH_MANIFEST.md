# M0 — setup-python post-job cache correction

## Files to replace

- `.github/workflows/ci.yml`

## Exact change

Removed `cache: "pip"` from the `actions/setup-python@v5` step. The step still selects Python 3.13. Dependency installation and caching remain handled by `uv sync` and `astral-sh/setup-uv@v6`.

## Why

This project does not install dependencies with pip. The `setup-python` pip-cache post-job hook tries to save `/home/runner/.cache/pip`, but that directory is not created by the uv-based install. The resulting cache-save error/warning occurs during post-job cleanup. Removing the unused pip cache avoids the failing hook without changing Python or dependency versions.

The Node.js `punycode` deprecation message is separate and non-fatal; this patch does not alter unrelated GitHub Action dependencies.

## Preserved behavior

- Python version remains 3.13.
- `uv` dependency caching remains enabled.
- `uv.lock` validation and installation remain unchanged.
- Ruff formatting/autocommit logic remains unchanged.
- Unit and PostgreSQL integration tests remain unchanged.

## Validation

This is a one-line workflow configuration removal plus explanatory YAML comments. The patch has been checked against the current M0 auto-format workflow. GitHub Actions must confirm the next run; no claim of remote CI success is made here.
