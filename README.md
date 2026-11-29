# Supply-Chain Agent — Python

A Python reference implementation of a simulated supply-chain agentic application informed by
CoALA and Fan & Lan. It is the Python counterpart to the existing Java 21 application, using
LangGraph and LangChain Python while preserving the application's important behavioral and
architectural boundaries.

**Status:** M0 (framework foundation) was accepted after the user confirmed green GitHub Actions CI
on 2026-11-27. M1 (domain/simulator), M2 (CoALA memory/actions/planning), M3 (B1/B2/B3/B4/B6), M4
(LangGraph/LangChain runtime), M5 (PostgreSQL persistence/recovery) and M6 (application composition,
REQ-09 walkthrough and M8 planner evaluation) are implemented locally. The M1–M6 framework-independent
suite reports 181 local passes. Three graph integration tests are skipped locally because LangGraph is
not installed, and PostgreSQL execution is unavailable locally; GitHub Actions is the authoritative gate
for real framework and database integration. Ruff lint/format remains intentionally deferred by user
instruction until one post-M6 cleanup pass. Compilation, functional tests, real framework tests and
PostgreSQL integration remain active CI gates.

## Scope and non-goals

- One request-driven supply-chain agent operating against a deterministic simulated world.
- CoALA memory responsibilities remain distinct: working, episodic, semantic, and procedural.
- Internal actions (retrieval, reasoning, learning) remain distinct from external perception and
grounding actions.
- Fan & Lan mechanisms B1, B2, B3, B4, and B6 remain separately identifiable and testable.
- CoT-style sequential planning, bounded ToT-inspired search, and domain-grounded RAP-inspired
  MCTS remain planning strategies, not framework features.
- LangGraph owns graph state transitions, routing, subgraphs, interruption, and checkpoint
  integration. LangChain provides model-facing interfaces and structured-output adapters.
- Python services own domain truth, feasibility, authority, and external-effect rules.

This is an educational engineering reference against a simulator. It is not a live ERP/WMS
integration or a claim of production deployment. B5/GraSP is not claimed as implemented. CI or
synthetic tests do not establish adaptive performance, calibrated uncertainty, or production
readiness.

## Environment

- Python 3.13
- `uv` for dependency resolution and environment management
- LangGraph 1.2.24
- LangChain 1.5.2
- `langchain-openai` 1.8.5 as the initial provider adapter used to test structured output
- `langgraph-checkpoint-postgres` 3.2.1
- PostgreSQL 16 for integration testing

Direct dependencies are pinned in `pyproject.toml`; `uv.lock` records the resolved transitive
dependency graph and artifact hashes.

## Setup

With Python 3.13 and `uv` installed:

```bash
uv sync --all-groups --locked
cp .env.example .env
```

The dependency lock is part of the repository workflow. CI checks it with `uv lock --check` and
installs with `uv sync --all-groups --locked`; dependency changes must update `uv.lock` in the same
change-set. The initial first-run bootstrap is historical; see
[`docs/LOCKFILE_BOOTSTRAP.md`](docs/LOCKFILE_BOOTSTRAP.md).

Run the domain and simulator regression tests:

```bash
uv run pytest tests/unit/domain tests/unit/simulator
```

Run all non-PostgreSQL tests:

```bash
uv run pytest -m "not integration"
```

Run the complete suite with PostgreSQL available and `POSTGRES_DSN` set:

```bash
uv run pytest
```

Ruff lint and formatting are intentionally deferred during M0–M6 implementation, per the project
workflow decision. They are not active CI stages because the current reported Ruff import findings are
code-quality cleanup, not Python compilation or runtime failures. After M6, run one repository-wide pass:

```bash
uv run ruff format .
uv run ruff check . --fix
uv run ruff check .
uv run ruff format --check .
```

Review the resulting diff, correct any unsafe or semantic changes manually, restore both Ruff stages in
GitHub Actions, and require a complete green run before freezing the source for book conversion.

## M0 — Framework proof-of-fit

M0 is accepted based on the user's confirmation that the complete GitHub Actions workflow is green.
Its proof suite covers:

1. LangGraph parent/subgraph composition using a deliberately narrow child-state contract.
2. Dynamic `interrupt()` and `Command(resume=...)` approval flow.
3. LangChain structured output parsed into a Pydantic model using a mocked OpenAI-compatible HTTP
   response (no API key or network call is needed).
4. PostgreSQL checkpointer persistence across a newly constructed saver and compiled graph.

The PostgreSQL test is marked `integration` and runs in GitHub Actions against a PostgreSQL service.
A new saver/graph instance in the same process proves adapter reconstruction and durable checkpoint
retrieval; it is not a substitute for a later forked-process restart test.

