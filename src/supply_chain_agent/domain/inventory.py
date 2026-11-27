"""Inventory locations, lots, and order-linked physical reservations."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .common import Quantity
from .enums import LotQualityStatus, ReservationStatus
from .identifiers import (
    CustomerOrderId,
    InventoryLocationId,
    InventoryLotId,
    OrderLineId,
    ProductId,
    ReservationId,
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
class InventoryLocation:
    id: InventoryLocationId
    code: str
    region: str
    active: bool

    def __post_init__(self) -> None:
        object.__setattr__(self, "code", _text(self.code, "code"))
        object.__setattr__(self, "region", _text(self.region, "region"))


@dataclass(frozen=True, slots=True)
class InventoryLot:
    id: InventoryLotId
    product_id: ProductId
    location_id: InventoryLocationId
    quantity_on_hand: Quantity
    quality_status: LotQualityStatus
    expires_at: datetime | None = None
    quality_held_at: datetime | None = None
    quality_hold_reason: str | None = None
    version: int = 0

    def __post_init__(self) -> None:
        if self.version < 0:
            raise ValueError("version cannot be negative")
        if self.expires_at is not None:
            _aware(self.expires_at, "expires_at")
        if self.quality_status == LotQualityStatus.QUALITY_HOLD:
            if self.quality_held_at is None:
                raise ValueError("A quality hold requires quality_held_at")
            _aware(self.quality_held_at, "quality_held_at")
            if self.quality_hold_reason is None or not self.quality_hold_reason.strip():
                raise ValueError("A quality hold requires a reason")

    def apply_quality_hold(self, reason: str, at: datetime) -> InventoryLot:
        _aware(at, "at")
        normalized_reason = _text(reason, "reason")
        return InventoryLot(
            self.id,
            self.product_id,
            self.location_id,
            self.quantity_on_hand,
            LotQualityStatus.QUALITY_HOLD,
            self.expires_at,
            at,
            normalized_reason,
            self.version + 1,
        )

    def available_quantity(self, currently_reserved: Quantity, at: datetime) -> Quantity:
        _aware(at, "at")
        if currently_reserved.unit != self.quantity_on_hand.unit:
            raise ValueError("Reserved quantity unit does not match lot")
        if self.quality_status != LotQualityStatus.AVAILABLE or (
            self.expires_at is not None and self.expires_at <= at
        ):
            return Quantity.zero(self.quantity_on_hand.unit)
        return self.quantity_on_hand.minus(currently_reserved)


@dataclass(frozen=True, slots=True)
class InventoryReservation:
    id: ReservationId
    order_id: CustomerOrderId
    order_line_id: OrderLineId
    lot_id: InventoryLotId
    reserved_product_id: ProductId
    substitution_id: SubstitutionId | None
    reserved_quantity: Quantity
    fulfillment_quantity: Quantity
    status: ReservationStatus
    created_at: datetime

    def __post_init__(self) -> None:
        if not self.reserved_quantity.is_positive() or not self.fulfillment_quantity.is_positive():
            raise ValueError("Reservation quantities must be positive")
        _aware(self.created_at, "created_at")

    def release(self) -> InventoryReservation:
        if self.status != ReservationStatus.ACTIVE:
            raise RuntimeError("Only an active reservation can be released")
        return InventoryReservation(
            self.id,
            self.order_id,
            self.order_line_id,
            self.lot_id,
            self.reserved_product_id,
            self.substitution_id,
            self.reserved_quantity,
            self.fulfillment_quantity,
            ReservationStatus.RELEASED,
            self.created_at,
        )


__all__ = ["InventoryLocation", "InventoryLot", "InventoryReservation"]
