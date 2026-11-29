from __future__ import annotations

import pytest

from supply_chain_agent.application.composition import CognitiveCycleServiceOperations
from supply_chain_agent.runtime.contracts import (
    CandidateEvaluation,
    CycleContext,
    EvaluationDisposition,
    EvidenceDisposition,
    EvidenceRetrieved,
    InterpretationOutcome,
    InterpretationResult,
    WorkspaceDisposition,
    WorkspacePrepared,
)


class DecisionServices:
    def __init__(self) -> None:
        self.resource_budget_guard = object()
        self.calls: list[str] = []

    def retrieve_evidence(self, context):
        self.calls.append("retrieve")
        return EvidenceRetrieved(EvidenceDisposition.READY, "evidence-1", 0.1, "ready")

    def prepare_workspace(self, context):
        self.calls.append("workspace")
        return WorkspacePrepared(WorkspaceDisposition.ADMITTED, "workspace-1", "admitted")

    def propose_candidates(self, context):
        raise NotImplementedError

    def evaluate_candidates(self, context):
        self.calls.append("evaluate")
        return CandidateEvaluation(EvaluationDisposition.SELECTED, "candidate-1", "selected")


class LifecycleServices:
    def __init__(self, decision_services: DecisionServices) -> None:
        self.decision_services = decision_services
        self.resource_budget_guard = decision_services.resource_budget_guard

    def interpret(self, context):
        return InterpretationResult(InterpretationOutcome.READY, "intent", "ready")


def _context() -> CycleContext:
    return CycleContext("req", "exec", "scope", "request")


def test_full_composition_delegates_decision_operations_to_one_shared_bundle() -> None:
    decisions = DecisionServices()
    lifecycle = LifecycleServices(decisions)
    operations = CognitiveCycleServiceOperations(decisions, lifecycle)

    assert operations.retrieve_evidence(_context()).evidence_set_id == "evidence-1"
    assert operations.prepare_workspace(_context()).workspace_snapshot_id == "workspace-1"
    assert operations.evaluate_candidates(_context()).selected_candidate_id == "candidate-1"
    assert operations.interpret(_context()).outcome == InterpretationOutcome.READY
    assert decisions.calls == ["retrieve", "workspace", "evaluate"]


def test_full_composition_rejects_different_decision_service_instance() -> None:
    first = DecisionServices()
    second = DecisionServices()
    lifecycle = LifecycleServices(second)
    with pytest.raises(ValueError, match="exact decision-service instance"):
        CognitiveCycleServiceOperations(first, lifecycle)


def test_full_composition_rejects_split_resource_budget_guard() -> None:
    decisions = DecisionServices()
    lifecycle = LifecycleServices(decisions)
    lifecycle.resource_budget_guard = object()
    with pytest.raises(ValueError, match="same non-null resource-budget guard"):
        CognitiveCycleServiceOperations(decisions, lifecycle)