See [`docs/M0_VALIDATION_REPORT.md`](docs/M0_VALIDATION_REPORT.md) and
[`docs/M0_PROOF_OF_FIT.md`](docs/M0_PROOF_OF_FIT.md).

## M1 — Domain foundation and deterministic simulator

M1 adds typed domain entities and identifiers, `Money` and `Quantity`, immutable/versioned world
snapshots, cross-entity invariants, nine typed simulation commands, auditable effects, and a pure
deterministic transition engine. The scenario fixture mirrors the Java `ScenarioFixtures` values.

The current local validation is 35 passing domain/simulator tests plus Python compilation and AST
parsing. This is not yet a claim that the M1 GitHub Actions run has passed. See
[`docs/M1_DOMAIN_AND_SIMULATOR.md`](docs/M1_DOMAIN_AND_SIMULATOR.md),
[`docs/M1_TEST_COVERAGE_MAP.md`](docs/M1_TEST_COVERAGE_MAP.md), and
[`docs/M1_VALIDATION_REPORT.md`](docs/M1_VALIDATION_REPORT.md).

## M2 — CoALA memory, actions and planning

M2 adds separate working, episodic, semantic and procedural memory services; exact retrieval and
store-specific retention; capability- and resource-scoped action dispatch; typed internal memory
operations; immutable simulator observation and version-checked simulated grounding; and three
independent planning strategies (sequential CoT-style, bounded ToT-inspired search, and seeded
RAP-inspired MCTS). Planning returns replay-validated proposals and cannot execute or authorize its
own actions. The action ledger and all memory adapters are currently in-memory implementations.

See [`docs/M2_MEMORY_ACTIONS_PLANNING.md`](docs/M2_MEMORY_ACTIONS_PLANNING.md),
[`docs/M2_JAVA_TO_PYTHON_MAPPING.md`](docs/M2_JAVA_TO_PYTHON_MAPPING.md), and
[`docs/M2_VALIDATION_REPORT.md`](docs/M2_VALIDATION_REPORT.md).

## M3 — Fan & Lan mechanisms

M3 implements the operational B1, B2, B3, B4 and B6 services with the seven-field S/C/T/P/F/L/R
traceability contract. B1 adapts the exact M2 retrieval result and preserves task-scale expected utility;
B2 governs impasse recovery and separately approved/validated/activated reusable runbooks; B3 handles
bounded workspace admission, coalition proposals, broadcast and verified outcomes; B4 protects the
persistent objective across method changes; and B6 governs uncertainty and compute budgets using
reservation leases and fencing tokens. The B6 leases are currently in-memory; PostgreSQL durability is
M5. The Java evaluation-only B3 feedback-policy path is ported in M6 as a verified training/holdout gate; it does not activate policies.

B5/GraSP is not claimed as implemented. M6 adds an evaluation-only B3 feedback training/holdout gate
that requires independent evidence verifiers, disjoint experimental units and separate activation
review; it does not train from planner-only fixtures or activate a policy. The mechanism equations and
algorithms are engineering approximations where the documentation explicitly says so; tests do not
establish paper-exact reproduction or measured adaptive improvement.

See [`docs/M3_FAN_LAN_MECHANISMS.md`](docs/M3_FAN_LAN_MECHANISMS.md),
[`docs/M3_JAVA_TO_PYTHON_MAPPING.md`](docs/M3_JAVA_TO_PYTHON_MAPPING.md), and
[`docs/M3_VALIDATION_REPORT.md`](docs/M3_VALIDATION_REPORT.md).

## M4 — LangGraph runtime and LangChain integration

M4 adds the checkpoint-friendly cognitive-cycle state, LangGraph controller, bounded conditional routes,
restricted B2 child graph, and host-controlled clarification/evidence/human/approval interruptions. It
revalidates candidate authority immediately before execution, reconciles unknown outcomes through observation,
and retries only persisted-observation projection after a working-memory conflict. LangChain adapters provide
structured request classification and evidence-bounded reasoning; unknown classifications fail closed, and
model-generated evidence citations must match caller-supplied references. The graph uses an in-memory saver
for tests/examples unless a checkpointer is injected. The typed decision/lifecycle composition contract and
PostgreSQL application context are M6; a real host must supply concrete service bundles and trusted identity,
domain and authority adapters. Durable PostgreSQL checkpoint/memory/action/mechanism persistence is M5.

See [`docs/M4_LANGGRAPH_RUNTIME_AND_LANGCHAIN.md`](docs/M4_LANGGRAPH_RUNTIME_AND_LANGCHAIN.md),
[`docs/M4_JAVA_TO_PYTHON_MAPPING.md`](docs/M4_JAVA_TO_PYTHON_MAPPING.md), and
[`docs/M4_VALIDATION_REPORT.md`](docs/M4_VALIDATION_REPORT.md).

