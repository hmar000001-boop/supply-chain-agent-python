"""Purchase orders and supplier-capacity commitments."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .common import Money, Quantity
from .enums import PurchaseOrderStatus
from .identifiers import ProductId, PurchaseOrderId, SupplierId


def _aware(value: datetime, field: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")


@dataclass(frozen=True, slots=True)
class PurchaseOrderLine:
    product_id: ProductId
    ordered_quantity: Quantity
    received_quantity: Quantity
    unit_price: Money

    def __post_init__(self) -> None:
        if not self.ordered_quantity.is_positive():
            raise ValueError("ordered_quantity must be positive")
        if self.ordered_quantity.unit != self.received_quantity.unit:
            raise ValueError("Quantity units must match")
        if self.received_quantity > self.ordered_quantity:
            raise ValueError("Received exceeds ordered")

    @property
    def open_quantity(self) -> Quantity:
        return self.ordered_quantity.minus(self.received_quantity)

    @property
    def extended_price(self) -> Money:
        return self.unit_price.multiplied_by(self.ordered_quantity.value)


@dataclass(frozen=True, slots=True)
class PurchaseOrder:
    id: PurchaseOrderId
    supplier_id: SupplierId
    created_at: datetime
    expected_delivery_at: datetime
    status: PurchaseOrderStatus
    lines: tuple[PurchaseOrderLine, ...]
    version: int = 0

    def __post_init__(self) -> None:
        _aware(self.created_at, "created_at")
        _aware(self.expected_delivery_at, "expected_delivery_at")
        object.__setattr__(self, "lines", tuple(self.lines))
        if not self.lines:
            raise ValueError("Purchase order must have at least one line")
        if self.expected_delivery_at < self.created_at:
            raise ValueError("Expected delivery precedes creation")
        if self.version < 0:
            raise ValueError("version cannot be negative")
        any_received = any(line.received_quantity.is_positive() for line in self.lines)
        any_open = any(line.open_quantity.is_positive() for line in self.lines)
        if self.status == PurchaseOrderStatus.DRAFT and any_received:
            raise ValueError("A draft purchase order cannot contain received quantities")
        if self.status == PurchaseOrderStatus.RECEIVED and any_open:
            raise ValueError("A received purchase order must have all lines fully received")
        if self.status == PurchaseOrderStatus.PARTIALLY_RECEIVED and (
            not any_received or not any_open
        ):
            raise ValueError(
                "A partially received purchase order must contain received and open quantity"
            )

    def with_status(self, changed_status: PurchaseOrderStatus) -> PurchaseOrder:
        return PurchaseOrder(
            self.id,
            self.supplier_id,
            self.created_at,
            self.expected_delivery_at,
            changed_status,
            self.lines,
            self.version + 1,
        )


__all__ = ["PurchaseOrder", "PurchaseOrderLine"]
