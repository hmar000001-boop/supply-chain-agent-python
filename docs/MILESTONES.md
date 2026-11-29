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

**Status:** IMPLEMENTED LOCALLY; awaiting complete GitHub Actions validation.

Implemented B1 activation-aware retrieval, M2 candidate adaptation, bounded feature learning and
maintenance; B2 typed impasses, parent-protected child findings and governed recovery-procedure
draft/approval/promotion; B3 mandatory-content workspace admission, bounded coalition proposals,
broadcast receipts and independently verified outcome evidence; B4 persistent intention, immutable
objective fingerprint, reconsideration, delegation, completion and termination governance; and B6
uncertainty/meta-control, compute budgets, in-memory reservation leases/fencing, conservative expiry
recovery and independent calibration lifecycle.

All five mechanisms expose the seven-field S/C/T/P/F/L/R traceability representation. The Java B3
coalition-feedback training service is used by evaluation tooling rather than the operational runtime;
its training/holdout/activation experiment is deferred to M6. PostgreSQL adapters and durable mechanism
state are M5. B5/GraSP remains outside implementation scope.

**Local result:** 145 combined M1+M2+M3 tests pass (35 M1 + 38 M2 + 72 M3); Python compilation and AST
parsing pass. Ruff and full repository CI remain to be confirmed by GitHub Actions.

**Acceptance:** complete GitHub Actions workflow green on the combined repository, including existing
M0 framework/PostgreSQL proofs, M1/M2 regressions, M3 mechanism tests and Ruff lint/format.

## M4 — LangGraph runtime and LangChain integration

**Status:** IMPLEMENTED LOCALLY; awaiting GitHub Actions validation.

Implemented the LangGraph cognitive-cycle controller, typed checkpoint state, restricted B2 child graph,
bounded route/loop limits, uncertainty refresh gates, host-controlled clarification/evidence/human/approval
interrupts, exact candidate/intention approval binding, pre-dispatch revalidation, observation reconciliation,
and no-blind-retry handling. Added LangChain structured request classification and evidence-bounded structured
reasoning adapters. The graph depends on the `CognitiveCycleOperations` port; concrete decision/lifecycle
service composition is M6, following the Java architecture. The default InMemorySaver is for tests/examples;
PostgreSQL checkpointing and durable memory/action/mechanism repositories remain M5.

**Local result:** 145 M1+M2+M3 tests plus 5 M4 framework-neutral contract tests pass (150 total).
Twelve LangChain adapter logic cases pass under minimal compatibility stubs; they do not replace testing
against the real LangChain packages. Fourteen LangGraph integration cases are authored but were not
runnable locally because LangGraph is unavailable. Python compilation and AST parsing pass for 91 files.
A static graph declaration check found 28 nodes, 14 direct edges and 15 conditional routes with no missing
targets. Ruff and the complete workflow must be confirmed by CI.

**Acceptance:** complete GitHub Actions workflow green, including M0 framework/PostgreSQL proofs, M1–M3
regressions, M4 graph/interrupt and LangChain structured-output adapter tests, Ruff lint and Ruff format.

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
