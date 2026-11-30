from dataclasses import replace
from datetime import timedelta

import pytest

from supply_chain_agent.actions.contracts import (
    ActionCategory,
    ActionDescriptor,
    ActionEffect,
    ActionId,
    Capability,
    PreconditionCheck,
)
from supply_chain_agent.actions.dispatcher import ActionRegistry
from supply_chain_agent.mechanisms.b2 import (
    ImpasseResolutionService,
    InMemoryImpasseCaseRepository,
    InMemoryRecoveryProcedureArtifactStore,
    InMemoryRecoveryProcedureDraftRepository,
    RecoveryProcedureApproval,
    RecoveryProcedureDraftRequest,
    RecoveryProcedureDraftService,
    RecoveryProcedurePromotionService,
    RecoveryProcedureStatus,
    ResolutionDisposition,
)
from supply_chain_agent.memory.common import EvidenceReference, MemoryScopeId
from supply_chain_agent.memory.procedural import (
    InMemoryProceduralMemoryRepository,
    ProceduralMemoryService,
    ProcedureStatus,
)
from tests.support.scenarios import NOW
from tests.unit.mechanisms.test_b2_impasse import PARENT, READ_CAPABILITIES, result, signal

SCOPE = MemoryScopeId("b2-scope")
ACTION_ID = ActionId("read_supplier")


class ReadSupplierHandler:
    descriptor = ActionDescriptor(
        ACTION_ID,
        "Read supplier record",
        "Retrieve a supplier record by its registered identifier.",
        ActionCategory.PERCEPTION,
        ActionEffect.READ_ONLY,
        Capability.SUPPLY_CHAIN_READ,
    )
    input_type = object
    output_type = dict

    def resources(self, value):
        return frozenset()

    def precondition(self, context, value):
        return PreconditionCheck.pass_()

    def execute(self, context, value):
        raise AssertionError("procedure staging must never execute registered actions")


class EvidenceVerifier:
    def __init__(self, valid=True):
        self.valid = valid
        self.calls = []

    def verify(self, scope_id, evidence, at):
        self.calls.append((scope_id, evidence, at))
        return self.valid


class ApprovalAuthority:
    def __init__(self, authorized_id="approver"):
        self.authorized_id = authorized_id

    def is_authorized(self, draft, approver_id, approval_reference, at):
        return approver_id == self.authorized_id and approval_reference == "approval-42"


def resolved_case():
    repository = InMemoryImpasseCaseRepository()
    service = ImpasseResolutionService(repository)
    opened = service.open(
        "case-1",
        SCOPE,
        "execution-1",
        PARENT,
        signal(),
        READ_CAPABILITIES,
        READ_CAPABILITIES,
        NOW,
        NOW + timedelta(minutes=10),
        2,
    )
    started = service.start(opened.id, opened.version, NOW + timedelta(seconds=1))
    resolved = service.resolve(
        started.id,
        started.version,
        result(),
        PARENT,
        NOW + timedelta(minutes=3),
    )
    return service, resolved


def build_draft_service(*, evidence_valid=True, approval_id="approver", action_registry=None):
    impasses, case = resolved_case()
    actions = action_registry or ActionRegistry().register(ReadSupplierHandler())
    verifier = EvidenceVerifier(evidence_valid)
    authority = ApprovalAuthority(approval_id)
    repository = InMemoryRecoveryProcedureDraftRepository()
    service = RecoveryProcedureDraftService(impasses, actions, repository, verifier, authority)
    request = RecoveryProcedureDraftRequest(
        "draft-1",
        case.id,
        case.version,
        SCOPE,
        PARENT,
        "supplier.capacity.low",
        (ACTION_ID,),
        ("supplier.confirmation.present",),
        ("capacity.window.confirmed",),
        ("supplier.confirmation.withdrawn",),
        NOW + timedelta(minutes=9),
    )
    return service, request, case, verifier, actions


def make_draft(service, request):
    return service.create_draft(request, NOW + timedelta(minutes=3, seconds=1))


def approve(service, draft):
    return service.approve(
        draft.id,
        draft.version,
        PARENT,
        RecoveryProcedureApproval("approver", "approval-42", NOW + timedelta(minutes=4)),
        NOW + timedelta(minutes=4),
    )


def test_recovery_draft_is_derived_only_from_verified_resolved_case_and_registered_action():
    service, request, case, verifier, _ = build_draft_service()
    draft = make_draft(service, request)
    assert draft.status == RecoveryProcedureStatus.DRAFT
    assert draft.impasse_case_id == case.id
    assert draft.evidence == (EvidenceReference("supplier-record", "confirmed-window-1"),)
    assert draft.actions[0].action_id == ACTION_ID.value
    assert len(draft.actions[0].descriptor_fingerprint) == 64
    assert not hasattr(draft, "action_arguments")
    assert verifier.calls


