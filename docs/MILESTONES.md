# Python implementation milestones

## M0 — Baseline and framework proof-of-fit

**Status:** ACCEPTED on 2026-11-27, based on the user's confirmation that the complete GitHub
Actions CI workflow is green.

- Archive hashes, authoritative Java source and active book build tree recorded.
- Java module responsibilities mapped to Python packages.
- LangGraph subgraph and approval interrupt proof tests implemented.
- LangChain structured-output proof implemented with a mocked HTTP provider.
- PostgreSQL checkpointer reconstruction test implemented and included in the green CI run.
- Dependency lock, Python 3.13 tests and PostgreSQL CI gate were accepted by the user. Ruff checks were subsequently deferred across the active implementation milestones by explicit user instruction; they will be run together after M6.

The acceptance evidence is the user's report of a green GitHub Actions run; it was not executed by
this local authoring environment. See `M0_VALIDATION_REPORT.md` for that distinction.

## M1 — Domain foundation and deterministic simulator

**Status:** IMPLEMENTED LOCALLY; awaiting GitHub Actions validation.

Port business entities, typed values, immutable/versioned snapshots, constraints, commands,
deterministic transitions and scenario fixtures. Preserve money/quantity precision, validation,
rejection semantics and simulator determinism.

**Local result:** 35 focused domain/simulator tests pass; source/test compilation and AST parsing
pass. The complete repository CI is still to be confirmed by GitHub Actions. Ruff lint/format are deferred until after M6 by user instruction.

**Acceptance:** domain and simulator contract tests pass in CI, including Java-reference fixture
outcomes, together with the complete pre-existing M0 framework/PostgreSQL suite. Ruff is deferred.

## M2 — CoALA memory, actions and planning

**Status:** IMPLEMENTED LOCALLY; awaiting GitHub Actions validation.

Implemented the four separate memory stores and lifecycles, exact retrieval and store-specific
retention, typed internal/perception/grounding actions, capability/resource authorization,
precondition/idempotency ordering, bounded evidence-aware reasoning contracts, and three independent
simulator-grounded planning strategies (CoT-style sequential, bounded ToT-inspired search and
seeded RAP-inspired MCTS). Planning remains proposal-only and cannot bypass the action dispatcher.

**Local result:** 73 combined M1+M2 focused tests pass (35 M1 + 38 M2); Python compilation and AST
parsing pass. Complete repository CI must be confirmed by GitHub Actions. Ruff lint/format are deferred until after M6 by user instruction.

**Acceptance:** complete GitHub Actions workflow green, including the existing M0 framework/PostgreSQL
proof tests and all M1+M2 suites. PostgreSQL memory/action repositories and durable planner-session
checkpoints remain M5; LangGraph graph composition remains M4. Ruff is deferred until after M6.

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
M6 now provides its evaluation-only training/holdout gate with externally injected evidence verifiers
and no automatic policy activation. PostgreSQL adapters and durable mechanism state are M5. B5/GraSP
remains outside implementation scope.

**Local result:** 145 combined M1+M2+M3 tests pass (35 M1 + 38 M2 + 72 M3); Python compilation and AST
parsing pass. Full repository CI remains to be confirmed by GitHub Actions. Ruff lint/format are deferred until after M6 by user instruction.

**Acceptance:** complete GitHub Actions workflow green on the combined repository, including existing
M0 framework/PostgreSQL proofs and M1/M2/M3 regressions. Ruff is deferred until after M6.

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
targets. The complete workflow must be confirmed by CI. Ruff lint/format are deferred until after M6 by user instruction.

**Acceptance:** complete GitHub Actions workflow green, including M0 framework/PostgreSQL proofs, M1–M3
regressions, and M4 graph/interrupt and LangChain structured-output adapter tests. Ruff is deferred until
after M6.

## M5 — PostgreSQL persistence and recovery

**Status:** IMPLEMENTED LOCALLY; awaiting GitHub Actions PostgreSQL validation.

