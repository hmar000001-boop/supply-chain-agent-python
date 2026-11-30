Ruff CI review-report change set
================================

This ZIP contains only the modified workflow file and its patch/manifest. It does not contain the repository.

Apply at the root of `supply-chain-agent-python`, preserving the `.github/workflows/ci.yml` path.

What changes:
- Retains the existing Ruff formatting + safe-fix proposal stage and its existing artifact.
- Adds a report step which publishes the detailed remaining Ruff findings directly into the GitHub Actions Job Summary.
- Reports before/after counts and counts by rule.
- Includes source context for non-E501 findings.
- Groups E501 findings by source file and gives exact line/column, line length and a short source preview.
- Does not use unsafe fixes, edit committed source, or make remaining Ruff findings a blocking gate.
- Preserves compile, unit/framework, REQ-09, M8 and PostgreSQL integration stages.

After the workflow runs, open the run summary and copy the `Ruff review report` section here. It is broken into rule/file sections so you can send only one section at a time if needed. The existing artifact still provides the full JSON and patch for archive/debug use.

Note: this workflow runs the formatter and safe fixes only in the GitHub runner workspace to prepare a proposal. It does not commit or push these changes.
