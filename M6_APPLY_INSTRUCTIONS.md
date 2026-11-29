# M6 change-set application instructions

1. Download `M6_INTEGRATED_APPLICATION_EVALUATION_CHANGESET_ONLY.zip`.
2. Extract the ZIP into the root of the existing `supply-chain-agent-python` repository, preserving
   the relative paths. Allow the included M6 files to replace their existing counterparts.
3. Use `docs/M6_CHANGESET_MANIFEST.csv` to review the 23 added project files and 7 modified files.
   The PostgreSQL-backed full-application composition test is marked `integration` so it runs in the
   dedicated PostgreSQL stage rather than the non-database test stage.
4. Preserve `uv.lock`, `pyproject.toml`, `.python-version`, and all prior milestone files not listed
   in the manifest. The CI workflow is intentionally updated: Ruff lint/format remain disabled until
   the post-M6 cleanup pass; Python compilation, unit/framework tests, REQ-09, planner evaluation and
   PostgreSQL integration remain active.
5. Commit and push through GitHub.
6. Open the Python CI workflow and download `m6-application-evaluation-<run number>`.
7. Upload that artifact here, together with the complete failing job section if CI is red. The artifact
   should contain `req09-full-graph.json` and the four M8 evaluation files.

M6 is not accepted by local tests alone. The real LangGraph/LangChain tests and PostgreSQL integration
must pass in GitHub Actions. The M6 PostgreSQL checkpointer test exercises graph interrupt/resume, while
M5 separately tests durable memory, mechanism and action-ledger recovery.

The REQ-09 walkthrough uses deterministic demonstration decision/host adapters. It does not claim live
model-driven policy decisions, real human authentication, live ERP/WMS integration or real supplier and
carrier effects. The production application composition deliberately requires the host to supply real
 decision/lifecycle services and trusted identity, domain and authority ports.
