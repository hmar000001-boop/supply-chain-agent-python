# ADR-0001: Separate LangGraph orchestration from domain and mechanism policy

- **Status:** accepted for M0 proof-of-fit
- **Date:** 2026-11-27

## Context

The Java implementation uses LangGraph4j for cognitive-cycle routing and LangChain4j for model-facing
adapters. CoALA memory, Fan & Lan mechanisms, planner algorithms, domain invariants and execution
authority are implemented in independently testable services. The Python edition must retain this
separation rather than replace the explicit design with one opaque framework agent.

## Decision

Use LangGraph `StateGraph` as the outer workflow orchestrator. Graph nodes call typed application
ports. Put LangChain chat models behind narrow request-classification and bounded-reasoning adapters.
Keep domain, memory, actions, mechanisms and planning independent from LangGraph/LangChain imports.

## Consequences

- Graph state contains small execution references and routing data, not full CoALA memory.
- Planning algorithms remain unit-testable without a graph runtime or provider.
- Model outputs are validated and interpreted by application services.
- Framework APIs can be replaced without rewriting the domain and mechanism layers.
- Graph tests establish orchestration behavior, not paper-level mechanism validity.
