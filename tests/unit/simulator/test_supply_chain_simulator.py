from dataclasses import replace
from datetime import timedelta

import pytest
from tests.support import scenarios

from supply_chain_agent.domain import (
    Disruption,
    DisruptionId,
    DisruptionSeverity,
    DisruptionStatus,
    DisruptionType,
    DomainViolation,
    DomainViolationCode,
    LotQualityStatus,
    Money,
    PurchaseOrder,
    PurchaseOrderId,
    PurchaseOrderLine,
    PurchaseOrderStatus,
    ReservationId,
    ReservationStatus,
    ShipmentStatus,
    SubstitutionStatus,
)
from supply_chain_agent.simulator import (
    ApplyQualityHold,
    ChangeOrderDemand,
    DelayShipment,
    PlacePurchaseOrder,
    RecordDisruption,
    ReduceSupplierCapacity,
    ReleaseReservation,
    RerouteShipment,
    ReserveInventory,
    SimulationEffectType,
    SupplyChainSimulator,
)

simulator = SupplyChainSimulator()


def test_supplier_capacity_reduction_flags_open_commitments_and_preserves_input() -> None:
    initial = scenarios.world()
    result = simulator.simulate(
        initial,
        ReduceSupplierCapacity(
            "CMD-1",
            scenarios.SUPPLIER,
            scenarios.PRODUCT,
            scenarios.q("20"),
            scenarios.NOW + timedelta(seconds=60),
        ),
    )
    assert result.new_version == 1
    changed = result.snapshot.supplier(scenarios.SUPPLIER)
    assert changed.capability(scenarios.PRODUCT).capacity == scenarios.q("20")
    assert changed.version == 1
    assert any(
        effect.type == SimulationEffectType.OPEN_PURCHASE_ORDERS_AT_RISK
        for effect in result.effects
    )
    assert initial.version == 0


def test_supplier_capacity_reduction_rejects_an_increase() -> None:
    with pytest.raises(DomainViolation) as exc_info:
        simulator.simulate(
            scenarios.world(),
            ReduceSupplierCapacity(
                "CMD-2",
                scenarios.SUPPLIER,
                scenarios.PRODUCT,
                scenarios.q("110"),
                scenarios.NOW,
            ),
        )
    assert exc_info.value.code == DomainViolationCode.INVALID_TRANSITION


def test_purchase_order_placement_checks_qualification_lead_time_and_capacity() -> None:
    draft = PurchaseOrder(
        PurchaseOrderId("PO-NEW"),
        scenarios.SUPPLIER,
        scenarios.NOW,
        scenarios.NOW + timedelta(days=2),
        PurchaseOrderStatus.DRAFT,
        (
            PurchaseOrderLine(
                scenarios.PRODUCT,
                scenarios.q("60"),
                scenarios.q("0"),
                Money.of("12.50", "CAD"),
            ),
        ),
    )
    result = simulator.simulate(
        scenarios.world(), PlacePurchaseOrder("CMD-3", draft, scenarios.NOW)
    )
    assert result.snapshot.purchase_order(draft.id).status == PurchaseOrderStatus.PLACED
    assert result.effects[0].type == SimulationEffectType.PURCHASE_ORDER_PLACED


def test_purchase_order_placement_rejects_capacity_exceeded() -> None:
    draft = PurchaseOrder(
        PurchaseOrderId("PO-TOO-LARGE"),
        scenarios.SUPPLIER,
        scenarios.NOW,
        scenarios.NOW + timedelta(days=2),
        PurchaseOrderStatus.DRAFT,
        (
            PurchaseOrderLine(
                scenarios.PRODUCT,
                scenarios.q("80"),
                scenarios.q("0"),
                Money.of("12.50", "CAD"),
            ),
        ),
    )
    with pytest.raises(DomainViolation) as exc_info:
        simulator.simulate(scenarios.world(), PlacePurchaseOrder("CMD-4", draft, scenarios.NOW))
    assert exc_info.value.code == DomainViolationCode.CAPACITY_EXCEEDED


