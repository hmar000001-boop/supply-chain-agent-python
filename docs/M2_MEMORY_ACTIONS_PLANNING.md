# M2 — CoALA memory, actions and planning

## Purpose and boundary

M2 implements the Python application's framework-neutral CoALA memory services, internal and
external action contracts, exact multi-store retrieval, and three separately testable planning
strategies. It builds on the M1 domain and deterministic simulator. It does not implement the Fan &
Lan mechanisms B1/B2/B3/B4/B6; those remain M3 work. It does not compose the LangGraph cognitive
cycle; that remains M4 work.

The code deliberately keeps four different concepts separate:

- CoALA memory is stored through working, episodic, semantic and procedural services.
- Action dispatch is the capability/precondition/idempotency boundary for operations.
- Planning produces simulator-replayable proposals; it does not execute them.
- LangGraph execution state/checkpoints are not memory records and are not implemented here.

All M2 persistence adapters are in-memory test/demo implementations. PostgreSQL-backed domain,
memory and action-ledger repositories, transaction/fencing behavior, and planner-session checkpoint
recovery are deferred to M5. No M2 action contacts a real ERP, WMS, supplier or carrier.

## CoALA memory

### Working memory

`WorkingMemoryService` manages an immutable, versioned snapshot with a host-selected scope and an
expiry. Slot values use a closed typed value algebra (`MemoryText`, `MemoryDecimal`, `MemoryFlag`,
`MemoryTimestamp`, `MemoryEntityLink`, `MemoryTextList`); arbitrary Python objects are not accepted
as memory values. Slot and hypothesis writes use optimistic version checks. Updates cannot move
backwards in time, and an expired snapshot cannot be revived. Evidence attached to active slots and
hypotheses is recomputed into the snapshot's evidence set.

Hypotheses have explicit PROPOSED, SUPPORTED, REFUTED and WITHDRAWN states. A supported hypothesis
requires supporting evidence; a refuted hypothesis requires contradicting evidence. These are
working-memory propositions, not automatically trusted semantic facts.

### Episodic memory

Episodes record completed experience with entity references, event times, outcome, evidence and
provenance. A new episode is RECORDED and has an unverified-retention deadline. It is not returned by
trusted episodic retrieval until a separate reviewer verifies it. Verification and rejection require
review evidence and cannot precede recording. Both transitions remove the unverified-retention
deadline. Rejected episodes remain auditable but are never returned as verified experience.

A verified episode may later become SUPERSEDED. Historical retrieval continues to return it only
for knowledge times before supersession. Event timestamps must lie within the episode interval, and
`recorded_at` must equal the provenance `recorded_at`. Model-derived episodes require explicit
input/event evidence. Idempotent recording is scoped and rejects reuse of a key for different content.

### Semantic memory

Semantic facts separate valid time (`valid_from`/`valid_to`) from knowledge time (`recorded_at` and
activation/supersession timestamps). Proposed model-derived and unverified-document facts require
review before activation. Other trusted provenance may use the trusted activation path. Rejected
facts require reviewer, time and evidence.

An active fact cannot overlap another active fact for the same scope, entity and predicate. A
replacement must either cover the entire original validity interval or use `revise_timeline` with a
complete, ordered, contiguous set of proposed segments. Timeline replacement validates all
segments and commits the source supersession plus all segment activations under one repository lock.
Each activated replacement records `supersedes_id`, identifying its predecessor. Historical queries
select facts according to both valid time and what memory knew at the requested knowledge time.

### Procedural memory

A procedure is an immutable artifact reference (absolute URI plus SHA-256 digest) with an audited
lifecycle: DRAFT → VALIDATED → ACTIVE → RETIRED, or DRAFT → REJECTED. State-specific lifecycle
metadata is validated; timestamps must be chronologically consistent and `created_at` must equal
provenance `recorded_at`. Versions are sequential and identify their predecessor. Activating a new
version atomically retires the previously active version. Historical queries return the version that
was active at the requested knowledge time, including a version that is now RETIRED.

### Exact retrieval and maintenance

`MemoryRetrievalService` composes the four stores using scope, entity, semantic predicate, valid time,
knowledge time and per-store result limits. It is exact retrieval only. It deliberately does not
implement B1 activation scoring or learned utility; B1 is M3.

