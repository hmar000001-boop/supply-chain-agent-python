from decimal import Decimal

import pytest

from supply_chain_agent.domain.common import Money, Quantity, UnitOfMeasure


def test_quantity_arithmetic_preserves_unit_and_normalizes_numeric_scale() -> None:
    quantity = Quantity.of("10.00", UnitOfMeasure.EACH)
    assert quantity.plus(Quantity.of("2.0", UnitOfMeasure.EACH)) == Quantity.of(
        "12", UnitOfMeasure.EACH
    )
    assert quantity.minus(Quantity.of("3", UnitOfMeasure.EACH)) == Quantity.of(
        "7", UnitOfMeasure.EACH
    )
    assert str(quantity) == "10 EACH"


def test_quantity_rejects_unit_mismatch_underflow_and_negative_values() -> None:
    each = Quantity.of("2", UnitOfMeasure.EACH)
    with pytest.raises(ValueError, match="Unit mismatch"):
        each.plus(Quantity.of("1", UnitOfMeasure.KILOGRAM))
    with pytest.raises(ValueError, match="underflow"):
        each.minus(Quantity.of("3", UnitOfMeasure.EACH))
    with pytest.raises(ValueError, match="cannot be negative"):
        Quantity.of("-0.1", UnitOfMeasure.EACH)


def test_quantity_multiplier_and_division_are_validated() -> None:
    assert Quantity.of("3", UnitOfMeasure.EACH).multiplied_by("2.5") == Quantity.of(
        "7.5", UnitOfMeasure.EACH
    )
    assert Quantity.of("1", UnitOfMeasure.EACH).divided_by("8") == Quantity.of(
        "0.125", UnitOfMeasure.EACH
    )
    with pytest.raises(ValueError, match="not exact"):
        Quantity.of("1", UnitOfMeasure.EACH).divided_by("3")


def test_money_arithmetic_is_currency_safe() -> None:
    total = Money.of("12.50", "CAD").plus(Money.of("2.50", "CAD"))
    assert total == Money.of("15", "CAD")
    assert Money.of("12.50", "CAD").multiplied_by(Decimal("2")) == Money.of(
        "25", "CAD"
    )
    with pytest.raises(ValueError, match="Currency mismatch"):
        Money.of("1", "CAD").plus(Money.of("1", "USD"))


def test_money_rejects_negative_amounts_and_invalid_currency_codes() -> None:
    with pytest.raises(ValueError, match="cannot be negative"):
        Money.of("-1", "CAD")
    with pytest.raises(ValueError, match="Invalid currency"):
        Money.of("1", "C$D")
