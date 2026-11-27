# M0 — Java-to-Python architecture and behavioral map

## 1. Porting rule

The Python project is a second implementation of the same educational supply-chain application.
It is not a syntax translation and does not need to reproduce Java classes or Maven module counts.
The accepted unit of equivalence is observable behavior plus the architectural contract: domain
invariants, typed state transitions, authority boundaries, persistence semantics, failure behavior,
mechanism lifecycle, and reproducible evaluation evidence.

Where Python can express the same responsibility with fewer modules or types, consolidation is
allowed only when it does not hide a contract, lifecycle, ownership boundary or test seam.

## 2. Java module to Python package map

| Java module | Proposed Python package | Responsibility to preserve | Porting note |
|---|---|---|---|
| `supply-chain-agent-domain` | `domain` | Supply-chain facts, value objects, constraints, feasibility and state-transition rules | Use typed immutable dataclasses and explicit validation; use `Decimal` for money. |
| `supply-chain-agent-memory` | `memory` | Working, episodic, semantic and procedural memory, retrieval, scope, provenance and lifecycle | Four memories remain distinct from graph state and each other. |
| `supply-chain-agent-actions` | `actions` | Internal retrieval/reasoning/learning and external perception/grounding, action catalogue, authorization and dispatch ports | Do not give model adapters operational authority. |
| `supply-chain-agent-mechanisms` | `mechanisms` | Independent B1, B2, B3, B4 and B6 services, state and traceability | Keep per-mechanism contracts and tests; do not bury them in LangGraph nodes. |
| `supply-chain-agent-core` | `contracts` | Shared request/interpretation and cross-package contracts | Python `Protocol`, enums and shared typed values are suitable. |
| `supply-chain-agent-simulator` | `simulator` | Deterministic external-world state, commands, transitions and scenario fixtures | The simulated world remains authoritative for modeled external outcomes. |
| `supply-chain-agent-planning` | `planning` | Sequential CoT-style, bounded ToT-inspired and domain-grounded RAP-inspired MCTS strategies | The planner algorithms stay framework-independent and separately testable. |
| `supply-chain-agent-runtime` | `runtime` | Cognitive-cycle control, B2 subgraph invocation, LangChain adapters and service orchestration | LangGraph owns control flow; runtime services own policy. |
| `supply-chain-agent-infrastructure-postgres` | `persistence` | PostgreSQL repositories, migration lifecycle, transaction boundaries, ledgers, leases and graph checkpointer adapter | Keep domain persistence separate from graph checkpoint tables. |
| `supply-chain-agent-app` | `application` | Composition root, application host, configuration and CLI/demo entry points | The composition root wires ports and adapters; it does not become a policy engine. |
| `supply-chain-agent-evaluation` | `evaluation` | Deterministic scenarios, comparisons, ablations, evidence validation, run provenance and reproducible artifacts | Preserve negative/neutral results and evidence limitations. |

The initial repository uses a single Python distribution with these explicit packages. A package may
later be split into distributions only if dependency isolation or public reuse justifies the extra
operational overhead.

## 3. Theoretical and implementation layers

The port retains four distinct layers:

1. **CoALA architecture:** memory, internal/external actions and the decision procedure.
2. **Fan & Lan mechanisms:** B1, B2, B3, B4 and B6. B5/GraSP remains outside implemented scope.
3. **Planning algorithms:** sequential CoT-style planning, bounded ToT-inspired search and
   domain-grounded RAP-inspired MCTS.
4. **Python runtime libraries:** LangGraph for graph orchestration and LangChain for model-facing
   interfaces and structured model responses.

LangGraph does not implement CoALA, B1/B2/B3/B4/B6, CoT, ToT or RAP. LangChain does not own the
business truth or action authority. The domain and service layer must decide feasibility, enforce
invariants, authorize actions, and reconcile modeled external effects.

## 4. Non-negotiable behavioral contracts

### 4.1 CoALA memory

- Working memory remains active, scoped and versioned.
- Episodic memory records experience with provenance and review state; an episode is not
  automatically verified truth or a trained policy.
- Semantic memory preserves source, validity/knowledge time and admission lifecycle.
- Procedural memory preserves governed immutable procedure versions and explicit promotion.
- Cross-store retrieval, B1 ranking and B3 workspace admission are distinct steps.
- Graph checkpoints store resumable execution state; they are not the four CoALA memory stores.

### 4.2 Actions and authority

- Internal retrieval, reasoning and learning actions remain distinct from external observation and
  grounding actions.
- Model output is a proposal/assessment, not a business fact, permission, plan approval or action.
- Capability authorization, human approval, plan revalidation, dispatch and reconciliation remain
  explicit boundaries.
- Unknown external outcomes must be reconciled; they must not be blindly replayed.
- Side effects are guarded by idempotency/deduplication and authoritative ledgers, not by graph
  checkpoint state alone.

### 4.3 Planning

- Planning strategies have one shared domain-facing contract but independent implementations.
- Hard domain constraints are not converted into soft model preferences.
- A plan candidate is not execution authority.
- The graph selects and routes planner calls; the planner algorithms remain independently testable.

### 4.4 Fan & Lan mechanisms

