"""Carriers, routes, shipments and shipment fulfillment allocations."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from .common import Quantity
from .enums import ShipmentStatus
from .identifiers import (
    CarrierId,
    CustomerOrderId,
    OrderLineId,
    ProductId,
    RouteId,
    ShipmentId,
    SubstitutionId,
)


def _text(value: str, field: str) -> str:
    normalized = value.strip()
    if not normalized:
        raise ValueError(f"{field} cannot be blank")
    return normalized


def _aware(value: datetime, field: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")


@dataclass(frozen=True, slots=True)
class Route:
    id: RouteId
    origin: str
    destination: str
    transit_time: timedelta
    active: bool

    def __post_init__(self) -> None:
        object.__setattr__(self, "origin", _text(self.origin, "origin"))
        object.__setattr__(self, "destination", _text(self.destination, "destination"))
        if self.transit_time < timedelta(0):
            raise ValueError("transit_time cannot be negative")


@dataclass(frozen=True, slots=True)
class Carrier:
    id: CarrierId
    name: str
    supported_routes: frozenset[RouteId]
    active: bool

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", _text(self.name, "name"))
        object.__setattr__(self, "supported_routes", frozenset(self.supported_routes))


@dataclass(frozen=True, slots=True)
class ShipmentLine:
    order_id: CustomerOrderId
    order_line_id: OrderLineId
    product_id: ProductId
    substitution_id: SubstitutionId | None
    shipped_quantity: Quantity
    fulfillment_quantity: Quantity
    allocated_at: datetime

    def __post_init__(self) -> None:
        if not self.shipped_quantity.is_positive() or not self.fulfillment_quantity.is_positive():
            raise ValueError("Shipment quantities must be positive")
        _aware(self.allocated_at, "allocated_at")


@dataclass(frozen=True, slots=True)
class Shipment:
    id: ShipmentId
    carrier_id: CarrierId
    route_id: RouteId
    lines: tuple[ShipmentLine, ...]
    expected_arrival_at: datetime
    actual_arrival_at: datetime | None
    status: ShipmentStatus
    version: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(self, "lines", tuple(self.lines))
        if not self.lines:
            raise ValueError("Shipment must contain at least one line")
        _aware(self.expected_arrival_at, "expected_arrival_at")
        if self.actual_arrival_at is not None:
            _aware(self.actual_arrival_at, "actual_arrival_at")
        if self.status == ShipmentStatus.DELIVERED and self.actual_arrival_at is None:
            raise ValueError("Delivered shipment requires actual_arrival_at")
        if self.version < 0:
            raise ValueError("version cannot be negative")

    def delayed_until(self, new_expected_arrival_at: datetime) -> Shipment:
        _aware(new_expected_arrival_at, "new_expected_arrival_at")
        return Shipment(
            self.id,
            self.carrier_id,
            self.route_id,
            self.lines,
            new_expected_arrival_at,
            self.actual_arrival_at,
            ShipmentStatus.DELAYED,
            self.version + 1,
        )

    @property
    def affected_orders(self) -> frozenset[CustomerOrderId]:
        return frozenset(line.order_id for line in self.lines)


__all__ = ["Carrier", "Route", "Shipment", "ShipmentLine"]