`MemoryMaintenanceService` invokes each store's own retention rule: expire working snapshots,
purge only unverified RECORDED episodes, and purge sufficiently old superseded semantic facts.
Verified and rejected episodes are not purged by the unverified-episode rule. Procedural versions
have no automatic retention deletion in this milestone.

## Internal and external actions

`ActionDescriptor` states action identity, category, effect, required capability and whether an
idempotency key is mandatory. State-changing operations require an idempotency key. A principal may
hold a capability globally or for an explicit set of resource references.

The dispatcher order is deliberate:

1. Resolve the action and validate the exact input type.
2. Project the resource set and authorize the principal.
3. Inspect the idempotency ledger. A matching completed operation is acknowledged before mutable
   preconditions are reevaluated; a mismatched key or unknown prior outcome is not replayed.
4. Evaluate preconditions. A rejected precondition does not claim/consume the idempotency key.
5. Claim the operation, execute once, and record a receipt or failure state.

Unknown mutation outcomes are not blindly retried. The in-memory ledger models this behavior for
unit tests; it is not durable and does not provide PostgreSQL fencing in M2.

Internal actions include scoped working-memory updates, exact retrieval, bounded model-facing
reasoning, episode recording, semantic proposals and procedure staging. The reasoning provider can
only cite evidence supplied in its request and must stay within requested output bounds. Episode
recording remains unverified; semantic facts remain proposed; procedures remain drafts.

The action catalog intentionally does not expose episode verification, semantic activation, or
procedure validation/activation as model-callable operations. Those transitions require separate
trusted-host review/approval. `MEMORY_REVIEW` exists as a capability category but is not granted by
the M2 default catalog.

External perception reads an immutable simulator snapshot and attaches SIMULATOR provenance.
External grounding applies a typed M1 simulator command against an expected world version, guarded
by a thread-safe simulated world and the action dispatcher. This is a modeled world transition, not
a real-world effect.

The M2 perception port is intentionally snapshot-level. The Java reference has additional granular
supplier, order, lot, shipment and quality read requests; those more granular ports can be added when
the Python runtime has concrete consumers. The current single snapshot observation remains explicit
and auditable rather than pretending that granular reads already exist.

## Independent planning strategies

Planning requests include a fixed initial `SupplyChainSnapshot`, objective, trusted action-descriptor
allowlist, supplied evidence set and explicit budget. Candidate actions are typed M1 simulator
commands. Actions outside the allowlist or citing evidence not supplied by the request are rejected.
The simulator, not a model, determines state transitions. Candidates are replay-validated against the
initial world before they are returned.

- **CoT-style sequential planner:** one linear action sequence selected by an injectable decision
  provider. It does not branch. The scripted provider is deterministic; model-backed providers are
  constrained by evidence and model-call budgets.
- **ToT-inspired bounded search:** ranked successors, a branching-factor cap and beam-width cap.
  The default ranker is deterministic and heuristic. This is not a claim to reproduce the full
  Tree-of-Thought research method.
- **RAP-inspired MCTS adaptation:** seeded action expansion, UCT selection, bounded simulator
  rollouts and reward backpropagation. Expansion, evaluation, rollout, depth, time and candidate
  budgets are enforced. Invalid simulator expansion attempts also consume expansion budget. This is
  not a faithful reproduction of the full RAP method.

The three planners are independent components. `PlannerRouter` selects among them from the explicit
complexity classification; the router is not itself a planning algorithm. The risk aggregation and
utility values are model estimates used for proposal ranking. They are not demonstrated calibrated
risk or measured business improvement.

Every returned plan candidate remains a proposal and carries `approval_required` when any selected
action requires approval. A planner does not hold execution capability and cannot authorize its own
plan. The action dispatcher is the separate execution boundary.

## Deliberate M2 deferrals

- PostgreSQL repositories for the four memories, action ledger and simulated world: M5.
- Durable/fenced concurrent action execution and crash reconciliation: M5.
- Durable ToT/MCTS planner-session checkpoints and resume: M5.
- LangGraph node/edge composition, interrupt/resume, B2 subgraph and checkpointer integration: M4.
- B1 retrieval/utility adaptation and B2/B3/B4/B6 mechanism services: M3.
- Model-backed production reasoning/planning adapters: M4; M2 supplies typed interfaces and bounded
  deterministic test providers.
- Granular perception actions beyond the explicit immutable snapshot port: later runtime integration.

These are explicit scope boundaries, not claims that the Java and Python repositories already have
identical persistence or orchestration implementations.