| Mechanism | Behavior that needs to survive | Important boundary |
|---|---|---|
| B1 | Candidate generation, activation, cognitive retrieval latency, expected downstream utility, maintenance/cost, top-k selection, access and verified-use feedback | Provider-supplied task-scale `expectedDownstreamUtility` must not be overwritten by a normalized `[0,1]` outcome statistic. The normalized statistic is separately persisted. Adaptive benefit is not claimed without valid corpus/holdout evidence. |
| B2 | Typed impasse, versioned parent snapshot, bounded child investigation, child-step receipts/fencing, parent-return validation, typed disposition and recovery-procedure governance | Child state receives only the references needed for the investigation; it does not receive or replace the parent's objective or capability authority. |
| B3 | Workspace candidate preparation, mandatory-aware admission, budget/capacity competition, coalition treatment, broadcast, consumer receipts and verified downstream outcomes | A receipt is not a positive outcome. Experimental feedback must remain gated by evidence and approval. |
| B4 | Durable intention, objective fingerprint, versioned method binding, reconsideration and guarded delegation | A method change must not change the committed objective. Approval for an older intention version cannot authorize a newer one. |
| B6 | Execution/scope-bound uncertainty, resource vector, governor decision, budget reservation, lease/fencing and enforcement | Planner downshift is not an increase in execution-wide authority; uncertainty is not called calibrated without evidence. |

The seven-field mechanism traceability vocabulary remains explicit in the Python source and book:
**S** (state substrate), **C** (control locus), **T** (transition trigger), **P** (persistence boundary),
**F** (failure semantics), **L** (learning operator), and **R** (resource/governance policy).

B5/GraSP is a closed-candidate boundary, not an implementation milestone.

## 5. Runtime mapping: Java frameworks to Python frameworks

| Java edition | Python edition | Ownership rule |
|---|---|---|
| LangGraph4j `StateGraph` / compiled graph | LangGraph `StateGraph` / compiled graph | Graph nodes coordinate typed service calls and transitions only. |
| LangGraph4j B2 child graph | LangGraph compiled subgraph | Map a deliberately restricted child input/output contract; parent authority stays in parent services. |
| LangGraph4j interrupt/checkpoint saver | `interrupt()` / `Command(resume=...)` / checkpointer | An interrupt must have a checkpointer and stable `thread_id`; resume must revalidate external facts before mutation. |
| LangGraph4j PostgreSQL saver | `langgraph-checkpoint-postgres` | Checkpoints are execution cursor/state, not CoALA memory or business system-of-record. |
| LangChain4j `ChatModel` / AI Services | LangChain chat-model interface / provider integration / `with_structured_output` | Provider adapter produces typed request classification or bounded reasoning; independent domain validation follows. |

Python LangGraph interrupt semantics require special care: a node is re-executed from its beginning when
resumed. Side effects before `interrupt()` must therefore be idempotent or moved after the interrupt;
external facts must be reloaded/revalidated before a state-changing operation. The proof-of-fit test
keeps dispatch in a later node after approval.

For subgraphs, LangGraph distinguishes passing a compiled subgraph directly as a node when parent and
child share state keys from invoking it inside a wrapper when the schemas differ. The B2 mapping uses
the wrapper pattern because the child must receive a restricted, explicit projection of parent context.

## 6. Evaluation and evidence

The Java evaluation module is not disposable test scaffolding. Its responsibilities include:

- deterministic scenario registration and replay;
- planner and mechanism comparisons;
- B1/B3 ablation and downstream outcome feedback evidence;
- explicit training/holdout separation and activation guardrails;
- run provenance, checksums and evidence conclusions;
- CI integration and reproducibility checks.

The Python implementation must port the useful protocols and preserve the evidence limitations. Do
not report synthetic wiring tests as empirical mechanism benefit. Do not activate learned feedback
or report calibrated uncertainty without an eligible verified corpus and independent validation.

## 7. Mapping to the active Java book

Only `Tex/part3/` in the supplied book archive is authoritative for the combined build. Its chapters
map to the eventual Python edition as follows:

| Active Java chapter | Python conversion focus |
|---|---|
| 19 — Engineering foundations | Python package layout, domain model, invariants, deterministic simulator, test organization and frameworks as tools |
| 20 — CoALA in code | Four memory stores, internal/external actions, planning contracts and strategy adapters |
| 21 — B1 and B3 | Retrieval features/selection, workspace admission, coalition/broadcast and feedback evidence |
| 22 — B2 | Restricted child graph, parent snapshot, version checks, protected return and procedure governance |
| 23 — B4 and B6 | Intention/method binding, uncertainty, resource vectors, reservations, leases and fencing |
| 24 — Integrated runtime | LangGraph graph, LangChain adapters, PostgreSQL repositories/checkpointer, approval, simulated dispatch and reconciliation |

The six-chapter sequence should be preserved unless the completed Python implementation creates a
substantive teaching reason to change it. Chapter prose and code listings will be source-checked only
after the Python implementation reaches its accepted source checkpoint.

## 8. Deferred decisions

M0 does not freeze every implementation detail. The following remain open until the relevant milestone:

- whether the eventual Python domain model uses only dataclasses or selectively uses Pydantic at
  serialization boundaries;
- exact repository and migration layout for PostgreSQL domain state;
- exact async/sync policy for LangGraph nodes and database adapters;
- whether the application uses one provider adapter or documents more than one;
- how much of the Java evaluation CLI is retained versus simplified into Python scripts;
- whether any Java-only implementation detail should be omitted because Python offers a clearer
  equivalent without changing the behavioral contract.
