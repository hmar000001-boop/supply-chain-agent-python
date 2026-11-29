# M3 Java-to-Python mechanism mapping

This map records behavioral responsibilities rather than requiring one Python file per Java class. The
uploaded Java application archive remains the reference; M3 does not modify it.

| Java mechanism responsibility | Python implementation | Port note / boundary |
|---|---|---|
| B1 memory candidate references and `B1MemoryCandidateFactory` | `mechanisms/b1/__init__.py`: `B1MemoryCandidateReference`, `B1MemoryCandidateFactory` | Converts exact M2 retrieval objects; validates scope and historical knowledge-time eligibility; adapters provide candidate features. Item version zero is accepted to match the Java reference. |
| B1 activation, latency, selection and memory-feature learning | `mechanisms/b1/__init__.py`: activation estimator, latency model, scoring/selector, feature repository/service, maintenance ledger | Recency/frequency and latency equations are explicit Python engineering approximations; no paper-exact or adaptive-performance claim. Task-scale `expected_downstream_utility` remains separate from normalized feedback. |
| B2 typed impasse detection and child resolution | `mechanisms/b2/__init__.py`: detector, case model/repository, resolution service | Parent snapshot, objective fingerprint, scope, capability and action-budget boundaries remain explicit. Child output consists of findings; parent owns acceptance. |
| B2 `RecoveryProcedureDraftService` | `mechanisms/b2/procedures.py` | Added because the Java runtime host/lifecycle directly uses it. Drafts require resolved evidence, current parent version and registered actions; model-authored instructions/arguments are not stored. |
| B2 `RecoveryProcedurePromotionService` and recovery artifact | `mechanisms/b2/procedures.py` plus M2 `memory/procedural.py` | Adds immutable content-addressed artifact, separate approval, procedural validation and third-party activation. In-memory draft/artifact stores only; durable adapters M5. Python canonical artifact SHA is stable for this format but is not claimed bit-identical to Java canonical serialization. |
| B3 workspace admission, coalition competition and broadcast | `mechanisms/b3/__init__.py` | Mandatory-content protection, bounded coalition enumeration, admission snapshots, consumer receipts and independently verified downstream outcome evidence. |
| B3 coalition feedback-policy training and activation | `evaluation/feedback_gate.py` (M6) | Java source usage places this service in the evaluation/experiment path rather than the operational runtime. The M6 gate requires independent training/holdout verifiers, yields shadow candidates only, and cannot activate a policy. |
| B4 intention, objective fingerprint, authority and transitions | `mechanisms/b4/__init__.py` | Objective fingerprint preserves Java-compatible length-prefixed UTF-8 and sorted-set encoding. Host authentication remains external to the intention policy. |
| B6 uncertainty/meta-control and calibration | `mechanisms/b6/__init__.py` | Typed uncertainty dimensions, resource-aware decisions, independent train/holdout/activation lifecycle. Synthetic tests do not establish real-world calibration. |
| B6 in-memory lease and fencing ledger | `mechanisms/b6/__init__.py`: `LeasedResourceBudgetLedger`, `InMemoryResourceBudgetLedger`, `BudgetReservationLease` | Ported the lease/fencing semantics in M3. Expired-before-start work is releasable; expired-after-start work is conservatively charged and not replayed. |
| B6 PostgreSQL ledger and durable mechanism persistence | Deferred to M5 | M3 exposes the service boundary and in-memory reference adapter; M5 supplies durable transactional implementation and restart/reconciliation tests. |

## Cross-language interpretation

The Python implementation preserves responsibility, invariants, lifecycle order and authority boundaries, not
Java class shape or package count. Java interfaces become Python protocols or explicit service dependencies;
Maven modules become package boundaries; immutable records become frozen dataclasses; repository contracts
remain independently testable. The runtime and persistence adapter are deliberately separate milestones.

## Coverage

- `tests/unit/mechanisms/test_b1_retrieval.py`
- `tests/unit/mechanisms/test_b1_candidate_factory.py`
- `tests/unit/mechanisms/test_b2_impasse.py`
- `tests/unit/mechanisms/test_b2_recovery_procedures.py`
- `tests/unit/mechanisms/test_b3_workspace.py`
- `tests/unit/mechanisms/test_b4_intention.py`
- `tests/unit/mechanisms/test_b6_governance.py`

The focused M1+M2+M3 suite is 145 passing tests locally. GitHub Actions must verify the repository-wide
Ruff, LangGraph, LangChain and PostgreSQL stages after this change-set is applied.


## M6 follow-up

M6 adds the evaluation-only B3 feedback gate described above. It does not convert the planner-only
scenario corpus into verified downstream outcome evidence and it does not activate an adaptive B3 policy.
See `M6_EVALUATION_PROTOCOL_AND_RESULTS.md`.
