"""Customer demand and fulfillment commitments."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from types import MappingProxyType

from .common import Quantity
from .enums import OrderPriority, OrderStatus
from .identifiers import CustomerOrderId, OrderLineId, ProductId


def _aware(value: datetime, field: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")


@dataclass(frozen=True, slots=True)
class OrderLine:
    id: OrderLineId
    product_id: ProductId
    requested_quantity: Quantity
    fulfilled_quantity: Quantity

    def __post_init__(self) -> None:
        if not self.requested_quantity.is_positive():
            raise ValueError("requested_quantity must be positive")
        if self.requested_quantity.unit != self.fulfilled_quantity.unit:
            raise ValueError("Fulfilled and requested quantity units must match")
        if self.fulfilled_quantity > self.requested_quantity:
            raise ValueError("Fulfilled quantity cannot exceed requested quantity")

    def with_requested_quantity(self, quantity: Quantity) -> OrderLine:
        return OrderLine(self.id, self.product_id, quantity, self.fulfilled_quantity)

    def with_fulfilled_quantity(self, quantity: Quantity) -> OrderLine:
        return OrderLine(self.id, self.product_id, self.requested_quantity, quantity)

    @property
    def unfulfilled_quantity(self) -> Quantity:
        return self.requested_quantity.minus(self.fulfilled_quantity)


@dataclass(frozen=True, slots=True)
class CustomerOrder:
    id: CustomerOrderId
    customer_reference: str
    priority: OrderPriority
    status: OrderStatus
    due_at: datetime
    lines: Mapping[OrderLineId, OrderLine]
    version: int = 0

    def __post_init__(self) -> None:
        reference = self.customer_reference.strip()
        if not reference:
            raise ValueError("customer_reference cannot be blank")
        _aware(self.due_at, "due_at")
        if self.version < 0:
            raise ValueError("version cannot be negative")
        copied = dict(self.lines)
        if not copied:
            raise ValueError("Customer order must contain at least one line")
        for line_id, line in copied.items():
            if line_id != line.id:
                raise ValueError("Order-line map key mismatch")
        object.__setattr__(self, "customer_reference", reference)
        object.__setattr__(self, "lines", MappingProxyType(copied))

    def with_line(self, changed_line: OrderLine) -> CustomerOrder:
        if changed_line.id not in self.lines:
            raise ValueError("Unknown order line")
        changed = dict(self.lines)
        changed[changed_line.id] = changed_line
        return CustomerOrder(
            self.id,
            self.customer_reference,
            self.priority,
            self.status,
            self.due_at,
            changed,
            self.version + 1,
        )

    @property
    def accepts_reservations(self) -> bool:
        return self.status in {OrderStatus.OPEN, OrderStatus.IN_PROGRESS}


__all__ = ["CustomerOrder", "OrderLine"]
