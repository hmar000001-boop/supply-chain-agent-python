# M6 — Application composition and REQ-09 walkthrough

## 1. Purpose and boundary

M6 adds the graph-facing application composition contract, a deterministic executable REQ-09
walkthrough, and CI evidence output. It does not add live ERP/WMS, supplier, carrier, or human
identity-provider integrations. The application remains a simulated engineering reference.

The implementation follows the Java M6 decision/lifecycle split:

- `CognitiveCycleDecisionServices` owns evidence retrieval, workspace admission, planning proposal,
  and candidate evaluation.
- `CognitiveCycleLifecycleServices` owns interpretation, CoALA memory lifecycle, B2/B4/B6
  governance, authority/approval, action dispatch, observations, and episode recording.
- `CognitiveCycleServiceOperations` adapts those two bundles to the existing LangGraph operation
  contract. It rejects a mismatched decision-service instance or a split resource-budget guard.
- `FullApplicationServices` is the required composition input.
- `open_postgres_cognitive_cycle_application()` opens scope-bound M5 repositories and a PostgreSQL
  LangGraph checkpointer for the full invoke/resume lifetime, then calls an explicit host-supplied
  service factory.

The factory is intentionally mandatory. The persistence layer does not invent a business-domain
adapter, an authenticated principal, a human approver, or authorization policy. A real host must
construct these services from its domain and identity/authority ports. Both decision and lifecycle
bundles must share the same durable B6 budget guard instance.

## 2. State and authority boundaries

The graph remains an orchestration controller. Its checkpoint state carries typed references,
identifiers, versions, dispositions, and routing scalars. Repositories retain full memory and
mechanism records; the action ledger retains idempotency and receipts; B6 owns resource reservations;
the simulator owns its current modeled world.

A graph checkpoint is not CoALA memory. A planner candidate is not an action authorization. A
simulator effect is not an external-world effect. An approval response is trusted only after the host
has authenticated the actor and verified the exact candidate set, candidate, execution, and intention
version. The graph revalidates before dispatch. An `UNKNOWN_OUTCOME` is resolved by an independent
observation and must never cause blind redispatch.

## 3. REQ-09 scenario

The executable scenario is a deterministic simulated reservation for five fulfillment units against
the reference inventory lot and customer order.

1. Build the initial immutable simulator snapshot at world version 0.
2. Invoke the LangGraph cognitive cycle. The graph reaches the explicit approval interrupt.
3. Assert no action dispatch and no world mutation occurred before approval.
4. Resume using the exact demonstration approval response and synthetic authenticated-actor
   reference. This demonstrates the binding contract; it is not a real identity-provider check.
5. Revalidate the selected candidate, candidate-set, approval, intention version, and simulator
   version before dispatch.
6. Dispatch one typed `ReserveInventory` command through the real M2 `ActionDispatcher`, scoped
   capability grant, idempotency ledger, and M1 simulator handler.
7. The simulator applies the effect and the ledger records its receipt. The demonstration then drops
   the successful acknowledgement and presents `UNKNOWN_OUTCOME` to the graph.
8. The graph observes the authoritative simulator snapshot. It confirms exactly one active
   five-unit reservation and does not dispatch again.
9. The observation is projected to working memory. An outcome episode is recorded with receipt and
   observation evidence, but remains `RECORDED`/unverified pending an independent reviewer.

The in-memory demo runs through the real LangGraph graph and M1/M2 action, simulator, working-memory,
and episodic-memory implementations. Its decision-side service bundle is deterministic and returns
fixed, typed demonstration outputs for interpretation/retrieval/workspace/planning. Its approval and
principal are also deterministic demonstration values. It therefore verifies the graph lifecycle and
effect boundary, not a live model-driven decision policy or real host authentication.

A separate integration test injects the PostgreSQL LangGraph checkpointer into the same walkthrough.
The simulated world, demo action ledger, and demo CoALA repositories remain in-memory for that
specific test. M5 separately tests durable repository/action recovery. This test is not evidence that
the entire simulator world is persisted in PostgreSQL.

## 4. Machine-readable evidence

The CI command writes `build/req09-full-graph.json`. The artifact is versioned as
`req09-full-graph-evidence-v1` and records:

- CI source revision;
- scenario and execution mode;
- simulated-only effect boundary and zero model calls;
- candidate, candidate-set, intention, approval, approver, action and idempotency references;
- operation and result references;
- approval-before-effect, dispatch/effect counts, observation disposition and episode trust state;
- graph events and an explicit evidence-limit statement.

The writer rejects incomplete results, a self-promoted trusted episode, or a blank source revision.
The CI upload bundles this file with the M8 planner evaluation artifacts.

## 5. Scope exclusions

This walkthrough does not establish:

- live ERP/WMS, supplier, carrier, or payment integration;
- production human authentication or authorization;
- production deployment, availability, throughput, or reliability;
- empirical downstream fulfillment or cost improvement;
- general action idempotency beyond the tested deterministic adapter and M5 ledger contracts;
- independent review/verification of the resulting episode.

Those claims require separate host integrations and measured evidence.
