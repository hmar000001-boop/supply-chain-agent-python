"""Stable, strongly typed identifiers for domain entities."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class EntityId:
    value: str

    def __post_init__(self) -> None:
        normalized = self.value.strip()
        if not normalized:
            raise ValueError(f"{type(self).__name__} cannot be blank")
        if len(normalized) > 128:
            raise ValueError(f"{type(self).__name__} exceeds 128 characters")
        object.__setattr__(self, "value", normalized)

    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True, slots=True)
class ProductId(EntityId):
    pass


@dataclass(frozen=True, slots=True)
class SubstitutionId(EntityId):
    pass


@dataclass(frozen=True, slots=True)
class DisruptionId(EntityId):
    pass


@dataclass(frozen=True, slots=True)
class InventoryLocationId(EntityId):
    pass


@dataclass(frozen=True, slots=True)
class InventoryLotId(EntityId):
    pass


@dataclass(frozen=True, slots=True)
class ReservationId(EntityId):
    pass


@dataclass(frozen=True, slots=True)
class CarrierId(EntityId):
    pass


@dataclass(frozen=True, slots=True)
class RouteId(EntityId):
    pass


@dataclass(frozen=True, slots=True)
class ShipmentId(EntityId):
    pass


@dataclass(frozen=True, slots=True)
class CustomerOrderId(EntityId):
    pass


@dataclass(frozen=True, slots=True)
class OrderLineId(EntityId):
    pass


@dataclass(frozen=True, slots=True)
class PurchaseOrderId(EntityId):
    pass


@dataclass(frozen=True, slots=True)
class SupplierId(EntityId):
    pass


@dataclass(frozen=True, slots=True)
class RecoveryObjectiveId(EntityId):
    pass


@dataclass(frozen=True, slots=True)
class RecoveryCandidateId(EntityId):
    pass


__all__ = [
    "CarrierId",
    "CustomerOrderId",
    "DisruptionId",
    "EntityId",
    "InventoryLocationId",
    "InventoryLotId",
    "OrderLineId",
    "ProductId",
    "PurchaseOrderId",
    "RecoveryCandidateId",
    "RecoveryObjectiveId",
    "ReservationId",
    "RouteId",
    "ShipmentId",
    "SubstitutionId",
    "SupplierId",
]
