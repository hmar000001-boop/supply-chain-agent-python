"""Enumerations used by the supply-chain domain model."""

from enum import StrEnum


class SubstitutionStatus(StrEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REVOKED = "REVOKED"


class DisruptionSeverity(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class DisruptionStatus(StrEnum):
    OPEN = "OPEN"
    INVESTIGATING = "INVESTIGATING"
    CONTAINED = "CONTAINED"
    RESOLVED = "RESOLVED"
    CLOSED = "CLOSED"


class DisruptionType(StrEnum):
    SUPPLIER_CAPACITY_REDUCTION = "SUPPLIER_CAPACITY_REDUCTION"
    SUPPLIER_OUTAGE = "SUPPLIER_OUTAGE"
    INVENTORY_SHORTAGE = "INVENTORY_SHORTAGE"
    INVENTORY_CONFLICT = "INVENTORY_CONFLICT"
    QUALITY_HOLD = "QUALITY_HOLD"
    SHIPMENT_DELAY = "SHIPMENT_DELAY"
    DEMAND_CHANGE = "DEMAND_CHANGE"
    COMPOSITE = "COMPOSITE"


class LotQualityStatus(StrEnum):
    AVAILABLE = "AVAILABLE"
    QUALITY_HOLD = "QUALITY_HOLD"
    BLOCKED = "BLOCKED"


class ReservationStatus(StrEnum):
    ACTIVE = "ACTIVE"
    RELEASED = "RELEASED"


class ShipmentStatus(StrEnum):
    PLANNED = "PLANNED"
    DISPATCHED = "DISPATCHED"
    IN_TRANSIT = "IN_TRANSIT"
    DELAYED = "DELAYED"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


class OrderPriority(StrEnum):
    LOW = "LOW"
    NORMAL = "NORMAL"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class OrderStatus(StrEnum):
    OPEN = "OPEN"
    IN_PROGRESS = "IN_PROGRESS"
    ON_HOLD = "ON_HOLD"
    FULFILLED = "FULFILLED"
    CANCELLED = "CANCELLED"


class PurchaseOrderStatus(StrEnum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"
    CONFIRMED = "CONFIRMED"
    PARTIALLY_RECEIVED = "PARTIALLY_RECEIVED"
    RECEIVED = "RECEIVED"
    CANCELLED = "CANCELLED"

    @property
    def consumes_supplier_capacity(self) -> bool:
        return self in {
            PurchaseOrderStatus.PLACED,
            PurchaseOrderStatus.CONFIRMED,
            PurchaseOrderStatus.PARTIALLY_RECEIVED,
        }


class RecoveryCandidateStatus(StrEnum):
    PROPOSED = "PROPOSED"
    EVALUATED = "EVALUATED"
    SELECTED = "SELECTED"
    REJECTED = "REJECTED"
    SUPERSEDED = "SUPERSEDED"


class RecoveryConstraint(StrEnum):
    NO_UNQUALIFIED_SUBSTITUTION = "NO_UNQUALIFIED_SUBSTITUTION"
    NO_OVER_ALLOCATION = "NO_OVER_ALLOCATION"
    PRESERVE_PROTECTED_CUSTOMER_COMMITMENTS = "PRESERVE_PROTECTED_CUSTOMER_COMMITMENTS"
    APPROVAL_REQUIRED_FOR_EXTERNAL_COMMITMENT = "APPROVAL_REQUIRED_FOR_EXTERNAL_COMMITMENT"


class RecoveryObjectiveStatus(StrEnum):
    ACTIVE = "ACTIVE"
    SATISFIED = "SATISFIED"
    ABANDONED = "ABANDONED"


class SupplierStatus(StrEnum):
    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"
    INACTIVE = "INACTIVE"


__all__ = [
    "DisruptionSeverity",
    "DisruptionStatus",
    "DisruptionType",
    "LotQualityStatus",
    "OrderPriority",
    "OrderStatus",
    "PurchaseOrderStatus",
    "RecoveryCandidateStatus",
    "RecoveryConstraint",
    "RecoveryObjectiveStatus",
    "ReservationStatus",
    "ShipmentStatus",
    "SubstitutionStatus",
    "SupplierStatus",
]
