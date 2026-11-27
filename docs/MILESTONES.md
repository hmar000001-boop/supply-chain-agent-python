# Python implementation milestones

## M0 — Baseline and framework proof-of-fit

**Status:** ACCEPTED on 2026-11-27, based on the user's confirmation that the complete GitHub
Actions CI workflow is green.

- Archive hashes, authoritative Java source and active book build tree recorded.
- Java module responsibilities mapped to Python packages.
- LangGraph subgraph and approval interrupt proof tests implemented.
- LangChain structured-output proof implemented with a mocked HTTP provider.
- PostgreSQL checkpointer reconstruction test implemented and included in the green CI run.
- Dependency lock, Ruff lint/format, Python 3.13 tests and PostgreSQL CI gate accepted by the user.

The acceptance evidence is the user's report of a green GitHub Actions run; it was not executed by
this local authoring environment. See `M0_VALIDATION_REPORT.md` for that distinction.

## M1 — Domain foundation and deterministic simulator

**Status:** IMPLEMENTED LOCALLY; awaiting GitHub Actions validation.

Port business entities, typed values, immutable/versioned snapshots, constraints, commands,
deterministic transitions and scenario fixtures. Preserve money/quantity precision, validation,
rejection semantics and simulator determinism.

**Local result:** 35 focused domain/simulator tests pass; source/test compilation and AST parsing
pass. Ruff and the full repository CI are still to be confirmed by GitHub Actions.

**Acceptance:** domain and simulator contract tests pass in CI, including Java-reference fixture
outcomes; Ruff lint/format and the complete pre-existing M0 framework/PostgreSQL suite remain green.

## M2 — CoALA memory, actions and planning

**Status:** IMPLEMENTED LOCALLY; awaiting GitHub Actions validation.

Implemented the four separate memory stores and lifecycles, exact retrieval and store-specific
retention, typed internal/perception/grounding actions, capability/resource authorization,
precondition/idempotency ordering, bounded evidence-aware reasoning contracts, and three independent
simulator-grounded planning strategies (CoT-style sequential, bounded ToT-inspired search and
seeded RAP-inspired MCTS). Planning remains proposal-only and cannot bypass the action dispatcher.

**Local result:** 73 combined M1+M2 focused tests pass (35 M1 + 38 M2); Python compilation and AST
parsing pass. Ruff and complete repository CI must be confirmed by GitHub Actions.

**Acceptance:** complete GitHub Actions workflow green, including the existing M0 framework/PostgreSQL
proof tests and all M1+M2 suites. PostgreSQL memory/action repositories and durable planner-session
checkpoints remain M5; LangGraph graph composition remains M4.

## M3 — Fan & Lan mechanisms

Implement B1, B2, B3, B4 and B6 as independent typed services with the seven-field S/C/T/P/F/L/R
traceability. Preserve current Java correction and explicit evidence/activation boundaries.

**Acceptance:** mechanism invariants, version/fencing rules, failure cases and cross-mechanism tests
pass.

## M4 — LangGraph runtime and LangChain integration

Compose the cognitive-cycle graph, restricted B2 subgraph, conditional routes, model-facing adapters,
approval interrupts and deterministic provider fakes. Keep service logic out of graph nodes.

**Acceptance:** graph composition, route, loop, interrupt/resume, stale state and fault-injection tests
pass.

## M5 — PostgreSQL persistence and recovery

Implement domain repositories, migrations, transactions, action ledgers, durable budget/lease state,
checkpoint integration, backup/restore and restart reconciliation. Keep checkpoint state separate
from CoALA memory, mechanism state and simulator truth.

**Acceptance:** PostgreSQL integration, concurrency, process restart, recovery and no-duplicate-effect
tests pass.

## M6 — Integrated application and evaluation

Complete application composition, REQ-09 walkthrough, deterministic evaluation protocols, comparisons,
ablations, run provenance, security/build checks, docs and final source manifests.

**Acceptance:** full GitHub Actions CI green; all expected evidence files are generated and verified;
source revision and lockfile are frozen for the Python book conversion.

## Book conversion — only after M6

Create the second LaTeX repository from the authoritative Java book. Rewrite Part III Chapters 19–24
against the actual Python source. Then audit Part I and Part II for implementation-language references
and update only passages that genuinely need a Python-compatible explanation. Adapt appendices,
commands, diagrams, QR codes, links and source commit references. Build and validate the complete
book in its own CI.
