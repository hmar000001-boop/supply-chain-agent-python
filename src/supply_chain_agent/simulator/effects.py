"""Auditable descriptions of simulated transitions (not external side effects)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType


class SimulationEffectType(StrEnum):
    SUPPLIER_CAPACITY_REDUCED = "SUPPLIER_CAPACITY_REDUCED"
    OPEN_PURCHASE_ORDERS_AT_RISK = "OPEN_PURCHASE_ORDERS_AT_RISK"
    PURCHASE_ORDER_PLACED = "PURCHASE_ORDER_PLACED"
    QUALITY_HOLD_APPLIED = "QUALITY_HOLD_APPLIED"
    ACTIVE_RESERVATIONS_AT_RISK = "ACTIVE_RESERVATIONS_AT_RISK"
    SHIPMENT_DELAYED = "SHIPMENT_DELAYED"
    SHIPMENT_REROUTED = "SHIPMENT_REROUTED"
    INVENTORY_RESERVED = "INVENTORY_RESERVED"
    RESERVATION_RELEASED = "RESERVATION_RELEASED"
    ORDER_DEMAND_CHANGED = "ORDER_DEMAND_CHANGED"
    DISRUPTION_RECORDED = "DISRUPTION_RECORDED"


@dataclass(frozen=True, slots=True)
class SimulationEffect:
    type: SimulationEffectType
    description: str
    affected_entity_references: frozenset[str]
    attributes: Mapping[str, str]

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "affected_entity_references",
            frozenset(self.affected_entity_references),
        )
        object.__setattr__(self, "attributes", MappingProxyType(dict(self.attributes)))

    @classmethod
    def of(
        cls,
        effect_type: SimulationEffectType,
        description: str,
        affected: set[str] | frozenset[str],
        attributes: Mapping[str, str],
    ) -> SimulationEffect:
        return cls(effect_type, description, frozenset(affected), attributes)


__all__ = ["SimulationEffect", "SimulationEffectType"]
