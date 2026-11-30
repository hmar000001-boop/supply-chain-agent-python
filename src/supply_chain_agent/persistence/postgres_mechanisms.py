"""Scope-bound PostgreSQL adapters for durable Fan & Lan mechanism records."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

from ..mechanisms.b1 import B1MemoryCandidateReference, B1MemoryFeatureState, MechanismVersionError
from ..mechanisms.b2.procedures import (
    ProcedureArtifactReference,
    RecoveryProcedureArtifact,
    RecoveryProcedureDraft,
)
from ..mechanisms.b3 import (
    ConsumerReceiptStatus,
    DownstreamOutcomeEvidence,
    WorkspaceReceiptEvidence,
)
from ..mechanisms.b4 import IntentionTransition, RecoveryIntention, RecoveryIntentionId
from ..mechanisms.b6 import CalibrationProfileStatus, UncertaintyCalibrationProfile
from ..memory.common import MemoryScopeId
from .codec import dumps, loads
from .errors import PersistenceConflict, ScopeMismatchError

def _scope(expected: str, actual: MemoryScopeId) -> None:
    if expected != actual.value:
        raise ScopeMismatchError("mechanism record belongs to a different persistence scope")


def _value(row: Any) -> Any:
    return loads(row)


class PostgresB1MemoryFeatureRepository:
    def __init__(self, pool: Any, scope_id: MemoryScopeId) -> None:
        self._pool = pool
        self._scope_id = scope_id.value

    def find(self, reference: B1MemoryCandidateReference) -> B1MemoryFeatureState | None:
        _scope(self._scope_id, reference.scope_id)
        with self._pool.connection() as connection, connection.cursor() as cursor:
            cursor.execute(
                """SELECT payload FROM b1_memory_feature_state WHERE scope_id=%s AND memory_kind=%s
                   AND memory_item_id=%s AND memory_item_version=%s""",
                (
                    reference.scope_id.value,
                    reference.kind.value,
                    reference.item_id,
                    reference.item_version,
                ),
            )
            row = cursor.fetchone()
        return _value(row[0]) if row else None

    def save_new(self, state: B1MemoryFeatureState) -> None:
        ref = state.reference
        _scope(self._scope_id, ref.scope_id)
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                """INSERT INTO b1_memory_feature_state
                   (scope_id,memory_kind,memory_item_id,memory_item_version,revision,payload,
                   updated_at)
                   VALUES (%s,%s,%s,%s,%s,%s::jsonb,%s) ON CONFLICT DO NOTHING RETURNING
                   revision""",
                (
                    ref.scope_id.value,
                    ref.kind.value,
                    ref.item_id,
                    ref.item_version,
                    state.revision,
                    dumps(state),
                    state.updated_at,
                ),
            )
            if cursor.fetchone() is None:
                raise MechanismVersionError("B1 feature state already exists")

    def compare_and_set(
        self,
        reference: B1MemoryCandidateReference,
        expected_revision: int,
        replacement: B1MemoryFeatureState,
    ) -> bool:
        _scope(self._scope_id, reference.scope_id)
        if replacement.reference != reference or replacement.revision != expected_revision + 1:
            raise ValueError(
                "B1 replacement must preserve identity and advance exactly one revision"
            )
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                """UPDATE b1_memory_feature_state SET revision=%s,payload=%s::jsonb,updated_at=%s
                   WHERE scope_id=%s AND memory_kind=%s AND memory_item_id=%s AND
                   memory_item_version=%s
                     AND revision=%s RETURNING revision""",
                (
                    replacement.revision,
                    dumps(replacement),
                    replacement.updated_at,
                    reference.scope_id.value,
                    reference.kind.value,
                    reference.item_id,
                    reference.item_version,
                    expected_revision,
                ),
            )
            return cursor.fetchone() is not None


class PostgresRecoveryProcedureDraftRepository:
    def __init__(self, pool: Any, scope_id: MemoryScopeId) -> None:
        self._pool = pool
        self._scope_id = scope_id.value

    def save_new(self, draft: RecoveryProcedureDraft) -> None:
        _scope(self._scope_id, draft.scope_id)
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                """INSERT INTO b2_recovery_procedure_draft
                   (scope_id,draft_id,version,status,expires_at,payload,created_at,updated_at)
                   VALUES (%s,%s,%s,%s,%s,%s::jsonb,%s,%s) ON CONFLICT DO NOTHING RETURNING
                   draft_id""",
                (
                    self._scope_id,
                    draft.id,
                    draft.version,
                    draft.status.value,
                    draft.expires_at,
                    dumps(draft),
                    draft.created_at,
                    draft.updated_at,
                ),
            )
            if cursor.fetchone() is None:
                raise PersistenceConflict("B2 recovery procedure draft already exists")

    def find_by_id(self, draft_id: str) -> RecoveryProcedureDraft | None:
        with self._pool.connection() as connection, connection.cursor() as cursor:
            cursor.execute(
                "SELECT payload FROM b2_recovery_procedure_draft WHERE scope_id=%s AND draft_id=%s",
                (self._scope_id, draft_id),
            )
            row = cursor.fetchone()
        return _value(row[0]) if row else None

    def compare_and_set(
        self, draft_id: str, expected_version: int, replacement: RecoveryProcedureDraft
    ) -> bool:
        _scope(self._scope_id, replacement.scope_id)
        if replacement.id != draft_id or replacement.version != expected_version + 1:
            raise ValueError("recovery draft CAS must preserve identity and advance one version")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                """UPDATE b2_recovery_procedure_draft SET version=%s,status=%s,expires_at=%s,
                   updated_at=%s,payload=%s::jsonb WHERE scope_id=%s AND draft_id=%s AND version=%s
                   RETURNING draft_id""",
                (
                    replacement.version,
                    replacement.status.value,
                    replacement.expires_at,
                    replacement.updated_at,
                    dumps(replacement),
                    self._scope_id,
                    draft_id,
                    expected_version,
                ),
            )
            return cursor.fetchone() is not None


class PostgresRecoveryProcedureArtifactStore:
    """Immutable content-addressed B2 artifacts stored as canonical bytes."""

    def __init__(self, pool: Any) -> None:
        self._pool = pool

    def publish(self, artifact: RecoveryProcedureArtifact) -> ProcedureArtifactReference:
        payload = artifact.canonical_bytes()
        digest = hashlib.sha256(payload).hexdigest()
        uri = f"urn:sha256:{digest}"
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                """INSERT INTO b2_recovery_procedure_artifact
                   (artifact_sha256,artifact_location,scope_id,payload)
                   VALUES (%s,%s,%s,%s) ON CONFLICT (artifact_sha256) DO NOTHING RETURNING
                   artifact_sha256""",
                (digest, uri, artifact.scope_id.value, payload),
            )
            inserted = cursor.fetchone()
            if inserted is None:
                cursor.execute(
                    (
                        "SELECT artifact_location,scope_id,payload FROM "
                        "b2_recovery_procedure_artifact WHERE artifact_sha256=%s FOR UPDATE"
                    ),
                    (digest,),
                )
                existing = cursor.fetchone()
                if (
                    existing is None
                    or bytes(existing[2]) != payload
                    or existing[1] != artifact.scope_id.value
                ):
                    raise PersistenceConflict(
                        "B2 artifact digest conflicts with stored content or scope"
                    )
                if existing[0] != uri:
                    raise PersistenceConflict("B2 artifact URI does not match its SHA-256 identity")
        return ProcedureArtifactReference(uri, digest)

    def retrieve(
        self, reference: ProcedureArtifactReference, expected_scope: MemoryScopeId
    ) -> RecoveryProcedureArtifact | None:
        parsed = urlparse(reference.uri)
        if parsed.scheme != "urn" or parsed.path != f"sha256:{reference.sha256}":
            raise ValueError("B2 artifact reference must use its content-addressed URN")
        with self._pool.connection() as connection, connection.cursor() as cursor:
            cursor.execute(
                (
                    "SELECT scope_id,payload FROM b2_recovery_procedure_artifact WHERE "
                    "artifact_sha256=%s"
                ),
                (reference.sha256,),
            )
            row = cursor.fetchone()
        if row is None:
            return None
        if row[0] != expected_scope.value:
            raise PermissionError("recovery artifact belongs to a different memory scope")
        payload = bytes(row[1])
        if hashlib.sha256(payload).hexdigest() != reference.sha256:
            raise RuntimeError("recovery artifact content hash mismatch")
        artifact = _decode_recovery_procedure_artifact(payload)
        if artifact.canonical_bytes() != payload:
            raise RuntimeError("B2 artifact canonical representation changed during decode")
        return artifact


def _decode_recovery_procedure_artifact(payload: bytes) -> RecoveryProcedureArtifact:
    """Decode the exact canonical wire shape emitted by RecoveryProcedureArtifact."""
    raw = json.loads(payload)
    from ..actions.contracts import ActionEffect, Capability
    from ..mechanisms.b2.procedures import RegisteredRecoveryActionReference
    from ..memory.common import EvidenceReference

    evidence_values = raw["evidence"]
    if not isinstance(evidence_values, list) or any(
        not isinstance(item, list)
        or len(item) != 2
        or not all(isinstance(part, str) and part.strip() for part in item)
        for item in evidence_values
    ):
        raise ValueError(
            "B2 artifact evidence must be canonical [evidence_type, evidence_id] pairs"
        )

    return RecoveryProcedureArtifact(
        format_version=raw["formatVersion"],
        source_draft_id=raw["sourceDraftId"],
        scope_id=MemoryScopeId(raw["scopeId"]),
        condition_key=raw["conditionKey"],
        objective_fingerprint=raw["objectiveFingerprint"],
        actions=tuple(
            RegisteredRecoveryActionReference(
                item["actionId"],
                Capability(item["requiredCapability"]),
                ActionEffect(item["effect"]),
                item["descriptorFingerprint"],
            )
            for item in raw["actions"]
        ),
        precondition_keys=tuple(raw["preconditionKeys"]),
        expected_postcondition_keys=tuple(raw["expectedPostconditionKeys"]),
        failure_condition_keys=tuple(raw["failureConditionKeys"]),
        evidence=tuple(EvidenceReference(item[0], item[1]) for item in evidence_values),
        source_fingerprint=raw["sourceFingerprint"],
        approved_by=raw["approvedBy"],
        approval_reference=raw["approvalReference"],
        approved_at=datetime.fromisoformat(raw["approvedAt"]),
    )


class PostgresB3OutcomeEvidenceRepository:
    def __init__(self, pool: Any, scope_id: MemoryScopeId) -> None:
        self._pool = pool
        self._scope_id = scope_id.value

    def append_receipt(self, receipt: WorkspaceReceiptEvidence) -> None:
        _scope(self._scope_id, receipt.scope_id)
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                """INSERT INTO b3_workspace_consumer_receipt
                   (scope_id,receipt_id,workspace_id,consumer_id,status,payload)
                   VALUES (%s,%s,%s,%s,%s,%s::jsonb) ON CONFLICT DO NOTHING RETURNING receipt_id""",
                (
                    self._scope_id,
                    receipt.receipt_id,
                    receipt.workspace_id,
                    receipt.consumer_id,
                    receipt.status.value,
                    dumps(receipt),
                ),
            )
            if cursor.fetchone() is not None:
                return
            cursor.execute(
                (
                    "SELECT payload FROM b3_workspace_consumer_receipt WHERE scope_id=%s AND "
                    "receipt_id=%s"
                ),
                (self._scope_id, receipt.receipt_id),
            )
            row = cursor.fetchone()
            if row is None or _value(row[0]) != receipt:
                raise PermissionError("receipt ID conflicts with previously recorded evidence")

    def find_receipt(
        self, scope_id: MemoryScopeId, receipt_id: str
    ) -> WorkspaceReceiptEvidence | None:
        _scope(self._scope_id, scope_id)
        with self._pool.connection() as connection, connection.cursor() as cursor:
            cursor.execute(
                (
                    "SELECT payload FROM b3_workspace_consumer_receipt WHERE scope_id=%s AND "
                    "receipt_id=%s"
                ),
                (self._scope_id, receipt_id),
            )
            row = cursor.fetchone()
        return _value(row[0]) if row else None

    def append_outcome(self, outcome: DownstreamOutcomeEvidence) -> None:
        _scope(self._scope_id, outcome.scope_id)
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                (
                    "SELECT payload FROM b3_workspace_consumer_receipt WHERE scope_id=%s AND "
                    "receipt_id=%s FOR UPDATE"
                ),
                (self._scope_id, outcome.receipt_id),
            )
            receipt_row = cursor.fetchone()
            if receipt_row is None:
                raise PermissionError("outcome requires an accepted durable consumer receipt")
            receipt = _value(receipt_row[0])
            if receipt.status != ConsumerReceiptStatus.ACCEPTED:
                raise PermissionError("outcome requires an accepted durable consumer receipt")
            fingerprint = receipt.consumed_candidate_fingerprints.get(outcome.candidate_id)
            if fingerprint != outcome.candidate_fingerprint:
                raise PermissionError("outcome is not bound to the exact consumed candidate")
            cursor.execute(
                """INSERT INTO b3_downstream_outcome
                   (scope_id,idempotency_key,receipt_id,candidate_id,candidate_fingerprint,signal,
                   payload)
                   VALUES (%s,%s,%s,%s,%s,%s,%s::jsonb) ON CONFLICT DO NOTHING RETURNING
                   idempotency_key""",
                (
                    self._scope_id,
                    outcome.idempotency_key,
                    outcome.receipt_id,
                    outcome.candidate_id,
                    outcome.candidate_fingerprint,
                    outcome.signal.value,
                    dumps(outcome),
                ),
            )
            if cursor.fetchone() is None:
                cursor.execute(
                    (
                        "SELECT payload FROM b3_downstream_outcome WHERE scope_id=%s AND "
                        "idempotency_key=%s"
                    ),
                    (self._scope_id, outcome.idempotency_key),
                )
                existing = cursor.fetchone()
                if existing is None or _value(existing[0]) != outcome:
                    raise PermissionError("outcome idempotency key conflicts with stored evidence")


class PostgresRecoveryIntentionRepository:
    def __init__(self, pool: Any, scope_id: MemoryScopeId) -> None:
        self._pool = pool
        self._scope_id = scope_id.value

    def save_new(self, intention: RecoveryIntention) -> None:
        _scope(self._scope_id, intention.scope_id)
        if intention.version != 0:
            raise ValueError("new B4 intention must start at version zero")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            self._insert_intention(cursor, intention)

    def save_new_with_transition(
        self, intention: RecoveryIntention, transition: IntentionTransition
    ) -> None:
        """Persist the initial intention and CREATED history event in one transaction."""
        _scope(self._scope_id, intention.scope_id)
        if intention.version != 0 or transition.from_version != -1 or transition.to_version != 0:
            raise ValueError(
                "initial B4 persistence requires version-zero intention and CREATED transition"
            )
        if (
            transition.intention_id != intention.id
            or transition.objective_fingerprint != intention.objective_fingerprint
        ):
            raise PermissionError("B4 CREATED transition does not match its intention")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            self._insert_intention(cursor, intention)
            _append_intention_transition(cursor, self._scope_id, transition)

    @staticmethod
    def _insert_intention(cursor: Any, intention: RecoveryIntention) -> None:
        cursor.execute(
            """INSERT INTO b4_recovery_intention
               (scope_id,intention_id,version,objective_fingerprint,status,payload,created_at,
               updated_at)
               VALUES (%s,%s,%s,%s,%s,%s::jsonb,%s,%s) ON CONFLICT DO NOTHING RETURNING
               intention_id""",
            (
                intention.scope_id.value,
                intention.id.value,
                intention.version,
                intention.objective_fingerprint,
                intention.status.value,
                dumps(intention),
                intention.created_at,
                intention.updated_at,
            ),
        )
        if cursor.fetchone() is None:
            raise PersistenceConflict("B4 intention already exists")

    def find_by_id(self, intention_id: RecoveryIntentionId) -> RecoveryIntention | None:
        with self._pool.connection() as connection, connection.cursor() as cursor:
            cursor.execute(
                "SELECT payload FROM b4_recovery_intention WHERE scope_id=%s AND intention_id=%s",
                (self._scope_id, intention_id.value),
            )
            row = cursor.fetchone()
        return _value(row[0]) if row else None

    def compare_and_set(
        self,
        intention_id: RecoveryIntentionId,
        expected_version: int,
        replacement: RecoveryIntention,
    ) -> bool:
        _scope(self._scope_id, replacement.scope_id)
        if replacement.id != intention_id or replacement.version != expected_version + 1:
            raise ValueError("invalid B4 intention replacement")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            return self._update_intention(cursor, intention_id, expected_version, replacement)

    def compare_and_set_with_transition(
        self,
        intention_id: RecoveryIntentionId,
        expected_version: int,
        replacement: RecoveryIntention,
        transition: IntentionTransition,
    ) -> bool:
        """Commit a B4 intention revision and its audit event atomically."""
        _scope(self._scope_id, replacement.scope_id)
        if replacement.id != intention_id or replacement.version != expected_version + 1:
            raise ValueError("invalid B4 intention replacement")
        if (
            transition.intention_id != intention_id
            or transition.from_version != expected_version
            or transition.to_version != replacement.version
            or transition.objective_fingerprint != replacement.objective_fingerprint
        ):
            raise PermissionError("B4 transition metadata does not match the intention revision")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            if not self._update_intention(cursor, intention_id, expected_version, replacement):
                return False
            _append_intention_transition(cursor, self._scope_id, transition)
            return True

    def _update_intention(
        self,
        cursor: Any,
        intention_id: RecoveryIntentionId,
        expected_version: int,
        replacement: RecoveryIntention,
    ) -> bool:
        cursor.execute(
            """UPDATE b4_recovery_intention SET version=%s,status=%s,payload=%s::jsonb,updated_at=%s
               WHERE scope_id=%s AND intention_id=%s AND version=%s
                 AND objective_fingerprint=%s RETURNING intention_id""",
            (
                replacement.version,
                replacement.status.value,
                dumps(replacement),
                replacement.updated_at,
                self._scope_id,
                intention_id.value,
                expected_version,
                replacement.objective_fingerprint,
            ),
        )
        return cursor.fetchone() is not None


def _append_intention_transition(
    cursor: Any, scope_id: str, transition: IntentionTransition
) -> IntentionTransition:
    if transition.to_version != transition.from_version + 1 or transition.from_version < -1:
        raise ValueError("B4 transition must advance exactly one version")
    cursor.execute(
        """SELECT version,objective_fingerprint FROM b4_recovery_intention
           WHERE scope_id=%s AND intention_id=%s FOR UPDATE""",
        (scope_id, transition.intention_id.value),
    )
    row = cursor.fetchone()
    if row is None or int(row[0]) < transition.to_version:
        raise PersistenceConflict("B4 transition is not backed by a persisted intention version")
    if str(row[1]).strip() != transition.objective_fingerprint:
        raise PermissionError("B4 transition changed the protected objective fingerprint")
    cursor.execute(
        """SELECT sequence,payload FROM b4_recovery_intention_history
           WHERE scope_id=%s AND intention_id=%s ORDER BY sequence DESC LIMIT 1""",
        (scope_id, transition.intention_id.value),
    )
    previous = cursor.fetchone()
    next_sequence = 1 if previous is None else int(previous[0]) + 1
    # One history entry corresponds to each version, including CREATED (-1 -> 0).
    if next_sequence != transition.to_version + 1:
        if previous is not None:
            prior_event = loads(previous[1])
            if prior_event == replace(transition, sequence=int(previous[0])):
                return prior_event
        raise PersistenceConflict(
            "B4 intention history contains a missing or out-of-order transition"
        )
    persisted = replace(transition, sequence=next_sequence)
    cursor.execute(
        """INSERT INTO b4_recovery_intention_history
           (scope_id,intention_id,sequence,from_version,to_version,occurred_at,payload)
           VALUES (%s,%s,%s,%s,%s,%s,%s::jsonb)""",
        (
            scope_id,
            persisted.intention_id.value,
            persisted.sequence,
            persisted.from_version,
            persisted.to_version,
            persisted.occurred_at,
            dumps(persisted),
        ),
    )
    return persisted


class PostgresIntentionTransitionRecorder:
    def __init__(self, pool: Any, scope_id: MemoryScopeId) -> None:
        self._pool = pool
        self._scope_id = scope_id.value

    def record(self, transition: IntentionTransition) -> None:
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            _append_intention_transition(cursor, self._scope_id, transition)

    def events(self, intention_id: RecoveryIntentionId) -> tuple[IntentionTransition, ...]:
        with self._pool.connection() as connection, connection.cursor() as cursor:
            cursor.execute(
                """SELECT payload FROM b4_recovery_intention_history
                   WHERE scope_id=%s AND intention_id=%s ORDER BY sequence""",
                (self._scope_id, intention_id.value),
            )
            return tuple(_value(row[0]) for row in cursor.fetchall())


class PostgresUncertaintyCalibrationRepository:
    def __init__(self, pool: Any, scope_id: MemoryScopeId) -> None:
        self._pool = pool
        self._scope_id = scope_id.value

    def save_new(self, profile: UncertaintyCalibrationProfile) -> None:
        _scope(self._scope_id, profile.scope_id)
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                """INSERT INTO b6_uncertainty_calibration_profile
                   (scope_id,profile_id,target_id,profile_version,status,
                   training_dataset_fingerprint,
                    validation_dataset_fingerprint,payload,created_at,updated_at)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s) ON CONFLICT DO NOTHING
                   RETURNING profile_id""",
                (
                    self._scope_id,
                    profile.id,
                    profile.target_id,
                    profile.version,
                    profile.status.value,
                    profile.training_dataset_fingerprint,
                    profile.validation_dataset_fingerprint,
                    dumps(profile),
                    profile.created_at,
                    profile.activated_at or profile.validated_at or profile.created_at,
                ),
            )
            if cursor.fetchone() is None:
                raise PersistenceConflict("B6 calibration profile already exists")

    def find_by_id(self, profile_id: str) -> UncertaintyCalibrationProfile | None:
        with self._pool.connection() as connection, connection.cursor() as cursor:
            cursor.execute(
                (
                    "SELECT payload FROM b6_uncertainty_calibration_profile WHERE scope_id=%s "
                    "AND profile_id=%s"
                ),
                (self._scope_id, profile_id),
            )
            row = cursor.fetchone()
        return _value(row[0]) if row else None

    def compare_and_set(
        self, profile_id: str, expected_version: int, replacement: UncertaintyCalibrationProfile
    ) -> bool:
        _scope(self._scope_id, replacement.scope_id)
        if replacement.id != profile_id or replacement.version != expected_version + 1:
            raise ValueError("invalid B6 calibration profile replacement")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                """UPDATE b6_uncertainty_calibration_profile SET profile_version=%s,status=%s,
                   validation_dataset_fingerprint=%s,payload=%s::jsonb,updated_at=%s
                   WHERE scope_id=%s AND profile_id=%s AND profile_version=%s RETURNING
                   profile_id""",
                (
                    replacement.version,
                    replacement.status.value,
                    replacement.validation_dataset_fingerprint,
                    dumps(replacement),
                    replacement.activated_at or replacement.validated_at or replacement.created_at,
                    self._scope_id,
                    profile_id,
                    expected_version,
                ),
            )
            return cursor.fetchone() is not None

    def activate_replacing_active(
        self, profile_id: str, expected_version: int, replacement: UncertaintyCalibrationProfile
    ) -> bool:
        _scope(self._scope_id, replacement.scope_id)
        if (
            replacement.version != expected_version + 1
            or replacement.status != CalibrationProfileStatus.ACTIVE
        ):
            raise ValueError("activation replacement is not a valid ACTIVE next version")
        with (
            self._pool.connection() as connection,
            connection.transaction(),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                (f"{self._scope_id}:{replacement.target_id}",),
            )
            cursor.execute(
                (
                    "SELECT payload FROM b6_uncertainty_calibration_profile WHERE scope_id=%s "
                    "AND profile_id=%s FOR UPDATE"
                ),
                (self._scope_id, profile_id),
            )
            current_row = cursor.fetchone()
            if current_row is None:
                raise KeyError(f"unknown calibration profile: {profile_id}")
            current = _value(current_row[0])
            if current.version != expected_version:
                return False
            cursor.execute(
                (
                    "SELECT payload FROM b6_uncertainty_calibration_profile WHERE scope_id=%s "
                    "AND target_id=%s AND status='ACTIVE' AND profile_id<>%s FOR UPDATE"
                ),
                (self._scope_id, replacement.target_id, profile_id),
            )
            for row in cursor.fetchall():
                active = _value(row[0])
                retired = active.retire(replacement.activated_at)
                self._write_profile(cursor, retired, active.version)
            self._write_profile(cursor, replacement, expected_version)
            return True

    def find_active(
        self, scope_id: MemoryScopeId, target_id: str
    ) -> UncertaintyCalibrationProfile | None:
        _scope(self._scope_id, scope_id)
        with self._pool.connection() as connection, connection.cursor() as cursor:
            cursor.execute(
                (
                    "SELECT payload FROM b6_uncertainty_calibration_profile WHERE scope_id=%s "
                    "AND target_id=%s AND status='ACTIVE'"
                ),
                (self._scope_id, target_id),
            )
            rows = cursor.fetchall()
        if len(rows) > 1:
            raise RuntimeError("multiple active calibration profiles for one scope/target")
        return _value(rows[0][0]) if rows else None

    def _write_profile(
        self, cursor: Any, profile: UncertaintyCalibrationProfile, expected_version: int
    ) -> None:
        cursor.execute(
            """UPDATE b6_uncertainty_calibration_profile SET profile_version=%s,status=%s,
               validation_dataset_fingerprint=%s,payload=%s::jsonb,updated_at=%s
               WHERE scope_id=%s AND profile_id=%s AND profile_version=%s RETURNING profile_id""",
            (
                profile.version,
                profile.status.value,
                profile.validation_dataset_fingerprint,
                dumps(profile),
                profile.activated_at or profile.validated_at or profile.created_at,
                self._scope_id,
                profile.id,
                expected_version,
            ),
        )
        if cursor.fetchone() is None:
            raise PersistenceConflict("B6 calibration profile changed during activation")
