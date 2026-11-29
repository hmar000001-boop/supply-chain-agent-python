# M6 — Java-to-Python implementation mapping

| Java reference responsibility | Python implementation | Port boundary |
|---|---|---|
| M6 decision-service composition | `application.composition.CognitiveCycleDecisionServices` and `FullApplicationServices` | Typed service port; host supplies concrete production adapters |
| M6 lifecycle-service composition | `application.composition.CognitiveCycleLifecycleServices` | Typed service port for memory, mechanisms, authority, dispatch and observation |
| Graph operations adapter | `CognitiveCycleServiceOperations` | Delegates to exactly one shared decision bundle and lifecycle bundle |
| Shared resource governor | Shared `resource_budget_guard` identity check | Prevents split planning/B6 budget ledgers |
| Application composition with persistence | `open_postgres_cognitive_cycle_application` | Opens scoped M5 repositories and PostgreSQL checkpointer around graph lifetime |
| Deterministic walkthrough | `application.req09_demo` | Real graph, simulator/action dispatcher, working/episodic memory; deterministic demo decision/host adapters |
| M8 scenario register | `evaluation/data/m8-scenario-register.csv` and `evaluation.catalog` | Source register copied with 13-column validation |
| M8 fixture construction | `evaluation.scenario_factory` | Deterministic proposal-only planner inputs |
| M8 planner comparison | `evaluation.planner_comparison` | Five paired comparators, 125 rows, fingerprints, metrics and matched deltas |
| B3 feedback training/holdout policy | `evaluation.feedback_gate` | Evaluation-only, external evidence verifiers required, no policy activation |
| CI evidence and provenance | GitHub Actions plus JSON/JSONL/CSV writers | Source-pinned on GitHub using `GITHUB_SHA` |

## Differences and explicit limitations

The Java service composition uses concrete typed Java service classes and host domain ports. The
Python implementation makes the same service boundary explicit as structural `Protocol` ports and
requires a caller-supplied `services_factory(persistence)` for real application assembly. It does not
ship a fake default factory that could appear to authenticate users or confer business authority.

The REQ-09 executable is a deterministic teaching adapter. It uses the production Python graph and
real action/simulator/memory contracts for the effect and reconciliation path, while its decision
services return fixed typed outputs. It is not the production host factory and does not use a live LLM
for the decision. Its synthetic approver identity is not a real authentication assertion.

M8-B1 evaluation compares planner proposals only. Registered failure scenarios are fixtures, not
lifecycle test results. The B3 evaluation gate is available but does not train from planner-only rows
and cannot autonomously activate a policy. B5/GraSP remains outside implementation scope.

The implementation is Python-idiomatic and does not attempt one-to-one Java class/file duplication.
