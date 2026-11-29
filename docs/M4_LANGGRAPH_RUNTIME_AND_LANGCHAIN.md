# M4 — LangGraph runtime and LangChain integration

## Responsibility split

M4 ports the Java cognitive-cycle controller into LangGraph Python. The graph is a controller:

- LangGraph owns checkpointed control state, node sequencing, bounded conditional routing, the B2 child graph, interruption, and resume.
- `CognitiveCycleOperations` is the host-service port. It delegates to the M1 domain/simulator, M2 CoALA memory/actions/planners, M3 mechanisms, authorization services, and repositories.
- `LangChainRequestInterpreter` implements the request-classification adapter.
- `LangChainReasoningProvider` implements the bounded structured-reasoning adapter.
- Domain truth, business feasibility, intention authority, authorization, approval validation, action dispatch, observations, and durable records remain outside the graph and model.

M4 intentionally does not implement the full `CognitiveCycleOperations` composition. The Java source also separates the graph's operations port from the concrete decision/lifecycle service composition. The Python concrete application composition is M6, after PostgreSQL adapters exist in M5.

## Checkpoint state

`CognitiveCycleState` is a `TypedDict` designed for JSON/msgpack-compatible checkpoint values. It stores identifiers, versions, bounded counters, small routing values, and a compact event list. It does not store full domain snapshots, documents, memory records, plan payloads, approval objects, credentials, or action receipts. Those remain in their owning services/repositories and are referenced by stable identifiers.

The graph accepts an injected checkpointer. `InMemorySaver` is the default for deterministic tests and local examples only. M5 supplies the PostgreSQL checkpointer and durable memory/action/mechanism repositories. A graph checkpoint is not CoALA memory and is not the authoritative simulated world.

## Cognitive-cycle routes

The graph covers the application lifecycle:

1. Initialize and classify the request.
2. Request bounded clarification when needed (at most 2 rounds); out-of-scope or unknown classifications fail closed to escalation.
3. Load the authoritative working-memory/intention context.
4. Assess uncertainty before retrieval, retrieve evidence under that current B6 assessment, and refresh uncertainty after retrieval.
5. Request additional host-supplied evidence when needed (at most 3 requests).
6. Prepare the B3 workspace, propose candidates using the independent M2 planner service, and evaluate candidates (at most 4 planning rounds).
7. Refresh B6 uncertainty after planning, then apply B4 intention governance.
8. Resolve a typed impasse through a restricted B2 child graph; parent authority remains outside the child.
9. Apply B6 meta-control, with bounded reconsideration/compute-downshift loops and human control interruption/resumption.
10. Prepare authorization. State-changing candidates cannot use `NO_APPROVAL_REQUIRED`.
11. Interrupt for human approval where required. The resume must supply a host-authenticated actor reference and response reference. The resolved approval must bind the exact approval ID, selected candidate, candidate set, intention ID/version, and authenticated approver.
12. Revalidate the plan and authority immediately before dispatch.
13. Execute once, then observe/reconcile. `UNKNOWN_OUTCOME` routes to observation; it never blindly retries dispatch.
14. Project the persisted observation into working memory. A version conflict reloads current context and retries only the stored-observation projection (maximum 3 attempts), never the external action.
15. Record the outcome episode as unverified. A separate verification process must promote experience into trusted retrieval.

The graph's explicit limits are 2 clarification rounds, 3 external-evidence requests, 4 planning rounds, 5 reconsideration/meta-control rounds, and 3 observation-to-working-memory retries.

## B2 child boundary

`B2ChildState` is a distinct `TypedDict`. The child receives execution/scope references, working-memory and intention versions, evidence/workspace references, planner/candidate references, the impasse reference, and the current uncertainty revision. It does not receive the parent objective fingerprint, planning-method authority, full request contents, capability grants, or action payloads.

The child opens and investigates the case, refreshes the same uncertainty series by exactly one version, and asks the host operation to validate the return against current parent versions. It reports references and disposition; it does not authorize actions or mutate the parent's objective.

## LangChain request interpretation

`LangChainRequestInterpreter` uses LangChain structured output with a Pydantic DTO. It receives the original request, clarification context, and clarification round as JSON-encoded untrusted message content. It maps only `READY`, `NEEDS_CLARIFICATION`, `OUT_OF_SCOPE`, and `UNKNOWN` into the application enum. Unknown labels fail closed; the model has no tools and no authority.

## LangChain reasoning

`LangChainReasoningProvider` implements the M2 `ReasoningProvider` contract using structured output. It returns summary, evidence-backed findings, hypotheses, assumptions, information gaps, confidence, and a concise rationale. Every citation key is checked against the exact evidence references supplied by the caller. Unsupported citations, findings without evidence citations, malformed claims, and output-limit violations are rejected. The adapter has no tools and cannot authorize or dispatch actions.

## Interrupt/resume behavior

The graph uses `interrupt()` for clarification, external evidence, human control, and approval. Resume must use the same `thread_id` and `Command(resume=...)`. Resume payloads are references and user-provided data only; host operations must resolve/authenticate the actor and response. Because LangGraph restarts the interrupted node from its beginning on resume, no mutation may occur before the interrupt call in those nodes. The M4 graph tests exercise each of these interrupt classes, plus B2 resolved-return routing and B4 method-change session invalidation.

## Persistence boundary

M4's default in-memory saver is for tests only. M5 adds the PostgreSQL checkpointer and durable stores. The design deliberately separates:

- graph checkpoint state;
- CoALA working/episodic/semantic/procedural memory;
- B1/B2/B3/B4/B6 mechanism records and budgets;
- action/idempotency ledger and approval audit;
- authoritative simulator state and observations.

A checkpoint restore alone does not prove these separate stores or simulated/external effects have been restored consistently.

## Acceptance boundary

M4 is ready for GitHub CI validation. Its focused graph and adapter tests are authored but cannot be executed in this authoring environment because LangGraph and LangChain packages are not installed and the package index is unreachable. The combined framework-independent M1–M3 regression suite passes locally. M4 acceptance requires the full existing GitHub Actions workflow to pass, including real LangGraph tests, LangChain tests, PostgreSQL checkpoint proof, Ruff lint, and Ruff formatting.
