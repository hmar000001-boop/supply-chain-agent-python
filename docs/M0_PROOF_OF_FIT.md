# M0 — Framework proof-of-fit

## 1. Decision under test

Use LangGraph as the explicit cognitive-cycle orchestrator and LangChain as the model-facing
interface. Keep planners, CoALA memory, Fan & Lan mechanisms and supply-chain domain services
independent from both frameworks.

## 2. Version baseline selected on 2026-11-27

| Package | Selected version | Why |
|---|---:|---|
| Python | 3.13 | Supported by all selected runtime packages and available in the working environment. |
| `langgraph` | 1.2.24 | Current stable PyPI release observed 2026-11-27; package metadata includes Python 3.13 support. |
| `langchain` | 1.5.2 | Current stable PyPI release observed 2026-11-27. |
| `langchain-openai` | 1.8.5 | Provider adapter used only to exercise structured-output behavior with a mocked HTTP response. |
| `langgraph-checkpoint-postgres` | 3.2.1 | Current stable PostgreSQL checkpointer observed 2026-11-27. |
| `pydantic` | 2.13.5 | Typed validation schema used at the model-facing boundary. |

The versions above are direct dependency pins, not a complete dependency lock. A generated and
committed `uv.lock` is still required before M0 can be accepted as reproducible.

## 3. Proof cases

### POF-01 — B2 subgraph contract

A parent graph maps only a narrow set of identifiers and versioned references into a child graph.
The child schema has no field for the parent objective fingerprint or capability scope. The child
returns an investigation status and reference only; the parent decides whether the result is still
returnable by comparing the parent version captured at impasse with the version at return. The test
checks that an unchanged parent version can receive a returnable result, a changed parent version
yields a stale-parent disposition, and the parent's objective and capability references remain
unchanged.

This proves framework composition and the shape of the boundary. It is not the completed B2
mechanism or an authoritative PostgreSQL parent-version check.

### POF-02 — Approval interrupt and resume

A node calls `interrupt()` with a JSON-serializable approval request. The graph pauses under a
stable `thread_id`; no dispatch is reachable before approval. Re-invoking with
`Command(resume={"approved": True})` resumes the node and routes to a separate dispatch node.
The test asserts one modeled effect after approval and no effect after rejection.

This is a framework proof. The complete application must additionally use authorization,
operation idempotency, a durable action ledger, current-world revalidation and reconciliation.

### POF-03 — LangChain structured output

A `ChatOpenAI` model is configured with `with_structured_output(PydanticModel, method="json_schema")`.
An `httpx.MockTransport` returns an OpenAI-compatible response, so the test exercises request
serialization, schema mode and Pydantic parsing without credentials, external traffic or model
variability.

This confirms the chosen LangChain integration path, not that every provider supports the same
structured-output options. The core adapter must check provider capabilities and validate returned
values independently.

### POF-04 — PostgreSQL checkpointer reconstruction

With PostgreSQL available, the test creates a `PostgresSaver`, calls `.setup()`, invokes the approval
graph until it interrupts, closes the saver, then constructs a new saver and graph and resumes the
same `thread_id`. The test asserts that the checkpoint is recovered and the modeled effect occurs
once after approval.

The test uses a new saver/compiled graph in the same process. M5 must add a fresh-process restart
probe and broader application-state recovery tests.

## 4. Important LangGraph operational rule

`interrupt()` suspends the node and saves graph state through the checkpointer. Resumption passes
`Command(resume=...)` back as the return value from `interrupt()`. A `thread_id` identifies the
checkpointed execution. The node is re-run from its beginning on resume, so work performed before
`interrupt()` may be repeated. The application must keep pre-interrupt work idempotent and perform
state-changing effects only after approval and fresh domain revalidation.

## 5. PostgreSQL checkpoint security and setup

The PostgreSQL integration uses the supported `PostgresSaver.from_conn_string(...)` context manager
and calls `.setup()` before first use. The CI environment sets `LANGGRAPH_STRICT_MSGPACK=true` to
restrict checkpoint deserialization. If a future adapter constructs a Psycopg connection manually,
it must use `autocommit=True` and `row_factory=dict_row` as required by the checkpointer's usage
notes.

## 6. Local validation status (2026-11-27)

| Check | Result | Evidence / limitation |
|---|---|---|
| Python syntax compilation | PASS | `python -m compileall -q src tests` |
| `pyproject.toml` parsing | PASS | Parsed with Python `tomllib`; Python requirement and direct dependency list verified |
| LangGraph/LangChain proof tests | BLOCKED | Pytest collection cannot import `langgraph` or `langchain_openai`; dependencies are absent |
| PostgreSQL checkpoint test | BLOCKED | No PostgreSQL service, Docker CLI or Psycopg/LangGraph packages are available locally |
| Ruff lint/format | BLOCKED | Ruff is not installed; package-index DNS is unavailable |
| Dependency lock | BLOCKED | `uv lock --offline` confirms required packages are not cached; online package-index resolution also failed due DNS |
| GitHub Actions | NOT RUN | No remote GitHub repository or Actions run exists for this local scaffold |

The pytest command was attempted and stopped during test collection with missing-dependency import
errors. This is not evidence that the proof tests themselves pass or fail. No framework, database,
lint, format or CI result is claimed PASS.

**M0 is prepared but NOT ACCEPTED.** Generate and commit `uv.lock` with package-index access, then
run the complete local/CI checks. In particular, the PostgreSQL proof must pass on PostgreSQL 16
before proceeding to M1.

## 7. Official references checked

- LangGraph PyPI: <https://pypi.org/project/langgraph/> (1.2.24; Python >=3.10 and Python 3.13 classifier).
- LangChain PyPI: <https://pypi.org/project/langchain/> (1.5.2).
- LangChain OpenAI PyPI: <https://pypi.org/project/langchain-openai/> (1.8.5; Python >=3.11).
- LangGraph PostgreSQL checkpointer PyPI: <https://pypi.org/project/langgraph-checkpoint-postgres/> (3.2.1).
- LangGraph interrupts: <https://docs.langchain.com/oss/python/langgraph/interrupts>.
- LangGraph subgraphs: <https://docs.langchain.com/oss/python/langgraph/use-subgraphs>.
- LangChain models and structured output: <https://docs.langchain.com/oss/python/langchain/models>.
- PostgreSQL checkpointer setup/security: <https://github.com/langchain-ai/langgraph/tree/main/libs/checkpoint-postgres>.
