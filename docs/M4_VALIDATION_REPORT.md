# M4 validation report

**Status:** M4 implementation prepared; GitHub Actions validation pending.

## Implemented scope

- LangGraph cognitive-cycle controller with bounded conditional routing.
- Separate B2 child graph and restricted typed child state.
- Host-controlled clarification, evidence, human-control and approval interrupts.
- Exact approval binding and authenticated approver matching.
- Pre-dispatch plan/authority revalidation.
- Unknown-outcome observation/reconciliation and no-blind-retry behavior.
- Observation-to-working-memory optimistic conflict reload/retry without action re-execution.
- LangChain Pydantic structured request interpreter and reasoning provider.
- Framework-neutral `CognitiveCycleOperations` port and typed contracts.

## Local verification completed

- Combined M1+M2+M3 regression suite: **145 passed**.
- M4 framework-neutral `CycleContext` contract tests: **5 passed**.
- Combined locally executable suite: **150 passed** (145 M1–M3 + 5 M4 contract tests).
- LangChain adapter logic tests: **12 passed under minimal `langchain_core` compatibility stubs**. These exercise the adapter's JSON payload construction, DTO validation, closed classification mapping, citation allowlist and output bounds; they do not prove compatibility with the real installed LangChain runtime.
- Python compilation and AST parsing: **91 source/test Python files passed**, with no syntax errors.
- Static graph declaration check using an isolated StateGraph API stub: 28 nodes, 14 direct edges, 15 conditional routes; every referenced node is declared.
- `CognitiveCycleOperations` protocol/reference audit: all graph operations have matching protocol methods.

## Not executed locally

LangGraph, `langchain-core`, the LangChain OpenAI integration and Ruff are not installed in this authoring environment. Package-index DNS is unavailable. The 12 LangChain adapter logic cases ran against minimal compatibility stubs, but were not run against the real `langchain-core` / `langchain-openai` packages. The 14 graph integration tests were authored but not executed because the real LangGraph runtime is unavailable. Actual framework API integration, dynamic interrupt/resume behavior, Ruff lint/format, and complete PostgreSQL-backed CI must be validated by GitHub Actions.

The local test result is **not** a green M4 integration test result and is not a substitute for CI.

## Test coverage added

- Graph read-only completion and bounded routing.
- Approval interrupt/resume, denied approval and authenticated actor mismatch.
- State-changing approval-bypass rejection.
- Unknown external outcome observation without dispatch retry.
- Observation working-memory conflict recovery without re-dispatch.
- B2 child-state restriction, resolved child return and parent-context reload.
- Host clarification, external-evidence and human-control interrupt/resume paths.
- B4 method change discards the old planner session while preserving the objective fingerprint.
- B6 planner budget downshift and re-entry through planning.
- Request classification mapping for READY, NEEDS_CLARIFICATION, OUT_OF_SCOPE and unknown labels.
- Structured reasoning output, exact evidence citation allowlist, finding/citation relationship, confidence normalization and caller output bounds.

The graph test module currently contains **14 integration test cases**. They are authored but were not executable locally because the real LangGraph package is unavailable. The 12 adapter tests were executed with compatibility stubs; their real LangChain integration remains a GitHub CI gate.

## Scope not claimed

- No concrete full `CognitiveCycleOperations` composition yet; this is M6 application wiring.
- No PostgreSQL persistence for CoALA memory, mechanism state, budget/leases, approvals or action ledgers; this is M5.
- Default graph checkpointer is in-memory and is for test/demo use only.
- No real ERP/WMS, supplier, carrier or external dispatch integration.
- No production deployment or research replication claim.

## Acceptance gate

M4 is accepted only when the complete GitHub Actions workflow passes on the combined repository: M0 framework/PostgreSQL tests, M1–M3 regressions, M4 LangGraph route/interrupt tests, M4 LangChain adapter tests, Ruff lint, Ruff format and PostgreSQL checkpointer integration.
