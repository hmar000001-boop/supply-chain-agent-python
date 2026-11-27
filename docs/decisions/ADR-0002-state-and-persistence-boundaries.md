# ADR-0002: Keep graph checkpoints separate from authoritative application state

- **Status:** accepted for M0 proof-of-fit
- **Date:** 2026-11-27

## Context

The Java project distinguishes graph checkpoints from CoALA memory, B2/B4/B6 mechanism records,
resource/action ledgers and the simulator's authoritative world. LangGraph's PostgreSQL checkpointer
persists a resumable graph thread; that does not make it a domain system of record.

## Decision

Use `langgraph-checkpoint-postgres` only for graph execution checkpoints. Build explicit PostgreSQL
repositories for CoALA memory, mechanism state, business ledgers and simulator persistence in M5.
The graph state carries typed identifiers and versions, then reloads authoritative records through
services before decisions and state-changing effects.

## Consequences

- Checkpoint deletion/expiry cannot silently delete CoALA memory or business records.
- Memory retention and graph-thread retention have separate policies.
- Resume must validate current domain state, approvals, leases and external outcomes.
- PostgreSQL repositories need their own transaction, concurrency and restart tests.
