from __future__ import annotations

import os
import uuid

import pytest

from supply_chain_agent.memory.common import MemoryScopeId

pytestmark = pytest.mark.integration


class _DecisionServices:
    def __init__(self) -> None:
        self.resource_budget_guard = object()

    def retrieve_evidence(self, context):
        raise NotImplementedError

    def prepare_workspace(self, context):
        raise NotImplementedError

    def propose_candidates(self, context):
        raise NotImplementedError

    def evaluate_candidates(self, context):
        raise NotImplementedError


class _LifecycleServices:
    def __init__(self, decision_services: _DecisionServices) -> None:
        self.decision_services = decision_services
        self.resource_budget_guard = decision_services.resource_budget_guard


def test_postgres_full_application_composition_opens_scoped_repositories_and_graph() -> None:
    pytest.importorskip("langgraph")
    from supply_chain_agent.application.composition import (
        FullApplicationServices,
        open_postgres_cognitive_cycle_application,
    )

    dsn = os.getenv("POSTGRES_DSN")
    if not dsn:
        pytest.skip("POSTGRES_DSN is not configured")
    scope = MemoryScopeId(f"m6-composition:{uuid.uuid4()}")
    factory_observations: list[object] = []

    def services_factory(persistence):
        assert persistence.scope_id == scope
        assert persistence.working_memory is not None
        assert persistence.episodes is not None
        assert persistence.action_ledger is not None
        assert persistence.resource_budgets is not None
        factory_observations.append(persistence)
        decisions = _DecisionServices()
        lifecycle = _LifecycleServices(decisions)
        return FullApplicationServices(decisions, lifecycle)

    with open_postgres_cognitive_cycle_application(dsn, scope, services_factory) as application:
        assert application.graph is not None
        assert application.operations.resource_budget_guard is not None
        assert application.persistence.scope_id == scope
        assert application.persistence.migrations.supported_version == 5
        assert len(factory_observations) == 1
