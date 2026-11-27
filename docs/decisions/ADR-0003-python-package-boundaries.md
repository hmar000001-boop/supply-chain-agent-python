# ADR-0003: Use one Python distribution with explicit architectural packages

- **Status:** accepted for M0
- **Date:** 2026-11-27

## Context

The reference has 11 Maven modules and 674 Java source/test files. Reproducing Maven-style packaging
in Python would add distribution and dependency-management overhead before it provides value.

## Decision

Start with one installable Python distribution under `src/supply_chain_agent/`, with explicit packages
for contracts, domain, memory, actions, mechanisms, planning, simulator, runtime, persistence,
application and evaluation. Use protocols and type-checked boundaries to preserve module ownership.

## Consequences

- One lockfile and one CI build manage the initial implementation.
- Package import boundaries are testable without multiple local distributions.
- Responsibilities remain separately testable and can be split later if a demonstrated need arises.
- Python file count is not an equivalence or quality target.