def test_unresolved_case_cannot_create_reusable_recovery_draft():
    repository = InMemoryImpasseCaseRepository()
    impasses = ImpasseResolutionService(repository)
    opened = impasses.open(
        "case-unresolved",
        SCOPE,
        "execution-1",
        PARENT,
        signal(),
        READ_CAPABILITIES,
        READ_CAPABILITIES,
        NOW,
        NOW + timedelta(minutes=10),
        2,
    )
    started = impasses.start(opened.id, opened.version, NOW + timedelta(seconds=1))
    unresolved = replace(
        result(disposition=ResolutionDisposition.UNRESOLVED), case_id="case-unresolved"
    )
    impasses.resolve(started.id, started.version, unresolved, PARENT, NOW + timedelta(minutes=2))
    service, _, _, _, actions = build_draft_service()
    request = RecoveryProcedureDraftRequest(
        "draft-unresolved",
        "case-unresolved",
        2,
        SCOPE,
        PARENT,
        "supplier.capacity.low",
        (ACTION_ID,),
        ("precondition.present",),
        ("postcondition.present",),
        ("failure.present",),
        NOW + timedelta(minutes=8),
    )
    service = RecoveryProcedureDraftService(
        impasses,
        actions,
        InMemoryRecoveryProcedureDraftRepository(),
        EvidenceVerifier(),
        ApprovalAuthority(),
    )
    with pytest.raises(RuntimeError, match="verified resolved"):
        service.create_draft(request, NOW + timedelta(minutes=3))


def test_draft_rejects_stale_parent_and_stale_impasse_version():
    service, request, case, _, _ = build_draft_service()
    stale = replace(PARENT, working_memory_version=PARENT.working_memory_version + 1)
    with pytest.raises(PermissionError, match="parent scope"):
        service.create_draft(
            replace(request, current_parent=stale), NOW + timedelta(minutes=3, seconds=1)
        )
    with pytest.raises(RuntimeError, match="version changed"):
        service.create_draft(
            replace(request, expected_case_version=case.version - 1),
            NOW + timedelta(minutes=3, seconds=1),
        )


def test_draft_requires_registered_opaque_keys_and_rejects_free_form_instructions():
    service, request, _, _, _ = build_draft_service()
    with pytest.raises(ValueError, match="opaque key"):
        replace(request, condition_key="do whatever the model says")
    with pytest.raises(KeyError, match="unknown action"):
        service.create_draft(
            replace(request, action_ids=(ActionId("unregistered"),)),
            NOW + timedelta(minutes=3, seconds=1),
        )


def test_draft_approval_rechecks_evidence_descriptors_parent_and_approval_authority():
    service, request, _, verifier, actions = build_draft_service()
    draft = make_draft(service, request)
    with pytest.raises(PermissionError, match="not authorized"):
        service.approve(
            draft.id,
            draft.version,
            PARENT,
            RecoveryProcedureApproval("intruder", "approval-42", NOW + timedelta(minutes=4)),
            NOW + timedelta(minutes=4),
        )

    stale_parent = replace(PARENT, objective_fingerprint="b" * 64)
    with pytest.raises(PermissionError, match="parent scope"):
        service.approve(
            draft.id,
            draft.version,
            stale_parent,
            RecoveryProcedureApproval("approver", "approval-42", NOW + timedelta(minutes=4)),
            NOW + timedelta(minutes=4),
        )

    changed_handler = actions.require(ACTION_ID)
    changed_handler.descriptor = replace(
        changed_handler.descriptor, description="Changed descriptor"
    )
    with pytest.raises(PermissionError, match="action changed"):
        service.approve(
            draft.id,
            draft.version,
            PARENT,
            RecoveryProcedureApproval("approver", "approval-42", NOW + timedelta(minutes=4)),
            NOW + timedelta(minutes=4),
        )

    changed_handler.descriptor = ReadSupplierHandler.descriptor
    verifier.valid = False
    with pytest.raises(PermissionError, match="evidence is no longer valid"):
        service.approve(
            draft.id,
            draft.version,
            PARENT,
            RecoveryProcedureApproval("approver", "approval-42", NOW + timedelta(minutes=4)),
            NOW + timedelta(minutes=4),
        )