## M5 — PostgreSQL persistence and recovery

M5 adds a checksummed PostgreSQL migration runner and scope-bound repositories for all four CoALA memory
stores, planner sessions, the action-operation ledger, B1/B2/B3/B4/B6 records, B6 compute budgets and
fenced reservations, runtime approvals, external observations and execution artifacts. The action ledger
preserves `IN_PROGRESS` and `UNKNOWN_OUTCOME` across restart and never automatically replays them. B6
serializes reservations and uses owner/fencing tokens; work that may have started is conservatively charged
when its lease expires. The official LangGraph PostgreSQL checkpointer is exposed separately from application
repositories and simulated-world state.

Five ordered migrations use advisory-lock serialization, per-migration transactions and SHA-256 history
checksums. PostgreSQL integration tests cover repository reconstruction, CAS/scope/fingerprint rules,
concurrent action claims, budget capacity and a separate Python process reading persisted action outcomes.

**Local result:** 159 focused M1–M5 unit tests pass; Python compilation and AST parsing pass. Nine M5
PostgreSQL integration tests are authored, collected and marked for the PostgreSQL CI stage, but skipped
locally because no `POSTGRES_DSN` is available. The full framework-dependent test collection likewise
requires the locked LangGraph/LangChain packages in GitHub CI. See
[`docs/M5_POSTGRES_PERSISTENCE_AND_RECOVERY.md`](docs/M5_POSTGRES_PERSISTENCE_AND_RECOVERY.md),
[`docs/M5_JAVA_TO_PYTHON_MAPPING.md`](docs/M5_JAVA_TO_PYTHON_MAPPING.md), and
[`docs/M5_VALIDATION_REPORT.md`](docs/M5_VALIDATION_REPORT.md).

M5 does not claim PostgreSQL RLS, durable B3 workspace snapshots, live ERP/WMS integration, scheduled
backups or production disaster recovery. Standard PostgreSQL dump/restore is documented as an operator
runbook; see [`docs/M5_BACKUP_RESTORE.md`](docs/M5_BACKUP_RESTORE.md).

## M6 — Integrated application and evaluation

M6 adds typed decision/lifecycle service composition, a PostgreSQL-backed application context manager,
a full LangGraph REQ-09 simulated walkthrough, and the M8 25-scenario × 5-comparator planner-only
harness. The REQ-09 decision-side and host-authority responses are deterministic demo adapters; the
walkthrough does not claim live identity-provider authentication or live LLM policy decisions. It does
exercise the real graph, M1 simulator, M2 action dispatcher and memory services, lost-ack handling and
observation reconciliation. Its episode remains recorded/unverified. The M8 runner compares proposals
only and does not execute the 25 lifecycle failure scenarios or measure downstream fulfillment.

Local M1–M6 framework-independent validation: 181 passed. Three LangGraph integration tests are skipped
in this local environment because LangGraph is unavailable; PostgreSQL tests require the GitHub database
service. M6 is not accepted until the complete GitHub workflow is green and its artifact contains the
source-pinned REQ-09 evidence plus all four planner-evaluation files. See
[`docs/M6_APPLICATION_COMPOSITION_AND_REQ09.md`](docs/M6_APPLICATION_COMPOSITION_AND_REQ09.md),
[`docs/M6_EVALUATION_PROTOCOL_AND_RESULTS.md`](docs/M6_EVALUATION_PROTOCOL_AND_RESULTS.md),
[`docs/M6_JAVA_TO_PYTHON_MAPPING.md`](docs/M6_JAVA_TO_PYTHON_MAPPING.md), and
[`docs/M6_VALIDATION_REPORT.md`](docs/M6_VALIDATION_REPORT.md).

## Remaining implementation boundary

The typed composition contract does not provide a default production service bundle: a host must supply
concrete decision/lifecycle services and trusted identity/domain/authority adapters. The simulator remains
the only business-world implementation in this repository. A `SupplyChainSnapshot` is an immutable
simulation view, not a transactional database or authorization boundary. A `SimulationEffect` describes
a modeled transition; it is not evidence that an external operation occurred. The B3 training/holdout gate
is evaluation-only and cannot activate a policy itself. B5/GraSP remains outside implementation scope.

After M6 GitHub acceptance, one repository-wide Ruff lint/format cleanup is required. Restore both Ruff
CI stages and obtain a fresh green build before freezing the source revision and `uv.lock` for Python book
conversion.

## Source baseline

The mapping is based on the uploaded Java application archive and the authoritative LaTeX build
entry point. See [`docs/SOURCE_BASELINE.md`](docs/SOURCE_BASELINE.md) for archive checksums, counts,
and source limitations. The Java repository is a read-only reference and is not modified by this
project.
