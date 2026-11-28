# M3 — Fan & Lan mechanisms in the Python supply-chain application

## Purpose and implementation boundary

M3 implements the operational Python mechanism services for B1, B2, B3, B4 and B6. Each mechanism is a
framework-neutral package under `src/supply_chain_agent/mechanisms/` and exposes the seven traceability
fields S/C/T/P/F/L/R through `MechanismTraceability`:

- **S — State**: mechanism state and represented information.
- **C — Control**: the component authorized to govern the transition.
- **T — Trigger**: event or condition that invokes the mechanism.
- **P — Persistence**: the repository or lifecycle boundary used in this milestone.
- **F — Failure**: rejected, stale, invalid or unresolved conditions.
- **L — Learning**: evidence and feedback that can legitimately update mechanism state.
- **R — Resource/governance**: budgets, scope and authority limits.

These are project traceability fields, not a claim that the Python code is a complete reproduction of every
paper mechanism or of a full cognitive architecture. The selected equations and algorithms are explicit
engineering approximations where noted below. B5/GraSP is not implemented or claimed.

## B1 — Activation-aware retrieval and learning

**Operational path:** `b1.B1MemoryCandidateFactory` converts the exact, scope-checked M2 retrieval result
into typed B1 candidates. It validates working-memory expiry and the historical verification/activation
status of episodic, semantic and procedural records at the requested knowledge time. A trusted feature
provider supplies access history, cue associations, task-scale expected downstream utility, context cost,
measured infrastructure latency and a maintenance profile.

`RecencyFrequencyActivationEstimator` combines an explicit recency/frequency estimate with cue-association
strength. `ExponentialActivationLatencyModel` estimates cognitive retrieval latency separately from measured
I/O latency. `B1RetrievalSelector` ranks candidates and enforces candidate-count and context budgets.

`B1MemoryFeatureLearningService` updates bounded access and independently verified outcome features.
The task-specific `expected_downstream_utility` supplied for a candidate remains distinct from normalized
outcome history. A normalized success/usefulness statistic must not overwrite the trusted task-scale utility
signal. Maintenance accounting records admission, refresh and recurring maintenance costs.

**Evidence boundary:** the selected recency/frequency and latency equations are transparent engineering
approximations, not asserted to be paper-exact. This implementation does not establish adaptive retrieval
improvement; that requires controlled evaluation and ablation evidence in M6.

## B2 — Typed impasses and governed recovery-procedure promotion

`DeterministicImpasseDetector` consolidates typed impasse signals and evidence. `ImpasseResolutionService`
opens a versioned child case bound to scope, parent request, working-memory version and immutable objective
fingerprint. The child receives only its bounded declared read/reasoning capabilities and action budget. It
returns evidence-backed findings; only the parent lifecycle can accept or reject those findings against the
still-current parent snapshot. A stale parent causes rejection/escalation rather than silent objective drift.

The runtime-facing recovery-procedure path is also implemented:

1. `RecoveryProcedureDraftService` accepts only a resolved child case with verified findings, current parent
   snapshot, in-scope evidence and currently registered action descriptors.
2. The draft contains opaque registered condition/precondition/postcondition/failure keys and typed action
   references. It does not store free-form model instructions or action arguments.
3. A host approval authority authorizes the initial draft approval. Evidence and action descriptors are
   revalidated at approval time.
4. `RecoveryProcedurePromotionService` publishes an immutable content-addressed artifact and stages an
   inactive `RUNBOOK` in procedural memory.
5. A separate reviewer validates it; a third actor activates it. The B2 draft approver, procedural reviewer
   and procedural activator must be distinct.
6. Retrieval rechecks scope, artifact digest, evidence and current action descriptors. Retrieval does not
   execute the registered actions.

Case, draft and artifact adapters are in-memory in M3. Durable persistence is M5. The recovery artifact's
canonical Python content hash is stable within this format; it is not represented as a byte-for-byte
cross-language Java hash contract.

## B3 — Workspace competition, coalition admission and broadcast

`WorkspaceAdmissionService` protects mandatory content, validates candidate scope, handles coverage and
conflict tags, and selects singleton or complementary coalition proposals under explicit candidate-count
and context-unit limits. Coalition enumeration is bounded. Mandatory-content overflow fails without
publishing a partial workspace snapshot.

