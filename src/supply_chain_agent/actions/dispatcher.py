"""Capability-, precondition- and idempotency-enforcing action dispatcher."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import fields, is_dataclass
from datetime import datetime, timezone, UTC
from decimal import Decimal
from enum import Enum
from threading import RLock
from typing import Any
from uuid import uuid4

from .contracts import (
    ActionContext,
    ActionDescriptor,
    ActionEffect,
    ActionExecutionError,
    ActionFailure,
    ActionFailureCode,
    ActionHandler,
    ActionId,
    ActionLedgerKey,
    ActionReceipt,
    ActionResult,
    ActionStatus,
    LedgerEntry,
    LedgerInspection,
    LedgerState,
    PreconditionCheck,
)


class InMemoryActionExecutionLedger:
    """Thread-safe in-memory ledger; M5 will supply the PostgreSQL implementation."""

    def __init__(self) -> None:
        self._entries: dict[ActionLedgerKey, LedgerEntry] = {}
        self._lock = RLock()

    def inspect(self, key: ActionLedgerKey, fingerprint: str) -> LedgerInspection | None:
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            if entry.fingerprint != fingerprint:
                return LedgerInspection("KEY_REUSED", entry)
            if entry.state == LedgerState.FAILED and entry.failure and entry.failure.retryable:
                return None
            return LedgerInspection(entry.state.value, entry)

    def claim(
        self, key: ActionLedgerKey, fingerprint: str, started_at: datetime
    ) -> LedgerInspection:
        with self._lock:
            current = self._entries.get(key)
            if current is None:
                entry = LedgerEntry(
                    fingerprint, str(uuid4()), LedgerState.IN_PROGRESS, started_at=started_at
                )
                self._entries[key] = entry
                return LedgerInspection("ACQUIRED", entry)
            if current.fingerprint != fingerprint:
                return LedgerInspection("KEY_REUSED", current)
            if (
                current.state == LedgerState.FAILED
                and current.failure
                and current.failure.retryable
            ):
                entry = LedgerEntry(
                    fingerprint,
                    current.operation_id,
                    LedgerState.IN_PROGRESS,
                    started_at=started_at,
                )
                self._entries[key] = entry
                return LedgerInspection("ACQUIRED", entry)
            return LedgerInspection(current.state.value, current)

    def complete(self, key: ActionLedgerKey, receipt: ActionReceipt) -> None:
        with self._lock:
            current = self._require_in_progress(key)
            self._entries[key] = LedgerEntry(
                current.fingerprint,
                current.operation_id,
                LedgerState.COMPLETED,
                receipt=receipt,
                started_at=current.started_at,
            )

    def fail(self, key: ActionLedgerKey, failure: ActionFailure) -> None:
        with self._lock:
            current = self._require_in_progress(key)
            state = LedgerState.UNKNOWN_OUTCOME if failure.outcome_unknown else LedgerState.FAILED
            self._entries[key] = LedgerEntry(
                current.fingerprint,
                current.operation_id,
                state,
                failure=failure,
                started_at=current.started_at,
            )

    def _require_in_progress(self, key: ActionLedgerKey) -> LedgerEntry:
        current = self._entries.get(key)
        if current is None or current.state != LedgerState.IN_PROGRESS:
            raise RuntimeError("action ledger operation is not in progress")
        return current


class ActionRegistry:
    def __init__(self) -> None:
        self._handlers: dict[ActionId, ActionHandler[Any, Any]] = {}
        self._lock = RLock()

    def register(self, handler: ActionHandler[Any, Any]) -> ActionRegistry:
        descriptor = handler.descriptor
        if (
            not callable(handler.execute)
            or not callable(handler.resources)
            or not callable(handler.precondition)
        ):
            raise TypeError("action handler does not implement the required contract")
        with self._lock:
            if descriptor.id in self._handlers:
                raise ValueError(f"duplicate action identifier: {descriptor.id.value}")
            self._handlers[descriptor.id] = handler
        return self

    def find(self, action_id: ActionId) -> ActionHandler[Any, Any] | None:
        with self._lock:
            return self._handlers.get(action_id)

    def require(self, action_id: ActionId) -> ActionHandler[Any, Any]:
        handler = self.find(action_id)
        if handler is None:
            raise KeyError(f"unknown action: {action_id.value}")
        return handler

    def descriptors(self) -> tuple[ActionDescriptor, ...]:
        with self._lock:
            return tuple(
                sorted(
                    (handler.descriptor for handler in self._handlers.values()),
                    key=lambda item: item.id.value,
                )
            )


class ActionDispatcher:
    def __init__(
        self,
        registry: ActionRegistry,
        ledger: InMemoryActionExecutionLedger,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._registry = registry
        self._ledger = ledger
        self._clock = clock or (lambda: datetime.now(UTC))

    def dispatch(
        self, action_id: ActionId, context: ActionContext, value: Any
    ) -> ActionResult[Any]:
        handler = self._registry.find(action_id)
        if handler is None:
            return self._failed(
                ActionFailureCode.UNKNOWN_ACTION, f"unknown action: {action_id.value}"
            )
        if type(value) is not handler.input_type:
            return self._failed(
                ActionFailureCode.INPUT_TYPE_MISMATCH,
                f"input type does not match action {action_id.value}",
            )
        descriptor = handler.descriptor
        try:
            resources = frozenset(handler.resources(value))
        except Exception as exc:  # A malformed resource projection is an invalid request.
            return self._failed(ActionFailureCode.INVALID_INPUT, _safe_message(exc))

        # Authorization deliberately precedes idempotency inspection and all preconditions.
        if not context.principal.is_authorized(descriptor.required_capability, resources):
            return self._rejected(
                ActionFailureCode.AUTHORIZATION_DENIED,
                "principal lacks capability for requested resource scope",
            )

        ledger_key: ActionLedgerKey | None = None
        fingerprint: str | None = None
        if descriptor.idempotency_required:
            if context.idempotency_key is None:
                return self._rejected(
                    ActionFailureCode.MISSING_IDEMPOTENCY_KEY,
                    "state-changing action requires an idempotency key",
                )
            ledger_key = ActionLedgerKey(
                context.principal.principal_id, descriptor.id, context.idempotency_key
            )
            try:
                fingerprint = handler.fingerprint(value)
                previous = self._ledger.inspect(ledger_key, fingerprint)
            except Exception as exc:
                return self._failed(
                    ActionFailureCode.PERMANENT_FAILURE,
                    (
                        f"idempotency ledger inspection failed; action not executed: "
                        f"{_safe_message(exc)}"
                    ),
                )
            if previous is not None:
                mapped = self._map_inspection(previous)
                if mapped is not None:
                    return mapped

        try:
            precondition = handler.precondition(context, value)
            if not isinstance(precondition, PreconditionCheck):
                raise TypeError("handler returned an invalid precondition result")
        except PermissionError as exc:
            return self._rejected(ActionFailureCode.AUTHORIZATION_DENIED, _safe_message(exc))
        except (KeyError, LookupError) as exc:
            return self._rejected(ActionFailureCode.NOT_FOUND, _safe_message(exc))
        except Exception as exc:
            return self._rejected(ActionFailureCode.PRECONDITION_FAILED, _safe_message(exc))
        if not precondition.allowed:
            return self._rejected(
                ActionFailureCode.PRECONDITION_FAILED, f"{precondition.code}: {precondition.reason}"
            )

        operation_id = str(uuid4())
        started_at = self._clock()
        if ledger_key is not None:
            assert fingerprint is not None
            claim = self._ledger.claim(ledger_key, fingerprint, started_at)
            if claim.status != "ACQUIRED":
                mapped = self._map_inspection(claim)
                if mapped is not None:
                    return mapped
                return self._failed(
                    ActionFailureCode.OPERATION_IN_PROGRESS,
                    "action operation is not available for execution",
                )
            assert claim.entry is not None
            operation_id = claim.entry.operation_id

        try:
            output = handler.execute(context, value)
            if type(output) is not handler.output_type:
                raise ActionExecutionError(
                    ActionFailureCode.OUTPUT_TYPE_MISMATCH,
                    "action handler returned an unexpected output type",
                )
            completed_at = self._clock()
            if completed_at < started_at:
                completed_at = started_at
            receipt = ActionReceipt(
                descriptor.id,
                operation_id,
                context.principal.principal_id,
                context.correlation_id,
                started_at,
                completed_at,
                handler.result_reference(output),
            )
            if ledger_key is not None:
                self._ledger.complete(ledger_key, receipt)
            return ActionResult(ActionStatus.SUCCEEDED, value=output, receipt=receipt)
        except ActionExecutionError as exc:
            failure = ActionFailure(
                exc.code, _safe_message(exc), exc.retryable, exc.outcome_unknown
            )
        except Exception as exc:
            # A mutation may have crossed its effect boundary before a generic exception.
            unknown = descriptor.effect != ActionEffect.READ_ONLY
            failure = ActionFailure(
                ActionFailureCode.UNKNOWN_OUTCOME
                if unknown
                else ActionFailureCode.TRANSIENT_FAILURE,
                _safe_message(exc),
                retryable=not unknown,
                outcome_unknown=unknown,
            )
        if ledger_key is not None:
            self._ledger.fail(ledger_key, failure)
        return ActionResult(ActionStatus.FAILED, failure=failure)

    def _map_inspection(self, inspection: LedgerInspection) -> ActionResult[Any] | None:
        entry = inspection.entry
        if inspection.status == "COMPLETED" and entry and entry.receipt:
            return ActionResult(ActionStatus.ALREADY_COMPLETED, receipt=entry.receipt)
        if inspection.status == "IN_PROGRESS":
            return ActionResult(
                ActionStatus.IN_PROGRESS,
                failure=ActionFailure(
                    ActionFailureCode.OPERATION_IN_PROGRESS,
                    "an operation with this idempotency key is running",
                ),
            )
        if inspection.status == "UNKNOWN_OUTCOME":
            return ActionResult(
                ActionStatus.FAILED,
                failure=ActionFailure(
                    ActionFailureCode.UNKNOWN_OUTCOME,
                    "previous attempt has an unknown outcome; reconcile before any retry",
                    outcome_unknown=True,
                ),
            )
        if inspection.status == "KEY_REUSED":
            return self._rejected(
                ActionFailureCode.IDEMPOTENCY_KEY_REUSED,
                "idempotency key was used for different action input",
            )
        if inspection.status == "FAILED" and entry and entry.failure:
            return ActionResult(
                ActionStatus.FAILED,
                failure=ActionFailure(
                    ActionFailureCode.PREVIOUS_ATTEMPT_FAILED,
                    f"previous attempt failed: {entry.failure.message}",
                    retryable=entry.failure.retryable,
                    outcome_unknown=entry.failure.outcome_unknown,
                ),
            )
        return None

    @staticmethod
    def _failed(code: ActionFailureCode, message: str) -> ActionResult[Any]:
        return ActionResult(ActionStatus.FAILED, failure=ActionFailure(code, message))

    @staticmethod
    def _rejected(code: ActionFailureCode, message: str) -> ActionResult[Any]:
        return ActionResult(ActionStatus.REJECTED, failure=ActionFailure(code, message))


def canonical_fingerprint(value: Any) -> str:
    """Stable request hash; avoids Python's process-randomized hash() and arbitrary repr()."""
    payload = json.dumps(
        _canonical(value), sort_keys=True, separators=(",", ":"), ensure_ascii=True
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _canonical(value: Any) -> Any:
    if is_dataclass(value):
        return {field.name: _canonical(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _canonical(item) for key, item in value.items()}
    if isinstance(value, (tuple, list, set, frozenset)):
        items = [_canonical(item) for item in value]
        return (
            sorted(items, key=lambda item: json.dumps(item, sort_keys=True))
            if isinstance(value, (set, frozenset))
            else items
        )
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise TypeError(f"unsupported value in action fingerprint: {type(value).__name__}")


def _safe_message(exc: Exception) -> str:
    message = str(exc).strip()
    return message[:500] if message else type(exc).__name__
