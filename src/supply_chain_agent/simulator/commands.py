"""Typed commands for deterministic, side-effect-free simulated transitions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ..domain.common import Quantity
from ..domain.disruption import Disruption
from ..domain.identifiers import (
    CustomerOrderId,
    InventoryLotId,
    OrderLineId,
    ProductId,
    ReservationId,
    RouteId,
    ShipmentId,
    SupplierId,
)
from ..domain.procurement import PurchaseOrder


def _command_id(value: str) -> str:
    normalized = value.strip()
    if not normalized:
        raise ValueError("command_id cannot be blank")
    return normalized


def _reason(value: str, field: str) -> str:
    normalized = value.strip()
    if not normalized:
        raise ValueError(f"{field} cannot be blank")
    return normalized


def _aware(value: datetime, field: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")


@dataclass(frozen=True, slots=True)
class ReduceSupplierCapacity:
    command_id: str
    supplier_id: SupplierId
    product_id: ProductId
    new_capacity: Quantity
    occurred_at: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "command_id", _command_id(self.command_id))
        _aware(self.occurred_at, "occurred_at")


@dataclass(frozen=True, slots=True)
class PlacePurchaseOrder:
    command_id: str
    purchase_order: PurchaseOrder
    occurred_at: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "command_id", _command_id(self.command_id))
        _aware(self.occurred_at, "occurred_at")


@dataclass(frozen=True, slots=True)
class ApplyQualityHold:
    command_id: str
    lot_id: InventoryLotId
    reason: str
    occurred_at: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "command_id", _command_id(self.command_id))
        object.__setattr__(self, "reason", _reason(self.reason, "reason"))
        _aware(self.occurred_at, "occurred_at")


@dataclass(frozen=True, slots=True)
class DelayShipment:
    command_id: str
    shipment_id: ShipmentId
    revised_arrival_at: datetime
    reason: str
    occurred_at: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "command_id", _command_id(self.command_id))
        object.__setattr__(self, "reason", _reason(self.reason, "reason"))
        _aware(self.revised_arrival_at, "revised_arrival_at")
        _aware(self.occurred_at, "occurred_at")


@dataclass(frozen=True, slots=True)
class RerouteShipment:
    command_id: str
    shipment_id: ShipmentId
    new_route_id: RouteId
    revised_arrival_at: datetime
    reason: str
    occurred_at: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "command_id", _command_id(self.command_id))
        object.__setattr__(self, "reason", _reason(self.reason, "reason"))
        _aware(self.revised_arrival_at, "revised_arrival_at")
        _aware(self.occurred_at, "occurred_at")


@dataclass(frozen=True, slots=True)
class ReserveInventory:
    command_id: str
    reservation_id: ReservationId
    order_id: CustomerOrderId
    order_line_id: OrderLineId
    lot_id: InventoryLotId
    fulfillment_quantity: Quantity
    occurred_at: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "command_id", _command_id(self.command_id))
        if not self.fulfillment_quantity.is_positive():
            raise ValueError("fulfillment_quantity must be positive")
        _aware(self.occurred_at, "occurred_at")


@dataclass(frozen=True, slots=True)
class ReleaseReservation:
    command_id: str
    reservation_id: ReservationId
    occurred_at: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "command_id", _command_id(self.command_id))
        _aware(self.occurred_at, "occurred_at")


@dataclass(frozen=True, slots=True)
class ChangeOrderDemand:
    command_id: str
    order_id: CustomerOrderId
    order_line_id: OrderLineId
    new_requested_quantity: Quantity
    occurred_at: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "command_id", _command_id(self.command_id))
        if not self.new_requested_quantity.is_positive():
            raise ValueError("new_requested_quantity must be positive")
        _aware(self.occurred_at, "occurred_at")


@dataclass(frozen=True, slots=True)
class RecordDisruption:
    command_id: str
    disruption: Disruption
    occurred_at: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "command_id", _command_id(self.command_id))
        _aware(self.occurred_at, "occurred_at")


SimulationCommand = (
    ReduceSupplierCapacity
    | PlacePurchaseOrder
    | ApplyQualityHold
    | DelayShipment
    | RerouteShipment
    | ReserveInventory
    | ReleaseReservation
    | ChangeOrderDemand
    | RecordDisruption
)

__all__ = [
    "ApplyQualityHold",
    "ChangeOrderDemand",
    "DelayShipment",
    "PlacePurchaseOrder",
    "RecordDisruption",
    "ReduceSupplierCapacity",
    "ReleaseReservation",
    "ReserveInventory",
    "RerouteShipment",
    "SimulationCommand",
]
