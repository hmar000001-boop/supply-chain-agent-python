from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

from supply_chain_agent.actions.contracts import ActionEffect, Capability
from supply_chain_agent.mechanisms.b2.procedures import (
    RecoveryProcedureArtifact,
    RegisteredRecoveryActionReference,
)
from supply_chain_agent.memory.common import EvidenceReference, MemoryScopeId
from supply_chain_agent.persistence.postgres_mechanisms import _decode_recovery_procedure_artifact


def make_artifact() -> RecoveryProcedureArtifact:
    return RecoveryProcedureArtifact(
        format_version=1,
        source_draft_id="recovery-draft-unit-1",
        scope_id=MemoryScopeId("execution:artifact-codec-test"),
        condition_key="supplier.capacity.verify",
        objective_fingerprint="c" * 64,
        actions=(
            RegisteredRecoveryActionReference(
                "simulator.reserve_inventory",
                Capability.SUPPLY_CHAIN_SIMULATE,
                ActionEffect.DOMAIN_WRITE,
                "a" * 64,
            ),
        ),
        precondition_keys=("inventory.available",),
        expected_postcondition_keys=("inventory.reserved",),
        failure_condition_keys=("inventory.insufficient",),
        evidence=(EvidenceReference("supplier-record", "record-1"),),
        source_fingerprint="f" * 64,
        approved_by="independent-approver",
        approval_reference="approval-record-1",
        approved_at=datetime(2026, 2, 10, 10, 1, tzinfo=UTC),
    )


def test_recovery_artifact_decoder_round_trips_canonical_evidence_pairs() -> None:
    artifact = make_artifact()

    restored = _decode_recovery_procedure_artifact(artifact.canonical_bytes())

    assert restored == artifact
    assert restored.canonical_bytes() == artifact.canonical_bytes()


def test_recovery_artifact_decoder_rejects_noncanonical_evidence_objects() -> None:
    document = json.loads(make_artifact().canonical_bytes())
    document["evidence"] = [{"evidenceType": "supplier-record", "evidenceId": "record-1"}]
    payload = json.dumps(document, sort_keys=True, separators=(",", ":")).encode("utf-8")

    with pytest.raises(ValueError, match=r"canonical \[evidence_type, evidence_id\] pairs"):
        _decode_recovery_procedure_artifact(payload)
