# First-run dependency lock bootstrap — historical note

This document records the temporary M0 bootstrap procedure used before the dependency lock was
available in the repository. It is retained for provenance; it is not the normal setup procedure.

The accepted repository workflow uses a committed `uv.lock` and checks it with `uv lock --check`,
then installs with `uv sync --all-groups --locked`. A dependency change must update `uv.lock` in the
same change-set. Do not regenerate or replace the lock casually.

For current setup instructions, use the repository root `README.md`.
