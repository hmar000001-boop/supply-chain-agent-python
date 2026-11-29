# M4 apply instructions

1. Keep the existing `.github/workflows/ci.yml`, `uv.lock`, `pyproject.toml`, and `.python-version` unchanged.
2. Extract this ZIP into the repository root, preserving the included relative paths.
3. The archive contains only M4 additions and the explicitly listed modified files; it is not a replacement repository.
4. Commit and push the extracted files through GitHub.
5. Let the existing GitHub Actions workflow run. Its Ruff formatter may create the repository's configured automatic formatting commit; allow that run and the subsequent verification run to complete.
6. Send the full Actions result, especially any first failing step. Do not treat the local static report as proof that LangGraph or LangChain integration passed.

M4 will be accepted only after the complete workflow is green. M5 and M6 do not start before that gate.
