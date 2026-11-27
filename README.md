# Supply-Chain Agent — Python

A Python reference implementation of a simulated supply-chain agentic application informed by
CoALA and Fan & Lan. It is the Python counterpart to the existing Java 21 application, using
LangGraph and LangChain Python while preserving the application's important behavioral and
architectural boundaries.

**Status:** M0 foundation prepared; user-reported CI has progressed past lock validation and Ruff lint. The latest run reports one formatting difference in `tests/unit/test_langgraph_proof_of_fit.py`; a behavior-neutral source correction is prepared. Complete M0 validation remains pending.
This repository is not yet the complete application described by the Java edition.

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

Versions are pinned in `pyproject.toml`; `uv.lock` is the resolved transitive dependency lock.

## Setup

The source archive does not fabricate a dependency lock. Generate the real lock with a working
package-index connection, review it, and commit `uv.lock` before treating the repository as fully
reproducible. On the first GitHub Actions run only, CI bootstraps a temporary lock and uploads it as
the `uv-lock-bootstrap-*` artifact so it can be added to the repository. Once `uv.lock` is committed,
CI switches to strict `uv lock --check` validation and never silently regenerates it.

```bash
uv lock
uv sync --all-groups --locked
cp .env.example .env
```

See [`docs/LOCKFILE_BOOTSTRAP.md`](docs/LOCKFILE_BOOTSTRAP.md) for the first-run artifact procedure.

Run the proof-of-fit tests that do not require PostgreSQL:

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

## M0 proof-of-fit

The M0 suite validates four framework boundaries using deterministic test data:

1. LangGraph parent/subgraph composition using a deliberately narrow child-state contract.
2. Dynamic `interrupt()` and `Command(resume=...)` approval flow.
3. LangChain structured output parsed into a Pydantic model using a mocked OpenAI-compatible HTTP
   response (no API key or network call is needed).
4. PostgreSQL checkpointer persistence across a newly constructed saver and compiled graph.

The PostgreSQL test is marked `integration` and is run by GitHub Actions against a PostgreSQL
service. A new saver/graph instance in the same process proves adapter reconstruction and durable
checkpoint retrieval; it is not a substitute for a later forked-process restart test.

## Architecture map

See [`docs/M0_JAVA_TO_PYTHON_BEHAVIOR_MAP.md`](docs/M0_JAVA_TO_PYTHON_BEHAVIOR_MAP.md),
[`docs/M0_PROOF_OF_FIT.md`](docs/M0_PROOF_OF_FIT.md), and the decisions in
[`docs/decisions/`](docs/decisions/).

## Current implementation boundary

Only the framework proof-of-fit and package skeleton are present in M0. Domain models, simulator,
memory services, mechanisms, planners, the application graph, PostgreSQL domain repositories, and
evaluation runners are developed in later milestones. Do not infer their existence from the
package directory names.

## Source baseline

The mapping is based on the uploaded Java application archive and the authoritative LaTeX build
entry point. See [`docs/SOURCE_BASELINE.md`](docs/SOURCE_BASELINE.md) for archive checksums,
counts, and source limitations. The Java repository is a read-only reference and is not modified
by this project.