def test_exact_product_reservation_reduces_available_inventory_immutably() -> None:
    initial = scenarios.world()
    result = simulator.simulate(
        initial,
        ReserveInventory(
            "CMD-5",
            ReservationId("RES-1"),
            scenarios.ORDER,
            scenarios.LINE,
            scenarios.LOT,
            scenarios.q("10"),
            scenarios.NOW + timedelta(seconds=30),
        ),
    )
    assert result.snapshot.available_inventory(
        scenarios.LOT, scenarios.NOW + timedelta(seconds=30)
    ) == scenarios.q("40")
    assert initial.available_inventory(
        scenarios.LOT, scenarios.NOW + timedelta(seconds=30)
    ) == scenarios.q("50")


def test_approved_substitution_applies_physical_quantity_ratio() -> None:
    result = simulator.simulate(
        scenarios.world(),
        ReserveInventory(
            "CMD-6",
            ReservationId("RES-SUB"),
            scenarios.ORDER,
            scenarios.LINE,
            scenarios.SUBSTITUTE_LOT,
            scenarios.q("3"),
            scenarios.NOW + timedelta(seconds=30),
        ),
    )
    reservation = result.snapshot.reservation(ReservationId("RES-SUB"))
    assert reservation.reserved_quantity == scenarios.q("6")
    assert reservation.fulfillment_quantity == scenarios.q("3")
    assert reservation.substitution_id == scenarios.SUBSTITUTION


def test_expired_inventory_lot_cannot_be_reserved() -> None:
    initial = scenarios.world()
    lot = initial.inventory_lot(scenarios.LOT)
    expired = replace(
        lot,
        expires_at=scenarios.NOW - timedelta(seconds=1),
        version=lot.version + 1,
    )
    expired_world = initial.to_builder().replace_inventory_lot(expired).build()
    with pytest.raises(DomainViolation) as exc_info:
        simulator.simulate(
            expired_world,
            ReserveInventory(
                "CMD-EXPIRED",
                ReservationId("RES-EXPIRED"),
                scenarios.ORDER,
                scenarios.LINE,
                scenarios.LOT,
                scenarios.q("1"),
                scenarios.NOW,
            ),
        )
    assert exc_info.value.code == DomainViolationCode.INVALID_STATE


def test_pending_substitution_cannot_be_used() -> None:
    with pytest.raises(DomainViolation) as exc_info:
        simulator.simulate(
            scenarios.world(SubstitutionStatus.PENDING),
            ReserveInventory(
                "CMD-7",
                ReservationId("RES-NO"),
                scenarios.ORDER,
                scenarios.LINE,
                scenarios.SUBSTITUTE_LOT,
                scenarios.q("1"),
                scenarios.NOW,
            ),
        )
    assert exc_info.value.code == DomainViolationCode.UNQUALIFIED_SUBSTITUTE


def test_in_flight_shipment_quantity_consumes_order_demand() -> None:
    initial = scenarios.world()
    assert initial.committed_shipment_fulfillment_quantity(
        scenarios.ORDER, scenarios.LINE
    ) == scenarios.q("5")
    with pytest.raises(DomainViolation) as exc_info:
        simulator.simulate(
            initial,
            ReserveInventory(
                "CMD-SHIP-COMMIT",
                ReservationId("RES-SHIP-COMMIT"),
                scenarios.ORDER,
                scenarios.LINE,
                scenarios.LOT,
                scenarios.q("36"),
                scenarios.NOW,
            ),
        )
    assert exc_info.value.code == DomainViolationCode.ORDER_QUANTITY_EXCEEDED


def test_multiple_reservations_cannot_exceed_remaining_order_demand() -> None:
    first = simulator.simulate(
        scenarios.world(),
        ReserveInventory(
            "CMD-8A",
            ReservationId("RES-A"),
            scenarios.ORDER,
            scenarios.LINE,
            scenarios.LOT,
            scenarios.q("25"),
            scenarios.NOW,
        ),
    )
    with pytest.raises(DomainViolation) as exc_info:
        simulator.simulate(
            first.snapshot,
            ReserveInventory(
                "CMD-8B",
                ReservationId("RES-B"),
                scenarios.ORDER,
                scenarios.LINE,
                scenarios.LOT,
                scenarios.q("20"),
                scenarios.NOW + timedelta(seconds=1),
            ),
        )
    assert exc_info.value.code == DomainViolationCode.ORDER_QUANTITY_EXCEEDED