`WorkspaceBroadcastService` broadcasts only an admitted immutable workspace snapshot and records typed
consumer receipts. A receipt proves delivery/processing state, not downstream usefulness. Downstream outcome
evidence must be independently verified before it can be used to update the exact B1 candidate attribution;
scope and candidate fingerprint must match.

**Deliberate evaluation boundary:** the Java `B3CoalitionFeedbackPolicyService` is consumed by the evaluation
and experiment toolchain rather than by the operational runtime path. The Python operational workspace
mechanism therefore does not claim an outcome-trained admission policy in M3. Its cross-run feedback-policy
training, disjoint holdout verification and activation protocol belongs in M6 evaluation work. Receipts alone
never count as successful outcomes.

## B4 — Persistent intention and method authority

`RecoveryIntention` records an immutable objective fingerprint, owner, decision governor, selected method,
active plan, lifecycle status, version and transition evidence. The fingerprint uses the Java-compatible
length-prefixed UTF-8 encoding and sorted set fields so method changes cannot silently change the objective.

`RecoveryIntentionService` applies compare-and-set transitions for typed reconsideration triggers, method
changes, suspension/resumption, delegation and return, evidence-backed completion, and termination. A model
proposal is not an authorized actor. The service preserves the distinction between the intention owner and
decision governor. It does not authenticate real identities: the host must authenticate the actor and supply
its authorization proof before an authorized termination is accepted.

Transition records are append-only in-memory records in M3; durable storage is M5. No adaptive future
method-selection policy is claimed.

## B6 — Uncertainty and compute-resource governance

`MetaControlGovernor` selects `CONTINUE`, `REQUEST_EVIDENCE`, `REDUCE_COMPUTATION`, `INTERRUPT_FOR_HUMAN` or
`STOP` using typed EVIDENCE/HYPOTHESIS/PLAN uncertainty assessments, deadline state and required next-step
resources. These uncertainty values remain heuristic unless a target- and scope-matched calibration profile
has passed the independent lifecycle.

`InMemoryResourceBudgetLedger` reserves and accounts only compute/execution resources (model calls, tokens,
reasoning evaluations, search expansions, rollouts, external reads, verification calls and action dispatches).
It does not govern inventory, money, supplier capacity or other domain resources.

The ledger implements owned reservation leases and fencing tokens. A worker must mark an operation started
before provider work and must commit using its current owner and fencing token. An expired lease that never
started can be reclaimed. An expired lease with a start marker is conservatively charged and is never
automatically replayed. Started work cannot be explicitly released as though it had not happened. This is an
in-memory concurrency/recovery contract; the durable PostgreSQL ledger is M5.

Calibration follows a separated lifecycle: independent labelled training samples, disjoint holdout
validation by a reviewer, and activation by a third actor. Shadow calibration does not change operational
calibration status. This is a governance protocol, not a claim that the current synthetic fixtures establish
real-world calibration quality.

## Cross-mechanism boundaries

- B1 selects memory candidates; B3 decides what enters/broadcasts through the workspace. B1 retrieval is not
  the same operation as B3 admission.
- B2 child recovery returns findings; the parent retains objective and action authority. Reusable procedure
  promotion is a separate approval/validation/activation lifecycle.
- B4 preserves the objective across method changes; B6 constrains computational effort and uncertainty
  handling. B6 cannot rewrite domain feasibility or B4 intention authority.
- LangGraph orchestration is M4. PostgreSQL repositories, distributed concurrency and restart recovery are
  M5. Integrated scenario evaluation, B3 feedback-policy training/holdout, and evidence packages are M6.
- A passing unit test or green CI demonstrates specified software behavior under its tests, not production
  deployment readiness, scientific replication, or measured adaptive performance.

## Verification

M3 adds mechanism-specific tests under `tests/unit/mechanisms/`. The combined M1+M2+M3 focused regression
suite currently contains 145 tests: 35 M1 domain/simulator tests, 38 M2 memory/action/planning tests and
72 M3 mechanism tests. Local Python compilation and AST parsing are also checked. Full Ruff, framework and
PostgreSQL validation remains the responsibility of the repository's GitHub Actions workflow.
