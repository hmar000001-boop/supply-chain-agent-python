"""Supplier master data and product-specific qualification/capacity."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from types import MappingProxyType

from .common import Quantity
from .enums import SupplierStatus
from .identifiers import ProductId, SupplierId


@dataclass(frozen=True, slots=True)
class SupplierProductCapability:
    product_id: ProductId
    capacity: Quantity
    lead_time: timedelta
    quality_qualified: bool

    def __post_init__(self) -> None:
        if self.lead_time < timedelta(0):
            raise ValueError("lead_time cannot be negative")

    def with_capacity(self, new_capacity: Quantity) -> SupplierProductCapability:
        return SupplierProductCapability(
            self.product_id, new_capacity, self.lead_time, self.quality_qualified
        )


@dataclass(frozen=True, slots=True)
class Supplier:
    id: SupplierId
    name: str
    status: SupplierStatus
    capabilities: Mapping[ProductId, SupplierProductCapability]
    version: int = 0

    def __post_init__(self) -> None:
        normalized_name = self.name.strip()
        if not normalized_name:
            raise ValueError("name cannot be blank")
        if self.version < 0:
            raise ValueError("version cannot be negative")
        copied = dict(self.capabilities)
        for product_id, capability in copied.items():
            if product_id != capability.product_id:
                raise ValueError("Supplier capability map key does not match capability product")
        object.__setattr__(self, "name", normalized_name)
        object.__setattr__(self, "capabilities", MappingProxyType(copied))

    def capability(self, product_id: ProductId) -> SupplierProductCapability | None:
        return self.capabilities.get(product_id)

    def with_capability(self, capability: SupplierProductCapability) -> Supplier:
        changed = dict(self.capabilities)
        changed[capability.product_id] = capability
        return Supplier(self.id, self.name, self.status, changed, self.version + 1)


__all__ = ["Supplier", "SupplierProductCapability"]
