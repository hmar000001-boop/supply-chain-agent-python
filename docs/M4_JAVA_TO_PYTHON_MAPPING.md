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
| `runtime/cognitive/CognitiveCycleServiceOperations.java` | `application.composition.CognitiveCycleServiceOperations` (M6) | M6 now delegates the graph port through typed decision/lifecycle bundles and requires the same decision-service and budget-guard instances. |
| `runtime/cognitive/decision/CognitiveCycleDecisionServices.java` | `application.composition.CognitiveCycleDecisionServices` (M6) | Typed decision-service protocol for retrieval, workspace admission, planning and candidate evaluation; the host supplies its concrete service implementation. |
| `runtime/cognitive/lifecycle/CognitiveCycleLifecycleServices.java` | `application.composition.CognitiveCycleLifecycleServices` (M6) | Typed lifecycle protocol; M5 supplies durable repositories, while trusted host identity/domain/authority adapters remain host responsibilities. |
| `app/cognitive/CognitiveCycleApplicationGraph.java` | `application.composition.open_postgres_cognitive_cycle_application` (M6) | Opens scoped M5 repositories and PostgreSQL checkpointer, then compiles the graph from an explicit host service factory. |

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


## M6 follow-up

The M6 composition contract and PostgreSQL application context are now implemented. They deliberately do
not provide default production decision services or authenticate human actors; the host must supply those
trusted adapters. The deterministic REQ-09 sample and its limits are documented in
`M6_APPLICATION_COMPOSITION_AND_REQ09.md`.
