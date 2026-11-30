Ruff cleanup workflow ordering correction — change-only package

Purpose
-------
The previous run reported:
  format-apply-exit-code.txt = 0
  safe-fix-exit-code.txt = 1
  format-check-after-exit-code.txt = 1
  diff-check-exit-code.txt = 0

Ruff's safe lint fixes run after the first formatting pass. Import sorting and
other safe fixes can leave files requiring another format pass. This update
reapplies `ruff format .` after `ruff check . --fix`, then gathers the final
lint statistics and checks formatting.

Contents
--------
.github/workflows/ci.yml   Replacement workflow file, preserving its repo path
ci-workflow.patch          Focused diff from the previous Ruff-cleanup workflow
CHANGESET_MANIFEST.csv     Files in this change-only package

Apply
-----
1. Extract this ZIP at the root of `supply-chain-agent-python`, preserving paths.
2. Review `.github/workflows/ci.yml` and `ci-workflow.patch`.
3. Commit and push the workflow change.
4. Upload the next `ruff-autofix-proposal-N.zip` artifact for review.

This package does not include application source, tests, lock files, or the
entire repository. It does not apply or commit the Ruff-generated source patch.