def test_quality_hold_blocks_reservation_and_flags_active_reservations() -> None:
    reserved = simulator.simulate(
        scenarios.world(),
        ReserveInventory(
            "CMD-9A",
            ReservationId("RES-Q"),
            scenarios.ORDER,
            scenarios.LINE,
            scenarios.LOT,
            scenarios.q("5"),
            scenarios.NOW,
        ),
    )
    held = simulator.simulate(
        reserved.snapshot,
        ApplyQualityHold(
            "CMD-9B",
            scenarios.LOT,
            "Inspection failure",
            scenarios.NOW + timedelta(seconds=1),
        ),
    )
    assert (
        held.snapshot.inventory_lot(scenarios.LOT).quality_status == LotQualityStatus.QUALITY_HOLD
    )
    assert held.snapshot.available_inventory(
        scenarios.LOT, scenarios.NOW + timedelta(seconds=2)
    ).is_zero()
    assert any(
        effect.type == SimulationEffectType.ACTIVE_RESERVATIONS_AT_RISK for effect in held.effects
    )
    with pytest.raises(DomainViolation) as exc_info:
        simulator.simulate(
            held.snapshot,
            ReserveInventory(
                "CMD-9C",
                ReservationId("RES-BLOCKED"),
                scenarios.ORDER,
                scenarios.LINE,
                scenarios.LOT,
                scenarios.q("1"),
                scenarios.NOW + timedelta(seconds=2),
            ),
        )
    assert exc_info.value.code == DomainViolationCode.INVALID_STATE


def test_shipment_delay_updates_eta_and_affected_orders() -> None:
    revised_eta = scenarios.NOW + timedelta(days=5)
    result = simulator.simulate(
        scenarios.world(),
        DelayShipment(
            "CMD-10",
            scenarios.SHIPMENT,
            revised_eta,
            "Weather disruption",
            scenarios.NOW + timedelta(seconds=1),
        ),
    )
    shipment = result.snapshot.shipment(scenarios.SHIPMENT)
    assert shipment.expected_arrival_at == revised_eta
    assert shipment.status == ShipmentStatus.DELAYED
    assert str(scenarios.ORDER) in result.effects[0].affected_entity_references


def test_planned_shipment_can_be_rerouted_to_supported_active_route() -> None:
    initial = scenarios.world()
    shipment = initial.shipment(scenarios.SHIPMENT)
    planned = replace(shipment, status=ShipmentStatus.PLANNED)
    planned_world = initial.to_builder().replace_shipment(planned).build()
    revised_eta = scenarios.NOW + timedelta(days=5)
    result = simulator.simulate(
        planned_world,
        RerouteShipment(
            "CMD-REROUTE-1",
            scenarios.SHIPMENT,
            scenarios.ALTERNATIVE_ROUTE,
            revised_eta,
            "Approved alternate route",
            scenarios.NOW + timedelta(seconds=1),
        ),
    )
    changed = result.snapshot.shipment(scenarios.SHIPMENT)
    assert changed.route_id == scenarios.ALTERNATIVE_ROUTE
    assert changed.expected_arrival_at == revised_eta
    assert changed.status == ShipmentStatus.PLANNED
    assert changed.version == 1
    assert result.effects[0].type == SimulationEffectType.SHIPMENT_REROUTED
    assert str(scenarios.ORDER) in result.effects[0].affected_entity_references


def test_shipment_in_transit_cannot_be_rerouted() -> None:
    with pytest.raises(DomainViolation) as exc_info:
        simulator.simulate(
            scenarios.world(),
            RerouteShipment(
                "CMD-REROUTE-2",
                scenarios.SHIPMENT,
                scenarios.ALTERNATIVE_ROUTE,
                scenarios.NOW + timedelta(days=5),
                "Too late to reroute",
                scenarios.NOW + timedelta(seconds=1),
            ),
        )
    assert exc_info.value.code == DomainViolationCode.INVALID_STATE


