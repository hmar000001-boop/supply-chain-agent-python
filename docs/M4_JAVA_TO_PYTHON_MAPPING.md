# M4 Java-to-Python source mapping

| Java reference | Python implementation | Porting decision |
|---|---|---|
| `runtime/cognitive/CognitiveCycleGraph.java` | `runtime/graph.py` | Ports the lifecycle controller, bounded routes, uncertainty refreshes, human interrupts, authorization, revalidation, execution and observation reconciliation. |
| `runtime/cognitive/CognitiveCycleState.java` | `runtime/state.py` | TypedDict checkpoint state with scalar IDs, versions, counters and compact events; no full records or domain snapshots. |
| `runtime/cognitive/CognitiveCycleOperations.java` | `runtime/contracts.py` | Framework-neutral operation port and typed result contracts. |
| `runtime/cognitive/CognitiveCycleOperations.B2...` / `B2ResolutionSubgraph.java` | `runtime/b2.py` | Separate child-state schema; parent objective and capability authority excluded. |
| `runtime/langchain4j/LangChain4jRequestInterpreter.java` | `runtime/langchain_interpreter.py` | Structured Pydantic classification; recognized labels map to a closed enum; unknown output maps to `UNKNOWN` and escalates. |
| `runtime/langchain4j/LangChain4jReasoningProvider.java` | `runtime/langchain_reasoning.py` | Structured Pydantic assessment, exact supplied-evidence citation validation, bounded outputs and no tool/dispatch authority. |
| `runtime/langchain4j/ReasoningModelResponse.java` | `StructuredReasoningResponse` | Pydantic DTO with extra fields forbidden and bounded lists/strings. |
| `runtime/cognitive/CognitiveCycleServiceOperations.java` | M6 composition target | Not implemented in M4. Java M6 source composes decision and lifecycle services; Python concrete composition is deferred until M5 persistence adapters and M6 application assembly. |
| `runtime/cognitive/decision/CognitiveCycleDecisionServices.java` | M6 composition target over M1–M3 | Python domain, memory, planner and mechanism primitives exist; production composition and artifact/repository adapters remain M6. |
| `runtime/cognitive/lifecycle/CognitiveCycleLifecycleServices.java` | M6 composition target over M1–M3/M5 | Python contracts and lifecycle mechanisms exist; identity, durable approval, dispatch, observation and repository wiring remain M5/M6. |
| `app/cognitive/CognitiveCycleApplicationGraph.java` | M6 application composition target | M4 builds/compiles the graph from an explicit operations adapter; concrete application builder is deferred. |

## Source fidelity notes

- LangGraph is the workflow controller; it does not implement CoALA, B1/B2/B3/B4/B6, or the planning algorithms.
- LangChain adapters return bounded proposals/classifications. They have no tools or authority.
- B2 reports findings and validated references only; the parent remains responsible for current-version validation and the intention objective.
- Human approval binds exact selected candidate and intention versions; the resume actor identity must come from a trusted host.
- A state-changing candidate cannot take the approval-free path.
- Unknown action outcomes are reconciled through observation rather than retried.
- Observation-memory conflict recovery does not re-dispatch an action.
- An outcome episode is recorded unverified; trusted experience requires separate verification.
- M4 does not claim durable memory, mechanism, budget or action-ledger persistence. Those remain M5.