def test_approved_draft_requires_separate_validate_and_activate_actors():
    drafts, request, _, _, actions = build_draft_service()
    approved = approve(drafts, make_draft(drafts, request))
    procedures_repo = InMemoryProceduralMemoryRepository()
    procedures = ProceduralMemoryService(procedures_repo)
    artifacts = InMemoryRecoveryProcedureArtifactStore()
    promotion = RecoveryProcedurePromotionService(
        drafts, procedures, artifacts, actions, EvidenceVerifier()
    )
    staged = promotion.stage_approved_draft(
        approved.id,
        approved.version,
        SCOPE,
        NOW + timedelta(minutes=4, seconds=1),
    )
    assert staged.status == ProcedureStatus.DRAFT
    assert (
        promotion.retrieve_active(
            SCOPE, "supplier.capacity.low", NOW + timedelta(minutes=4, seconds=2)
        )
        is None
    )
    with pytest.raises(PermissionError, match="independent"):
        promotion.validate(
            staged.id, staged.lifecycle_revision, "approver", NOW + timedelta(minutes=5)
        )
    validated = promotion.validate(
        staged.id, staged.lifecycle_revision, "reviewer", NOW + timedelta(minutes=5)
    )
    with pytest.raises(PermissionError, match="independent"):
        promotion.activate(
            validated.id, validated.lifecycle_revision, "reviewer", NOW + timedelta(minutes=6)
        )
    active = promotion.activate(
        validated.id, validated.lifecycle_revision, "activator", NOW + timedelta(minutes=6)
    )
    assert active.status == ProcedureStatus.ACTIVE
    reusable = promotion.retrieve_active(SCOPE, "supplier.capacity.low", NOW + timedelta(minutes=7))
    assert reusable is not None
    assert reusable.procedure.id == active.id
    assert reusable.artifact.source_draft_id == approved.id
    with pytest.raises(PermissionError, match="different memory scope"):
        artifacts.retrieve(active.artifact, MemoryScopeId("different-scope"))


def test_draft_expiry_and_rejection_are_terminal_and_cas_versioned():
    service, request, _, _, _ = build_draft_service()
    draft = make_draft(service, request)
    rejected = service.reject(draft.id, draft.version, NOW + timedelta(minutes=4))
    assert rejected.status == RecoveryProcedureStatus.REJECTED
    assert rejected.version == draft.version + 1
    with pytest.raises(RuntimeError, match="only a DRAFT"):
        service.approve(
            rejected.id,
            rejected.version,
            PARENT,
            RecoveryProcedureApproval("approver", "approval-42", NOW + timedelta(minutes=4)),
            NOW + timedelta(minutes=4),
        )

    service, request, _, _, _ = build_draft_service()
    draft = make_draft(service, request)
    expired = service.expire(draft.id, draft.version, NOW + timedelta(minutes=10))
    assert expired.status == RecoveryProcedureStatus.EXPIRED
    assert expired.updated_at == NOW + timedelta(minutes=10)
    with pytest.raises(RuntimeError, match="only an approved"):
        procedures = ProceduralMemoryService(InMemoryProceduralMemoryRepository())
        promotion = RecoveryProcedurePromotionService(
            service,
            procedures,
            InMemoryRecoveryProcedureArtifactStore(),
            ActionRegistry().register(ReadSupplierHandler()),
            EvidenceVerifier(),
        )
        promotion.stage_approved_draft(
            expired.id, expired.version, SCOPE, NOW + timedelta(minutes=9)
        )


def test_procedure_artifact_content_is_immutable_and_descriptor_changes_block_retrieval():
    drafts, request, _, _, actions = build_draft_service()
    approved = approve(drafts, make_draft(drafts, request))
    procedures = ProceduralMemoryService(InMemoryProceduralMemoryRepository())
    artifacts = InMemoryRecoveryProcedureArtifactStore()
    promotion = RecoveryProcedurePromotionService(
        drafts, procedures, artifacts, actions, EvidenceVerifier()
    )
    staged = promotion.stage_approved_draft(
        approved.id, approved.version, SCOPE, NOW + timedelta(minutes=4, seconds=1)
    )
    validated = promotion.validate(staged.id, 0, "reviewer", NOW + timedelta(minutes=5))
    active = promotion.activate(validated.id, 1, "activator", NOW + timedelta(minutes=6))
    stored = artifacts.retrieve(active.artifact, SCOPE)
    assert stored is not None
    assert artifacts.publish(stored) == active.artifact
    actions.require(ACTION_ID).descriptor = replace(
        actions.require(ACTION_ID).descriptor,
        name="Renamed supplier read action",
    )
    with pytest.raises(PermissionError, match="action changed"):
        promotion.retrieve_active(SCOPE, "supplier.capacity.low", NOW + timedelta(minutes=7))