Added five ordered/checksummed PostgreSQL migrations; scope-bound repositories for all four CoALA
memory types, planner sessions, action idempotency, B1/B2/B3/B4/B6 state, B6 budget/leases, runtime
approvals, external observations and execution artifacts; PostgreSQL LangGraph checkpointer helpers;
and restart-safe composition. Concurrency tests cover action idempotency and resource-budget capacity.
A separate Python interpreter test reconstructs completed and unknown action records after the original
pool is closed. A PostgreSQL backup/restore runbook documents operator procedures; scheduled backups,
encryption and disaster recovery are not app features.

**Local result:** 159 focused unit tests pass; compilation and AST parsing pass. Nine PostgreSQL
integration tests are authored and collected but skip locally because `POSTGRES_DSN` is unavailable.
Five framework-dependent test modules also require the locked LangGraph/LangChain packages, which are
not installed in this authoring environment. GitHub Actions is the authoritative validation.

**Acceptance:** all nine M5 PostgreSQL integration tests pass in the dedicated PostgreSQL CI stage;
M0–M4 real framework tests and M1–M5 regression tests pass; migration checksums, concurrency,
separate-process reconstruction and no-blind-retry behavior are verified. Ruff remains deferred until
after M6.

## M6 — Integrated application and evaluation

**Status:** IMPLEMENTED LOCALLY; awaiting complete GitHub Actions validation.

Added the graph-facing split between typed decision and lifecycle service bundles, exact shared decision
service/resource-budget-guard identity checks, and a PostgreSQL application context that opens scoped M5
repositories and the LangGraph PostgreSQL checkpointer for the entire invoke/resume lifetime. The host
must still provide concrete decision/lifecycle implementations and trusted domain/identity/authority
ports; the composition factory deliberately has no permissive fallback.

Added the REQ-09 deterministic full-graph walkthrough. It pauses before approval, dispatches one scoped
simulated reservation through the real M2 action dispatcher/M1 simulator, loses the returned
acknowledgement, reconciles from an authoritative simulator observation without redispatch, and records
an unverified episode. The walkthrough's decision and host-approval responses are fixed demonstration
adapters, not a live model policy or real identity-provider integration. A PostgreSQL checkpointer test
runs the same graph interrupt/resume path in CI; simulator/action/memory state in that demo remains
in-memory, while M5 separately tests durable repository and action-ledger recovery.

Added the 25-row source M8 register, deterministic fixture factory, five proposal-only comparators (125
runs), matched differences against the greedy baseline, per-run JSONL, manifest fingerprints, descriptive
intervals and stratified CSV summaries. Added the evaluation-only B3 feedback training/holdout gate; it
requires independent evidence verifiers and disjoint training/holdout units, produces shadow candidates
only, and never activates a policy. The current planner-only corpus has no verified downstream outcomes.

**Local result:** 181 framework-independent M1–M6 tests pass; `compileall` passes for 121 Python source
and test files. Three LangGraph integration tests skip locally because LangGraph is unavailable, and
PostgreSQL execution is not available in the authoring environment. The M8 CLI generated 25 scenarios,
5 comparators, 125 proposal records, 4 matched comparisons, and 60 scenario-summary rows. The local run
uses an unpinned label; the GitHub run uses `GITHUB_SHA`. Ruff lint/format remains deliberately deferred.

**Acceptance:** complete GitHub Actions run green, including real installed LangGraph/LangChain tests,
PostgreSQL migrations/repositories, REQ-09 in-memory graph and PostgreSQL-checkpoint graph tests, and
source-pinned evidence artifact generation. The M8 planner-only run is not lifecycle evaluation or a
claim of improved operational performance. Mechanism ablations, full lifecycle execution of all 25
registered scenarios, and consequence-severity stratification remain uncompleted evaluation work; the
source register does not carry a consequence-severity field. After M6 GitHub acceptance, perform one
repository-wide Ruff format/lint cleanup, restore both CI stages, and obtain a fresh complete green run.
Only then freeze the source revision and lockfile for Python book conversion.

## Book conversion — only after M6

Create the second LaTeX repository from the authoritative Java book. Rewrite Part III Chapters 19–24
against the actual Python source. Then audit Part I and Part II for implementation-language references
and update only passages that genuinely need a Python-compatible explanation. Adapt appendices,
commands, diagrams, QR codes, links and source commit references. Build and validate the complete
book in its own CI.
