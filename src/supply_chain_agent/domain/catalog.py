"""Product catalog and approved product-substitution rules."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from .common import UnitOfMeasure
from .enums import SubstitutionStatus
from .identifiers import ProductId, SubstitutionId


def _require_aware(value: datetime, field: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")


def _require_text(value: str, field: str) -> str:
    normalized = value.strip()
    if not normalized:
        raise ValueError(f"{field} cannot be blank")
    return normalized


@dataclass(frozen=True, slots=True)
class Product:
    id: ProductId
    sku: str
    name: str
    unit: UnitOfMeasure
    active: bool

    def __post_init__(self) -> None:
        object.__setattr__(self, "sku", _require_text(self.sku, "sku"))
        object.__setattr__(self, "name", _require_text(self.name, "name"))


@dataclass(frozen=True, slots=True)
class ProductSubstitution:
    id: SubstitutionId
    required_product_id: ProductId
    substitute_product_id: ProductId
    substitute_units_per_required_unit: Decimal
    status: SubstitutionStatus
    valid_from: datetime
    valid_until: datetime | None = None

    def __post_init__(self) -> None:
        ratio = Decimal(str(self.substitute_units_per_required_unit))
        if self.required_product_id == self.substitute_product_id:
            raise ValueError("A product cannot be its own substitute")
        if ratio <= 0 or not ratio.is_finite():
            raise ValueError("Substitution ratio must be positive and finite")
        _require_aware(self.valid_from, "valid_from")
        if self.valid_until is not None:
            _require_aware(self.valid_until, "valid_until")
            if self.valid_until <= self.valid_from:
                raise ValueError("valid_until must be after valid_from")
        object.__setattr__(self, "substitute_units_per_required_unit", ratio)

    def approved_at(self, instant: datetime) -> bool:
        _require_aware(instant, "instant")
        return (
            self.status == SubstitutionStatus.APPROVED
            and instant >= self.valid_from
            and (self.valid_until is None or instant < self.valid_until)
        )


__all__ = ["Product", "ProductSubstitution"]
