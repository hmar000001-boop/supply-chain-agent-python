# Supply-Chain Agent — Python

A Python reference implementation of a simulated supply-chain agentic application informed by
CoALA and Fan & Lan. It is the Python counterpart to the existing Java 21 application, using
LangGraph and LangChain Python while preserving the application's important behavioral and
architectural boundaries.

**Status:** M0 (framework foundation) accepted after the user confirmed that GitHub Actions CI is
green on 2026-11-27. M1 (domain foundation and deterministic simulator) is implemented in this
change-set; its 35 focused domain/simulator tests pass locally. M1 remains pending the repository's
GitHub Actions run. The complete application is not yet implemented.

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

Run static checks:

```bash
uv run ruff check .
uv run ruff format --check .
```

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

## Remaining implementation boundary

M1 does not implement CoALA memory services, planning strategies, Fan & Lan mechanism services,
LangGraph application nodes, domain PostgreSQL repositories, or evaluation runners. These are
later milestones. A `SupplyChainSnapshot` is an immutable simulation view, not a transactional
database or authorization boundary. A `SimulationEffect` describes a modeled transition; it is
not evidence that an external operation occurred.

## Source baseline

The mapping is based on the uploaded Java application archive and the authoritative LaTeX build
entry point. See [`docs/SOURCE_BASELINE.md`](docs/SOURCE_BASELINE.md) for archive checksums, counts,
and source limitations. The Java repository is a read-only reference and is not modified by this
project.
