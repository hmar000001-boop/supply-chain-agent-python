Ruff diagnostics — change-only patch
====================================

This ZIP contains only the changed GitHub Actions workflow file and this
application note. It does NOT contain the Python repository.

Apply
-----
1. Unzip this archive into the ROOT of the existing supply-chain-agent-python
   repository, preserving directory paths and allowing ci.yml to be replaced.
2. Review the workflow diff before committing.
3. Commit and push the workflow change.
4. Open the resulting GitHub Actions run and download the artifact named
   ruff-diagnostics-<run number>.
5. Upload that artifact ZIP here for findings review.

What the workflow collects
--------------------------
- Ruff version and command exit codes.
- Lint counts grouped by rule.
- Complete JSON lint findings (file, location, rule and message).
- Ruff formatter check output and proposed formatting diff.
- A compact summary.md grouped by rule and affected file.

The diagnostic step is NON-GATING: it does not fail CI because Ruff finds
violations. It does not modify Python source. No unsafe fixes are applied.
The existing tests, REQ-09 walkthrough, M8 evaluation and PostgreSQL
integration test steps are unchanged.

After the findings have been reviewed and fixed in a separate change-only
package, strict Ruff lint and formatting checks should be restored in CI.
