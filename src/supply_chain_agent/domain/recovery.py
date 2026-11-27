"""Typed recovery objectives and proposals; these are not execution grants."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .common import Quantity
from .enums import RecoveryCandidateStatus, RecoveryConstraint, RecoveryObjectiveStatus
from .identifiers import (
    CustomerOrderId,
    InventoryLotId,
    OrderLineId,
    ProductId,
    PurchaseOrderId,
    RecoveryCandidateId,
    RecoveryObjectiveId,
    RouteId,
    ShipmentId,
    SupplierId,
)


def _aware(value: datetime, field: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")


def _description(value: str) -> str:
    normalized = value.strip()
    if not normalized:
        raise ValueError("description cannot be blank")
    return normalized


@dataclass(frozen=True, slots=True)
class ReserveInventory:
    order_id: CustomerOrderId
    order_line_id: OrderLineId
    lot_id: InventoryLotId
    fulfillment_quantity: Quantity

    def __post_init__(self) -> None:
        if not self.fulfillment_quantity.is_positive():
            raise ValueError("fulfillment_quantity must be positive")


@dataclass(frozen=True, slots=True)
class PlacePurchaseOrder:
    purchase_order_id: PurchaseOrderId


@dataclass(frozen=True, slots=True)
class RerouteShipment:
    shipment_id: ShipmentId
    alternative_route_id: RouteId


@dataclass(frozen=True, slots=True)
class RequestSupplierExpedite:
    supplier_id: SupplierId
    product_id: ProductId
    requested_quantity: Quantity

    def __post_init__(self) -> None:
        if not self.requested_quantity.is_positive():
            raise ValueError("requested_quantity must be positive")


RecoveryAction = ReserveInventory | PlacePurchaseOrder | RerouteShipment | RequestSupplierExpedite


@dataclass(frozen=True, slots=True)
class RecoveryObjective:
    id: RecoveryObjectiveId
    description: str
    affected_orders: frozenset[CustomerOrderId]
    target_fulfillment_at: datetime
    hard_constraints: frozenset[RecoveryConstraint]
    status: RecoveryObjectiveStatus
    version: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(self, "description", _description(self.description))
        object.__setattr__(self, "affected_orders", frozenset(self.affected_orders))
        object.__setattr__(self, "hard_constraints", frozenset(self.hard_constraints))
        if not self.affected_orders:
            raise ValueError("Recovery objective must affect at least one order")
        _aware(self.target_fulfillment_at, "target_fulfillment_at")
        if self.version < 0:
            raise ValueError("version cannot be negative")


@dataclass(frozen=True, slots=True)
class RecoveryCandidate:
    id: RecoveryCandidateId
    objective_id: RecoveryObjectiveId
    description: str
    actions: tuple[RecoveryAction, ...]
    status: RecoveryCandidateStatus
    created_at: datetime
    version: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(self, "description", _description(self.description))
        object.__setattr__(self, "actions", tuple(self.actions))
        if not self.actions:
            raise ValueError("Recovery candidate must contain at least one action")
        _aware(self.created_at, "created_at")
        if self.version < 0:
            raise ValueError("version cannot be negative")


__all__ = [
    "PlacePurchaseOrder",
    "RecoveryAction",
    "RecoveryCandidate",
    "RecoveryObjective",
    "RerouteShipment",
    "RequestSupplierExpedite",
    "ReserveInventory",
]