def test_reroute_rejects_eta_earlier_than_route_transit_time() -> None:
    initial = scenarios.world()
    shipment = initial.shipment(scenarios.SHIPMENT)
    planned_world = (
        initial.to_builder()
        .replace_shipment(replace(shipment, status=ShipmentStatus.PLANNED))
        .build()
    )
    with pytest.raises(DomainViolation) as exc_info:
        simulator.simulate(
            planned_world,
            RerouteShipment(
                "CMD-REROUTE-3",
                scenarios.SHIPMENT,
                scenarios.ALTERNATIVE_ROUTE,
                scenarios.NOW + timedelta(seconds=2),
                "Impossible ETA",
                scenarios.NOW + timedelta(seconds=1),
            ),
        )
    assert exc_info.value.code == DomainViolationCode.INVALID_DATE


def test_releasing_reservation_restores_inventory_availability() -> None:
    reserved = simulator.simulate(
        scenarios.world(),
        ReserveInventory(
            "CMD-11A",
            ReservationId("RES-REL"),
            scenarios.ORDER,
            scenarios.LINE,
            scenarios.LOT,
            scenarios.q("12"),
            scenarios.NOW,
        ),
    )
    released = simulator.simulate(
        reserved.snapshot,
        ReleaseReservation(
            "CMD-11B", ReservationId("RES-REL"), scenarios.NOW + timedelta(seconds=1)
        ),
    )
    assert released.snapshot.available_inventory(
        scenarios.LOT, scenarios.NOW + timedelta(seconds=2)
    ) == scenarios.q("50")
    assert (
        released.snapshot.reservation(ReservationId("RES-REL")).status == ReservationStatus.RELEASED
    )


def test_demand_cannot_be_reduced_below_fulfilled_reserved_and_inflight() -> None:
    reserved = simulator.simulate(
        scenarios.world(),
        ReserveInventory(
            "CMD-12A",
            ReservationId("RES-DEM"),
            scenarios.ORDER,
            scenarios.LINE,
            scenarios.LOT,
            scenarios.q("10"),
            scenarios.NOW,
        ),
    )
    with pytest.raises(DomainViolation) as exc_info:
        simulator.simulate(
            reserved.snapshot,
            ChangeOrderDemand(
                "CMD-12B",
                scenarios.ORDER,
                scenarios.LINE,
                scenarios.q("5"),
                scenarios.NOW + timedelta(seconds=1),
            ),
        )
    assert exc_info.value.code == DomainViolationCode.ORDER_QUANTITY_EXCEEDED


def test_demand_can_increase_without_changing_order_identity() -> None:
    changed = simulator.simulate(
        scenarios.world(),
        ChangeOrderDemand(
            "CMD-13", scenarios.ORDER, scenarios.LINE, scenarios.q("50"), scenarios.NOW
        ),
    )
    order = changed.snapshot.customer_order(scenarios.ORDER)
    assert order.lines[scenarios.LINE].requested_quantity == scenarios.q("50")
    assert order.version == 1
    assert order.id == scenarios.ORDER


def test_disruption_observation_is_recorded_as_a_modeled_effect() -> None:
    disruption = Disruption(
        DisruptionId("DIS-1"),
        DisruptionType.SUPPLIER_OUTAGE,
        DisruptionSeverity.CRITICAL,
        DisruptionStatus.OPEN,
        "Supplier site stopped production",
        scenarios.NOW,
        frozenset({str(scenarios.SUPPLIER)}),
    )
    result = simulator.simulate(
        scenarios.world(), RecordDisruption("CMD-14", disruption, scenarios.NOW)
    )
    assert result.snapshot.disruptions[disruption.id] == disruption
    assert result.effects[0].type == SimulationEffectType.DISRUPTION_RECORDED


def test_same_snapshot_and_command_produce_deterministic_result() -> None:
    initial = scenarios.world()
    command = ReserveInventory(
        "CMD-15",
        ReservationId("RES-D"),
        scenarios.ORDER,
        scenarios.LINE,
        scenarios.LOT,
        scenarios.q("7"),
        scenarios.NOW,
    )
    first = simulator.simulate(initial, command)
    second = simulator.simulate(initial, command)
    assert first.snapshot.version == second.snapshot.version
    assert first.snapshot.reservations == second.snapshot.reservations
    assert first.effects == second.effects
    assert first.snapshot == second.snapshot
