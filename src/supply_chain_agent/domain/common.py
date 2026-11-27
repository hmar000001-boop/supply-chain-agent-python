"""Primitive domain values shared by the supply-chain bounded contexts."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import StrEnum


class DomainViolationCode(StrEnum):
    NOT_FOUND = "NOT_FOUND"
    DUPLICATE_ID = "DUPLICATE_ID"
    DUPLICATE_SKU = "DUPLICATE_SKU"
    INVALID_STATE = "INVALID_STATE"
    INVALID_REFERENCE = "INVALID_REFERENCE"
    INVALID_QUANTITY = "INVALID_QUANTITY"
    INSUFFICIENT_INVENTORY = "INSUFFICIENT_INVENTORY"
    CAPACITY_EXCEEDED = "CAPACITY_EXCEEDED"
    UNQUALIFIED_SUPPLIER = "UNQUALIFIED_SUPPLIER"
    UNQUALIFIED_SUBSTITUTE = "UNQUALIFIED_SUBSTITUTE"
    ORDER_QUANTITY_EXCEEDED = "ORDER_QUANTITY_EXCEEDED"
    INVALID_TRANSITION = "INVALID_TRANSITION"
    INVALID_DATE = "INVALID_DATE"
    CONFLICT = "CONFLICT"


class DomainViolation(RuntimeError):
    """Deterministic business-rule violation, distinct from infrastructure failures."""

    def __init__(self, code: DomainViolationCode, message: str) -> None:
        super().__init__(message)
        self.code = code


class UnitOfMeasure(StrEnum):
    EACH = "EACH"
    KILOGRAM = "KILOGRAM"
    LITRE = "LITRE"
    METRE = "METRE"
    PALLET = "PALLET"


def _decimal(value: Decimal | str | int) -> Decimal:
    try:
        parsed = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"Invalid decimal value: {value!r}") from exc
    if not parsed.is_finite():
        raise ValueError("Decimal values must be finite")
    return Decimal(0) if parsed == 0 else parsed


def decimal_text(value: Decimal) -> str:
    """Return non-exponential text with insignificant trailing zeros removed."""
    if value == 0:
        return "0"
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


@dataclass(frozen=True, slots=True)
class Quantity:
    """Non-negative quantity; arithmetic rejects unit mixing and underflow."""

    value: Decimal
    unit: UnitOfMeasure

    def __post_init__(self) -> None:
        value = _decimal(self.value)
        if value < 0:
            raise ValueError(f"Quantity cannot be negative: {value}")
        if not isinstance(self.unit, UnitOfMeasure):
            raise TypeError("unit must be a UnitOfMeasure")
        object.__setattr__(self, "value", value)

    @classmethod
    def of(cls, value: Decimal | str | int, unit: UnitOfMeasure) -> Quantity:
        return cls(_decimal(value), unit)

    @classmethod
    def zero(cls, unit: UnitOfMeasure) -> Quantity:
        return cls(Decimal(0), unit)

    def is_zero(self) -> bool:
        return self.value == 0

    def is_positive(self) -> bool:
        return self.value > 0

    def plus(self, other: Quantity) -> Quantity:
        self._require_same_unit(other)
        return Quantity(self.value + other.value, self.unit)

    def minus(self, other: Quantity) -> Quantity:
        self._require_same_unit(other)
        result = self.value - other.value
        if result < 0:
            raise ValueError(f"Quantity underflow: {self} - {other}")
        return Quantity(result, self.unit)

    def multiplied_by(self, factor: Decimal | str | int) -> Quantity:
        multiplier = _decimal(factor)
        if multiplier < 0:
            raise ValueError("Quantity multiplier cannot be negative")
        return Quantity(self.value * multiplier, self.unit)

    def divided_by(self, divisor: Decimal | str | int) -> Quantity:
        denominator = _decimal(divisor)
        if denominator <= 0:
            raise ValueError("Quantity divisor must be positive")
        result = self.value / denominator
        # Decimal division is context-rounded; require exact representability.
        if result * denominator != self.value:
            raise ValueError(f"Quantity conversion is not exact: {self.value} / {denominator}")
        return Quantity(result, self.unit)

    def compare_to(self, other: Quantity) -> int:
        self._require_same_unit(other)
        return (self.value > other.value) - (self.value < other.value)

    def _require_same_unit(self, other: Quantity) -> None:
        if not isinstance(other, Quantity):
            raise TypeError("other must be a Quantity")
        if self.unit != other.unit:
            raise ValueError(f"Unit mismatch: {self.unit} versus {other.unit}")

    def __str__(self) -> str:
        return f"{decimal_text(self.value)} {self.unit.value}"

    def __add__(self, other: Quantity) -> Quantity:
        return self.plus(other)

    def __sub__(self, other: Quantity) -> Quantity:
        return self.minus(other)

    def __lt__(self, other: Quantity) -> bool:
        return self.compare_to(other) < 0

    def __le__(self, other: Quantity) -> bool:
        return self.compare_to(other) <= 0

    def __gt__(self, other: Quantity) -> bool:
        return self.compare_to(other) > 0

    def __ge__(self, other: Quantity) -> bool:
        return self.compare_to(other) >= 0


@dataclass(frozen=True, slots=True)
class Money:
    """Non-negative monetary amount with an explicit ISO-style currency code."""

    amount: Decimal
    currency: str

    def __post_init__(self) -> None:
        amount = _decimal(self.amount)
        if amount < 0:
            raise ValueError("Money amount cannot be negative")
        currency = self.currency.strip().upper()
        if not re.fullmatch(r"[A-Z]{3}", currency):
            raise ValueError(f"Invalid currency code: {self.currency!r}")
        object.__setattr__(self, "amount", amount)
        object.__setattr__(self, "currency", currency)

    @classmethod
    def of(cls, amount: Decimal | str | int, currency_code: str) -> Money:
        return cls(_decimal(amount), currency_code)

    def plus(self, other: Money) -> Money:
        self._require_same_currency(other)
        return Money(self.amount + other.amount, self.currency)

    def multiplied_by(self, factor: Decimal | str | int) -> Money:
        multiplier = _decimal(factor)
        if multiplier < 0:
            raise ValueError("Cost multiplier cannot be negative")
        return Money(self.amount * multiplier, self.currency)

    def compare_to(self, other: Money) -> int:
        self._require_same_currency(other)
        return (self.amount > other.amount) - (self.amount < other.amount)

    def _require_same_currency(self, other: Money) -> None:
        if not isinstance(other, Money):
            raise TypeError("other must be Money")
        if self.currency != other.currency:
            raise ValueError(f"Currency mismatch: {self.currency} versus {other.currency}")

    def __str__(self) -> str:
        return f"{self.currency} {decimal_text(self.amount)}"

    def __add__(self, other: Money) -> Money:
        return self.plus(other)

    def __lt__(self, other: Money) -> bool:
        return self.compare_to(other) < 0

    def __le__(self, other: Money) -> bool:
        return self.compare_to(other) <= 0

    def __gt__(self, other: Money) -> bool:
        return self.compare_to(other) > 0

    def __ge__(self, other: Money) -> bool:
        return self.compare_to(other) >= 0


__all__ = [
    "DomainViolation",
    "DomainViolationCode",
    "Money",
    "Quantity",
    "UnitOfMeasure",
    "decimal_text",
]
