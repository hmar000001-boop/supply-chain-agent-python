# M2 Java-to-Python source and behavior mapping

This mapping uses the uploaded Java repository as the behavioral reference and the Python M2 change
set as the implementation. It maps responsibilities, not Java class counts or file names.

## Memory subsystem

| Java reference | Python implementation | Preserved contract / adaptation |
|---|---|---|
| `memory/common/*` | `memory/common.py` | Scope, entity/evidence references, provenance and typed memory errors. |
| `working/MemoryValue`, `WorkingMemoryEntry`, `WorkingMemorySnapshot`, `WorkingMemoryService`, `Hypothesis` | `memory/working.py` | Closed value algebra, versioned snapshot, evidence, hypotheses and expiry. Python uses frozen dataclasses and mapping proxies. |
| `episodic/Episode*`, `EpisodicMemoryService`, `InMemoryEpisodeRepository` | `memory/episodic.py` | Recorded → verified/rejected → superseded lifecycle, independent review, evidence, retention and historical trusted retrieval. |
| `semantic/SemanticFact*`, `SemanticMemoryService`, `InMemorySemanticFactRepository` | `memory/semantic.py` | Bitemporal facts, admission controls, overlap checks, complete timeline replacement, predecessor references. |
| `procedural/ProcedureVersion`, `ProcedureArtifactReference`, `ProceduralMemoryService`, repository | `memory/procedural.py` | Immutable content-addressed artifact identity, draft/validated/active/retired/rejected lifecycle, sequential versions and historical active-at query. |
| `retrieval/MemoryRetrieval*` | `memory/retrieval.py` | Exact four-store composition; B1 activation scoring remains outside retrieval. |
| `maintenance/MemoryRetention*` | `memory/maintenance.py` | Separate working, unverified episode and superseded semantic retention rules. |
| Java in-memory repositories | In-memory Python adapters colocated with each store | Thread-safe test/demo adapters. Durable PostgreSQL implementations are deferred to M5. |

## Action subsystem

| Java reference | Python implementation | Preserved contract / adaptation |
|---|---|---|
| `actions/api/Action*`, `Capability*`, `PreconditionCheck`, `InMemoryActionExecutionLedger` | `actions/contracts.py`, `actions/dispatcher.py` | Typed descriptors, capability/resource authorization, precondition ordering, idempotency, receipts and unknown-outcome protection. |
| `SupplyChainActionCatalog`, `internal/MemoryRetrievalAction`, `WorkingMemoryUpdateAction`, `ReasoningAction` | `actions/catalog.py`, `actions/internal.py` | Scoped internal memory operations and bounded reasoning. |
| `internal/EpisodeLearningAction`, `learning/LearningActionCatalog` | `actions/internal.py`, `actions/catalog.py` | Episode record, semantic proposal and procedure staging. Review/activation is kept in a trusted-host boundary rather than a model-callable action. |
| `external/perception/*` | `actions/external.py` | Immutable snapshot read with simulator provenance. Python currently exposes a snapshot-level port, not every granular Java read request. |
| `external/grounding/*` | `actions/external.py` | Typed simulator command execution against an expected snapshot version. No live external effects. |
| Java fenced/durable ledger | M5 target | M2 implements only the in-memory ledger contract; no durable/fencing claim is made. |

## Planning subsystem

| Java reference | Python implementation | Preserved contract / adaptation |
|---|---|---|
| `planning/api/PlannerBudget`, `PlanningRequest`, `PlanningAction`, `PlanCandidate`, `PlanningState`, `PlanningStatistics`, `PlanningWorldModel` | `planning/contracts.py` | Explicit allowlists, evidence, state path, budgets, result and trace contracts. |
| `SimulatorBackedPlanningWorldModel`, `DeterministicCandidateEvaluator`, `PlanCandidateFactory` | `planning/world_model.py` | M1 simulator is the transition authority; candidate replay detects state divergence; hard aggregate-risk checks. |
| `planning/cot/SequentialReasoningPlanner` | `planning/sequential.py` | Single-path sequential proposal with trusted action/evidence validation and model-call budget. |
| `planning/tot/ThoughtSearchPlanner`, `ThoughtActionRanker`, `ToTParameters` | `planning/tot.py` | Bounded ranked branching and beam pruning; default deterministic ranking. |
| `planning/mcts/MctsSearchPlanner`, `MctsParameters` | `planning/mcts.py` | Seeded UCT-like tree selection, simulator-grounded rollouts and strict budgets; explicitly RAP-inspired. |
| `planning/routing/PlannerRouter`, selection policy | `planning/router.py` | Explicit LOW/MODERATE/HIGH strategy routing. |
| `planning/session/*` | M5 target | Durable planner session checkpoint/resume is deferred; M2 returns bounded in-memory results only. |

## Test mapping

| Python test file | Main verified behavior |
|---|---|
| `tests/unit/memory/test_memory_lifecycles.py` | Working-memory CAS/expiry/hypotheses; episode review/retention/history; semantic admission/timeline and supersedes; procedure validation/atomic version activation/history. |
| `tests/unit/memory/test_memory_retrieval_and_maintenance.py` | Four-store exact retrieval, scope isolation and store-specific retention. |
| `tests/unit/actions/test_action_boundaries.py` | Authorization before execution; precondition/key ordering; idempotent duplicate; unknown outcome; simulator provenance; scoped memory writes; model citation bounds; proposal/staging-only catalog. |
| `tests/unit/planning/test_planning_strategies.py` | Sequential allowlist/evidence; ToT beam and budget; seeded MCTS determinism and budget; no-action behavior; risk gate; compute downshift and routing. |

The tests are behavior-focused. They do not claim to reproduce every Java type or prove database durability, model quality, adaptive learning, calibrated uncertainty or real external integration.
