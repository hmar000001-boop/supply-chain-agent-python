from dataclasses import replace
from datetime import timedelta

import pytest
from tests.support import scenarios

from supply_chain_agent.domain import (
    DomainViolation,
    DomainViolationCode,
    ShipmentLine,
    ShipmentStatus,
)


def test_approved_substitute_shipment_counts_required_product_fulfillment() -> None:
    initial = scenarios.world()
    line = ShipmentLine(
        scenarios.ORDER,
        scenarios.LINE,
        scenarios.SUBSTITUTE,
        scenarios.SUBSTITUTION,
        scenarios.q("10"),
        scenarios.q("5"),
        scenarios.NOW,
    )
    shipment = replace(initial.shipment(scenarios.SHIPMENT), lines=(line,))
    snapshot = initial.to_builder().replace_shipment(shipment).build()
    assert snapshot.committed_shipment_fulfillment_quantity(
        scenarios.ORDER, scenarios.LINE
    ) == scenarios.q("5")


def test_snapshot_rejects_inflight_shipment_over_order_demand() -> None:
    initial = scenarios.world()
    order = initial.customer_order(scenarios.ORDER)
    order_line = order.lines[scenarios.LINE].with_requested_quantity(scenarios.q("20"))
    changed_order = order.with_line(order_line)
    shipment_line = ShipmentLine(
        scenarios.ORDER,
        scenarios.LINE,
        scenarios.PRODUCT,
        None,
        scenarios.q("21"),
        scenarios.q("21"),
        scenarios.NOW,
    )
    shipment = replace(initial.shipment(scenarios.SHIPMENT), lines=(shipment_line,))
    with pytest.raises(DomainViolation) as exc_info:
        initial.to_builder().replace_customer_order(changed_order).replace_shipment(
            shipment
        ).build()
    assert exc_info.value.code == DomainViolationCode.ORDER_QUANTITY_EXCEEDED


def test_delivered_shipment_quantity_must_be_reflected_in_fulfilled_order_quantity() -> None:
    initial = scenarios.world()
    order = initial.customer_order(scenarios.ORDER)
    order_line = order.lines[scenarios.LINE].with_fulfilled_quantity(scenarios.q("5"))
    changed_order = order.with_line(order_line)
    shipment_line = ShipmentLine(
        scenarios.ORDER,
        scenarios.LINE,
        scenarios.PRODUCT,
        None,
        scenarios.q("6"),
        scenarios.q("6"),
        scenarios.NOW,
    )
    shipment = replace(
        initial.shipment(scenarios.SHIPMENT),
        lines=(shipment_line,),
        status=ShipmentStatus.DELIVERED,
        actual_arrival_at=scenarios.NOW + timedelta(hours=1),
    )
    with pytest.raises(DomainViolation) as exc_info:
        initial.to_builder().replace_customer_order(changed_order).replace_shipment(
            shipment
        ).build()
    assert exc_info.value.code == DomainViolationCode.CONFLICT
