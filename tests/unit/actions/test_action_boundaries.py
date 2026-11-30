from __future__ import annotations

import unittest
from dataclasses import dataclass
from datetime import timedelta

from supply_chain_agent.actions.catalog import register_memory_actions
from supply_chain_agent.actions.contracts import (
    ActionCategory,
    ActionContext,
    ActionDescriptor,
    ActionEffect,
    ActionFailureCode,
    ActionId,
    ActionPrincipal,
    ActionStatus,
    Capability,
    CapabilityGrant,
    PreconditionCheck,
    ResourceReference,
)
from supply_chain_agent.actions.dispatcher import (
    ActionDispatcher,
    ActionRegistry,
    InMemoryActionExecutionLedger,
    canonical_fingerprint,
)
from supply_chain_agent.actions.external import (
    ApplySimulationCommandHandler,
    ApplySimulationCommandInput,
    InMemorySimulationWorld,
    ReadSimulationWorldHandler,
)
from supply_chain_agent.actions.internal import (
    ProposeSemanticFactHandler,
    ProposeSemanticFactInput,
    PutWorkingMemoryHandler,
    PutWorkingMemoryInput,
    ReasoningActionHandler,
    ReasoningAssessment,
    ReasoningRequest,
    RecordEpisodeHandler,
    RecordEpisodeInput,
    StageProcedureHandler,
    StageProcedureInput,
)
from supply_chain_agent.domain.identifiers import ReservationId
from supply_chain_agent.memory.common import (
    EntityReference,
    EvidenceReference,
    MemoryScopeId,
    Provenance,
    ProvenanceSource,
)
from supply_chain_agent.memory.episodic import (
    EpisodeEvent,
    EpisodeOutcome,
    EpisodeStatus,
    EpisodicMemoryService,
    InMemoryEpisodeRepository,
)
from supply_chain_agent.memory.procedural import (
    InMemoryProceduralMemoryRepository,
    ProceduralMemoryService,
    ProcedureArtifactReference,
    ProcedureKind,
    ProcedureStatus,
    ProcedureVersion,
)
from supply_chain_agent.memory.retrieval import MemoryRetrievalService
from supply_chain_agent.memory.semantic import (
    InMemorySemanticFactRepository,
    SemanticFact,
    SemanticFactQuery,
    SemanticMemoryService,
)
from supply_chain_agent.memory.working import (
    InMemoryWorkingMemoryRepository,
    MemoryText,
    WorkingMemoryService,
)
from supply_chain_agent.simulator.commands import ReserveInventory
from tests.support.scenarios import LINE, LOT, NOW, ORDER, q, world


class ActionBoundaryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.world = InMemorySimulationWorld(world())
        self.handler = ApplySimulationCommandHandler(self.world)
        self.registry = ActionRegistry().register(self.handler)
        self.ledger = InMemoryActionExecutionLedger()
        self.dispatcher = ActionDispatcher(
            self.registry,
            self.ledger,
            clock=lambda: NOW + timedelta(days=1),
        )
        self.principal = ActionPrincipal(
            "planner-1",
            frozenset({CapabilityGrant.all(Capability.SUPPLY_CHAIN_SIMULATE)}),
        )

    def context(self, key: str | None, principal: ActionPrincipal | None = None) -> ActionContext:
        return ActionContext(
            "exec-1", "corr-1", principal or self.principal, NOW + timedelta(minutes=1), key
        )

    @staticmethod
    def command(command_id: str = "reserve-command-1") -> ReserveInventory:
        return ReserveInventory(
            command_id,
            ReservationId("RES-PLAN-1"),
            ORDER,
            LINE,
            LOT,
            q("10"),
            NOW + timedelta(minutes=1),
        )

    def request(self, expected_version: int = 0, command: ReserveInventory | None = None):
        return ApplySimulationCommandInput(expected_version, command or self.command())

    def test_successful_simulation_is_idempotent_before_mutable_preconditions(self) -> None:
        request = self.request()
        first = self.dispatcher.dispatch(
            self.handler.descriptor.id,
            self.context("idem-1"),
            request,
        )
        self.assertEqual(ActionStatus.SUCCEEDED, first.status)
        self.assertEqual(1, self.world.current_snapshot.version)
        duplicate = self.dispatcher.dispatch(
            self.handler.descriptor.id,
            self.context("idem-1"),
            request,
        )
        self.assertEqual(ActionStatus.ALREADY_COMPLETED, duplicate.status)
        self.assertEqual(first.receipt.operation_id, duplicate.receipt.operation_id)
        self.assertEqual(1, self.world.current_snapshot.version)

    def test_same_idempotency_key_with_different_input_is_rejected(self) -> None:
        first = self.dispatcher.dispatch(
            self.handler.descriptor.id,
            self.context("idem-reuse"),
            self.request(),
        )
        self.assertEqual(ActionStatus.SUCCEEDED, first.status)
        other_command = ReserveInventory(
            "reserve-command-2",
            ReservationId("RES-PLAN-2"),
            ORDER,
            LINE,
            LOT,
            q("5"),
            NOW + timedelta(minutes=2),
        )
        other = self.dispatcher.dispatch(
            self.handler.descriptor.id,
            self.context("idem-reuse"),
            ApplySimulationCommandInput(1, other_command),
        )
        self.assertEqual(ActionStatus.REJECTED, other.status)
        self.assertEqual(ActionFailureCode.IDEMPOTENCY_KEY_REUSED, other.failure.code)
        self.assertEqual(1, self.world.current_snapshot.version)

    def test_precondition_rejection_does_not_claim_idempotency_key(self) -> None:
        stale = self.dispatcher.dispatch(
            self.handler.descriptor.id,
            self.context("retry-after-stale"),
            self.request(9),
        )
        self.assertEqual(ActionStatus.REJECTED, stale.status)
        self.assertEqual(ActionFailureCode.PRECONDITION_FAILED, stale.failure.code)
        valid = self.dispatcher.dispatch(
            self.handler.descriptor.id,
            self.context("retry-after-stale"),
            self.request(0),
        )
        self.assertEqual(ActionStatus.SUCCEEDED, valid.status)
        self.assertEqual(1, self.world.current_snapshot.version)

    def test_authorization_precedes_idempotency_claim_and_permits_authorized_replay(self) -> None:
        request = self.request()
        denied = self.dispatcher.dispatch(
            self.handler.descriptor.id,
            self.context("auth-first", ActionPrincipal("unprivileged", frozenset())),
            request,
        )
        self.assertEqual(ActionStatus.REJECTED, denied.status)
        self.assertEqual(ActionFailureCode.AUTHORIZATION_DENIED, denied.failure.code)
        allowed = self.dispatcher.dispatch(
            self.handler.descriptor.id,
            self.context("auth-first"),
            request,
        )
        self.assertEqual(ActionStatus.SUCCEEDED, allowed.status)
        self.assertEqual(1, self.world.current_snapshot.version)

    def test_observation_is_read_only_and_carries_simulator_provenance(self) -> None:
        read_handler = ReadSimulationWorldHandler(self.world)
        registry = ActionRegistry().register(read_handler)
        dispatcher = ActionDispatcher(registry, InMemoryActionExecutionLedger())
        principal = ActionPrincipal(
            "observer", frozenset({CapabilityGrant.all(Capability.SUPPLY_CHAIN_READ)})
        )
        result = dispatcher.dispatch(
            read_handler.descriptor.id,
            ActionContext("exec", "corr", principal, NOW, None),
            None,
        )
        self.assertEqual(ActionStatus.SUCCEEDED, result.status)
        self.assertEqual(0, result.value.source_version)
        self.assertEqual("SIMULATOR", result.value.provenance.source.value)
        self.assertEqual(0, self.world.current_snapshot.version)

    def test_working_memory_write_is_scoped_and_versioned(self) -> None:
        scope = MemoryScopeId("exec:memory-write")
        memory_service = WorkingMemoryService(InMemoryWorkingMemoryRepository(), timedelta(hours=1))
        opened = memory_service.open(scope, NOW)
        handler = PutWorkingMemoryHandler(memory_service)
        registry = ActionRegistry().register(handler)
        dispatcher = ActionDispatcher(registry, InMemoryActionExecutionLedger())
        principal = ActionPrincipal(
            "memory-writer",
            frozenset(
                {
                    CapabilityGrant.scoped(
                        Capability.MEMORY_UPDATE_WORKING,
                        {ResourceReference("memory-scope", scope.value)},
                    )
                }
            ),
        )
        context = ActionContext(
            "exec", "corr", principal, NOW + timedelta(minutes=1), "memory-write-1"
        )
        value = PutWorkingMemoryInput(
            opened.id,
            0,
            scope.value,
            "supplier.capacity",
            MemoryText("80 each"),
            (EvidenceReference("snapshot", "v0"),),
        )
        result = dispatcher.dispatch(handler.descriptor.id, context, value)
        self.assertEqual(ActionStatus.SUCCEEDED, result.status)
        self.assertEqual(1, result.value.version)
        self.assertEqual("80 each", result.value.values["supplier.capacity"].value.value)

    def test_unknown_mutation_outcome_is_never_blindly_replayed(self) -> None:
        calls = {"count": 0}

        @dataclass(frozen=True)
        class MutationRequest:
            target: str

        class UncertainMutationHandler:
            descriptor = ActionDescriptor(
                ActionId("test.uncertain-mutation"),
                "Uncertain mutation",
                "Test only.",
                ActionCategory.INTERNAL,
                ActionEffect.INTERNAL_WRITE,
                Capability.MEMORY_UPDATE_WORKING,
                True,
            )
            input_type = MutationRequest
            output_type = str

            def resources(self, value):
                return frozenset({ResourceReference("memory-scope", value.target)})

            def precondition(self, context, value):
                return PreconditionCheck.pass_()

            def execute(self, context, value):
                calls["count"] += 1  # The modeled mutation may already have happened.
                raise RuntimeError("acknowledgement lost after effect")

            def fingerprint(self, value):
                return canonical_fingerprint(value)

            def result_reference(self, output):
                return output

        handler = UncertainMutationHandler()
        registry = ActionRegistry().register(handler)
        dispatcher = ActionDispatcher(registry, InMemoryActionExecutionLedger())
        principal = ActionPrincipal(
            "writer", frozenset({CapabilityGrant.all(Capability.MEMORY_UPDATE_WORKING)})
        )
        context = ActionContext("exec", "corr", principal, NOW, "unknown-outcome-key")
        first = dispatcher.dispatch(handler.descriptor.id, context, MutationRequest("scope-1"))
        second = dispatcher.dispatch(handler.descriptor.id, context, MutationRequest("scope-1"))
        self.assertEqual(ActionStatus.FAILED, first.status)
        self.assertEqual(ActionFailureCode.UNKNOWN_OUTCOME, first.failure.code)
        self.assertTrue(first.failure.outcome_unknown)
        self.assertEqual(ActionFailureCode.UNKNOWN_OUTCOME, second.failure.code)
        self.assertEqual(1, calls["count"])

    def test_episode_action_only_records_unverified_learning_and_is_idempotent(self) -> None:
        scope = MemoryScopeId("exec:episode-action")
        service = EpisodicMemoryService(InMemoryEpisodeRepository(), timedelta(days=30))
        handler = RecordEpisodeHandler(service, scope)
        registry = ActionRegistry().register(handler)
        dispatcher = ActionDispatcher(registry, InMemoryActionExecutionLedger())
        principal = ActionPrincipal(
            "learner", frozenset({CapabilityGrant.all(Capability.MEMORY_RECORD_EPISODE)})
        )
        now = NOW + timedelta(minutes=10)
        context = ActionContext("exec", "corr", principal, now, "episode-idem-1")
        source = EvidenceReference("simulator-snapshot", "snapshot-v1")
        value = RecordEpisodeInput(
            scope,
            "Recovery episode",
            "Inventory was reserved in the simulator.",
            EpisodeOutcome.SUCCESS,
            NOW,
            NOW + timedelta(minutes=5),
            (EntityReference("customer-order", "SO-100"),),
            (
                EpisodeEvent(
                    "RESERVED", "Ten units reserved.", NOW + timedelta(minutes=4), (source,)
                ),
            ),
            (source,),
            ProvenanceSource.SIMULATOR,
            "snapshot-v1",
            NOW + timedelta(minutes=4),
            "1",
        )
        first = dispatcher.dispatch(handler.descriptor.id, context, value)
        duplicate = dispatcher.dispatch(handler.descriptor.id, context, value)
        self.assertEqual(ActionStatus.SUCCEEDED, first.status)
        self.assertEqual(ActionStatus.ALREADY_COMPLETED, duplicate.status)
        self.assertEqual(EpisodeStatus.RECORDED, first.value.status)
        self.assertIsNone(first.value.verified_at)

    def test_semantic_and_procedural_agent_actions_only_propose_or_stage(self) -> None:
        scope = MemoryScopeId("exec:learning-action")
        semantic_service = SemanticMemoryService(InMemorySemanticFactRepository())
        semantic_handler = ProposeSemanticFactHandler(semantic_service, scope)
        semantic_registry = ActionRegistry().register(semantic_handler)
        semantic_dispatcher = ActionDispatcher(semantic_registry, InMemoryActionExecutionLedger())
        provenance = Provenance(ProvenanceSource.MODEL_DERIVED, "model-1", NOW, NOW)
        fact = SemanticFact.proposed(
            scope,
            EntityReference("supplier", "SUP-1"),
            "estimated_lead_time_days",
            "5",
            NOW,
            None,
            provenance,
        )
        semantic_principal = ActionPrincipal(
            "agent",
            frozenset({CapabilityGrant.all(Capability.MEMORY_PROPOSE_SEMANTIC_FACT)}),
        )
        semantic_result = semantic_dispatcher.dispatch(
            semantic_handler.descriptor.id,
            ActionContext(
                "exec", "corr", semantic_principal, NOW + timedelta(minutes=1), "fact-proposal"
            ),
            ProposeSemanticFactInput(fact),
        )
        self.assertEqual(ActionStatus.SUCCEEDED, semantic_result.status)
        self.assertEqual("PROPOSED", semantic_result.value.status.value)
        self.assertEqual(
            (),
            semantic_service.retrieve_current(
                SemanticFactQuery(
                    scope,
                    fact.entity,
                    fact.predicate,
                    NOW,
                    NOW + timedelta(minutes=2),
                )
            ),
        )

        procedural_service = ProceduralMemoryService(InMemoryProceduralMemoryRepository())
        procedure = ProcedureVersion.draft(
            scope,
            "supplier-recovery",
            1,
            ProcedureKind.RUNBOOK,
            "Recovery steps",
            ProcedureArtifactReference("https://example.test/runbooks/recovery.md", "b" * 64),
            provenance,
            NOW,
            "agent",
        )
        procedure_handler = StageProcedureHandler(procedural_service, scope)
        procedure_registry = ActionRegistry().register(procedure_handler)
        procedure_dispatcher = ActionDispatcher(procedure_registry, InMemoryActionExecutionLedger())
        procedure_principal = ActionPrincipal(
            "agent",
            frozenset({CapabilityGrant.all(Capability.MEMORY_STAGE_PROCEDURE)}),
        )
        staged = procedure_dispatcher.dispatch(
            procedure_handler.descriptor.id,
            ActionContext(
                "exec", "corr", procedure_principal, NOW + timedelta(minutes=1), "procedure-stage"
            ),
            StageProcedureInput(procedure),
        )
        self.assertEqual(ActionStatus.SUCCEEDED, staged.status)
        self.assertEqual(ProcedureStatus.DRAFT, staged.value.status)
        self.assertIsNone(procedural_service.active(scope, "supplier-recovery"))

    def test_memory_catalog_registers_distinct_coala_action_responsibilities(self) -> None:
        scope = MemoryScopeId("exec:catalog")
        working_repository = InMemoryWorkingMemoryRepository()
        episodic_repository = InMemoryEpisodeRepository()
        semantic_repository = InMemorySemanticFactRepository()
        procedural_repository = InMemoryProceduralMemoryRepository()
        working = WorkingMemoryService(working_repository, timedelta(hours=1))
        episodic = EpisodicMemoryService(episodic_repository, timedelta(days=30))
        semantic = SemanticMemoryService(semantic_repository)
        procedural = ProceduralMemoryService(procedural_repository)
        retrieval = MemoryRetrievalService(
            working_repository,
            episodic_repository,
            semantic_repository,
            procedural_repository,
        )
        registry = register_memory_actions(
            ActionRegistry(),
            working,
            retrieval,
            episodic,
            semantic,
            procedural,
            scope,
        )
        identifiers = {descriptor.id.value for descriptor in registry.descriptors()}
        self.assertIn("memory.working.put", identifiers)
        self.assertIn("memory.retrieve", identifiers)
        self.assertIn("coala.memory.episode.record", identifiers)
        self.assertIn("coala.memory.semantic.propose", identifiers)
        self.assertIn("coala.memory.procedural.stage", identifiers)
        self.assertNotIn("coala.memory.semantic.activate", identifiers)
        self.assertNotIn("coala.memory.procedural.activate", identifiers)

    def test_reasoning_provider_cannot_cite_unsupplied_evidence(self) -> None:
        supplied = EvidenceReference("snapshot", "world-v0")
        fabricated = EvidenceReference("purchase-order", "PO-NOT-SUPPLIED")

        class Provider:
            def assess(self, request):
                return ReasoningAssessment(
                    "Supplier is delayed.", ("Capacity is constrained.",), (fabricated,), 0.7
                )

        handler = ReasoningActionHandler(Provider())
        registry = ActionRegistry().register(handler)
        dispatcher = ActionDispatcher(registry, InMemoryActionExecutionLedger())
        principal = ActionPrincipal(
            "reasoner", frozenset({CapabilityGrant.all(Capability.REASONING_INVOKE)})
        )
        context = ActionContext("exec", "corr", principal, NOW)
        result = dispatcher.dispatch(
            handler.descriptor.id, context, ReasoningRequest("Assess supplier risk", (supplied,))
        )
        self.assertEqual(ActionStatus.FAILED, result.status)
        self.assertEqual(ActionFailureCode.INVALID_INPUT, result.failure.code)


if __name__ == "__main__":
    unittest.main()
