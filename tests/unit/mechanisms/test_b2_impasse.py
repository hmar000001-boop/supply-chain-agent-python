from datetime import timedelta

import pytest

from supply_chain_agent.mechanisms.b2 import (
    ChildCapability,
    ChildResolutionResult,
    DeterministicImpasseDetector,
    ImpasseCaseStatus,
    ImpasseResolutionService,
    ImpasseSeverity,
    ImpasseSignal,
    ImpasseType,
    InMemoryImpasseCaseRepository,
    ParentContextSnapshot,
    ResolutionDisposition,
    ResolutionFinding,
)
from supply_chain_agent.memory.common import EvidenceReference, MemoryScopeId
from tests.support.scenarios import NOW

SCOPE = MemoryScopeId("b2-scope")
PARENT = ParentContextSnapshot(SCOPE, "request-42", 7, "a" * 64)
READ_CAPABILITIES = frozenset(
    {
        ChildCapability.MEMORY_RETRIEVE,
        ChildCapability.REASONING_INVOKE,
        ChildCapability.SUPPLIER_READ,
        ChildCapability.INVENTORY_READ,
    }
)


def signal(severity=ImpasseSeverity.MEDIUM, evidence_id="evidence-1"):
    return ImpasseSignal(
        ImpasseType.MISSING_CONFIRMATION,
        severity,
        "supplier:SUP-1",
        "supplier capacity confirmation missing",
        (EvidenceReference("supplier-record", evidence_id),),
        NOW,
    )


def opened_case(maximum=2):
    service = ImpasseResolutionService(InMemoryImpasseCaseRepository())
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
        maximum,
    )
    return service, opened


def result(
    case_id="case-1",
    parent=PARENT,
    disposition=ResolutionDisposition.EVIDENCE_CONFIRMED,
    at=NOW + timedelta(minutes=2),
):
    findings = (
        ResolutionFinding(
            "supplier record confirms the capacity window",
            (EvidenceReference("supplier-record", "confirmed-window-1"),),
        ),
    )
    return ChildResolutionResult(
        case_id,
        parent.request_id,
        parent.working_memory_version,
        parent.objective_fingerprint,
        disposition,
        findings if disposition != ResolutionDisposition.UNRESOLVED else (),
        ("supplier confirmation was checked",),
        at,
    )


def test_detector_consolidates_duplicate_impasses_and_retains_all_evidence():
    detected = DeterministicImpasseDetector().consolidate(
        (signal(ImpasseSeverity.LOW, "e1"), signal(ImpasseSeverity.CRITICAL, "e2"))
    )
    assert len(detected) == 1
    assert detected[0].severity == ImpasseSeverity.CRITICAL
    assert {item.evidence_id for item in detected[0].evidence} == {"e1", "e2"}


def test_child_capabilities_cannot_exceed_parent_grant():
    with pytest.raises(PermissionError, match="exceed"):
        ImpasseResolutionService(InMemoryImpasseCaseRepository()).open(
            "case-x",
            SCOPE,
            "execution-1",
            PARENT,
            signal(),
            {ChildCapability.MEMORY_RETRIEVE},
            {ChildCapability.SUPPLIER_READ},
            NOW,
            NOW + timedelta(minutes=5),
            2,
        )


def test_child_only_has_typed_read_and_reasoning_capabilities():
    assert not any(
        "WRITE" in capability.value or "ACTION" in capability.value
        for capability in ChildCapability
    )
    service, opened = opened_case()
    started = service.start(opened.id, opened.version, NOW + timedelta(seconds=1))
    with pytest.raises(PermissionError, match="exceeds"):
        service.record_child_action(
            started.id, started.version, ChildCapability.QUALITY_READ, NOW + timedelta(seconds=2)
        )


def test_child_action_budget_is_enforced():
    service, opened = opened_case(maximum=1)
    started = service.start(opened.id, opened.version, NOW + timedelta(seconds=1))
    used = service.record_child_action(
        started.id, started.version, ChildCapability.MEMORY_RETRIEVE, NOW + timedelta(seconds=2)
    )
    with pytest.raises(RuntimeError, match="budget exhausted"):
        service.record_child_action(
            used.id, used.version, ChildCapability.REASONING_INVOKE, NOW + timedelta(seconds=3)
        )


def test_positive_child_findings_apply_only_to_exact_current_parent_snapshot():
    service, opened = opened_case()
    started = service.start(opened.id, opened.version, NOW + timedelta(seconds=1))
    resolved = service.resolve(
        started.id, started.version, result(), PARENT, NOW + timedelta(minutes=3)
    )
    assert resolved.status == ImpasseCaseStatus.RESOLVED
    assert resolved.result.findings[0].evidence


def test_stale_parent_version_rejects_child_result():
    service, opened = opened_case()
    started = service.start(opened.id, opened.version, NOW + timedelta(seconds=1))
    stale_parent = ParentContextSnapshot(SCOPE, "request-42", 8, PARENT.objective_fingerprint)
    with pytest.raises(RuntimeError, match="parent changed"):
        service.resolve(
            started.id, started.version, result(), stale_parent, NOW + timedelta(minutes=3)
        )


def test_unresolved_child_result_escalates_instead_of_fabricating_success():
    service, opened = opened_case()
    started = service.start(opened.id, opened.version, NOW + timedelta(seconds=1))
    escalated = service.resolve(
        started.id,
        started.version,
        result(disposition=ResolutionDisposition.UNRESOLVED),
        PARENT,
        NOW + timedelta(minutes=3),
    )
    assert escalated.status == ImpasseCaseStatus.ESCALATED


def test_expired_case_cannot_be_resolved_or_reopened():
    service, opened = opened_case()
    expired = service.expire(opened.id, opened.version, NOW + timedelta(minutes=10))
    assert expired.status == ImpasseCaseStatus.EXPIRED
    with pytest.raises(RuntimeError):
        service.start(expired.id, expired.version, NOW + timedelta(minutes=11))


def test_child_result_identity_must_match_case_and_parent():
    service, opened = opened_case()
    started = service.start(opened.id, opened.version, NOW + timedelta(seconds=1))
    with pytest.raises(PermissionError, match="does not match"):
        service.resolve(
            started.id,
            started.version,
            result(case_id="other-case"),
            PARENT,
            NOW + timedelta(minutes=3),
        )
