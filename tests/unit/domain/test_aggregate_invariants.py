from dataclasses import replace
from datetime import timedelta

import pytest

from supply_chain_agent.domain import (
    DomainViolation,
    DomainViolationCode,
    InventoryReservation,
    OrderLineId,
    Product,
    ProductId,
    ProductSubstitution,
    ReservationId,
    ReservationStatus,
    SubstitutionId,
    SubstitutionStatus,
    UnitOfMeasure,
)
from tests.support.scenarios import LINE, LOT, NOW, ORDER, PRODUCT, q, world


def test_purchase_order_lifecycle_invariants() -> None:
    from supply_chain_agent.domain import (
        Money,
        PurchaseOrder,
        PurchaseOrderId,
        PurchaseOrderLine,
        PurchaseOrderStatus,
        SupplierId,
    )

    def create(status: PurchaseOrderStatus, ordered: str, received: str) -> PurchaseOrder:
        return PurchaseOrder(
            PurchaseOrderId("PO-TEST"),
            SupplierId("SUP-PO-1"),
            NOW,
            NOW + timedelta(days=1),
            status,
            (
                PurchaseOrderLine(
                    ProductId("SKU-PO-1"),
                    q(ordered),
                    q(received),
                    Money.of("12.50", "CAD"),
                ),
            ),
        )

    with pytest.raises(ValueError, match="draft purchase order"):
        create(PurchaseOrderStatus.DRAFT, "10", "1")
    with pytest.raises(ValueError, match="fully received"):
        create(PurchaseOrderStatus.RECEIVED, "10", "9")
    with pytest.raises(ValueError, match="partially received"):
        create(PurchaseOrderStatus.PARTIALLY_RECEIVED, "10", "0")
    with pytest.raises(ValueError, match="partially received"):
        create(PurchaseOrderStatus.PARTIALLY_RECEIVED, "10", "10")
    partial = create(PurchaseOrderStatus.PARTIALLY_RECEIVED, "10", "4")
    assert partial.lines[0].open_quantity == q("6")


def test_snapshot_rejects_active_reservations_that_overallocate_physical_stock() -> None:
    initial = world()
    lot = initial.inventory_lot(LOT)
    overallocated_lot = replace(lot, quantity_on_hand=q("10"))
    reservation = InventoryReservation(
        ReservationId("RES-OVER"),
        ORDER,
        LINE,
        LOT,
        PRODUCT,
        None,
        q("11"),
        q("11"),
        ReservationStatus.ACTIVE,
        NOW,
    )
    with pytest.raises(DomainViolation) as exc_info:
        initial.to_builder().replace_inventory_lot(overallocated_lot).reservation(
            reservation
        ).build()
    assert exc_info.value.code == DomainViolationCode.INSUFFICIENT_INVENTORY


def test_snapshot_is_immutable_and_builder_copies_maps() -> None:
    initial = world()
    with pytest.raises(TypeError):
        initial.products[ProductId("P-2")] = Product(
            ProductId("P-2"), "P-2", "Another", UnitOfMeasure.EACH, True
        )
    builder = initial.to_builder()
    builder.version += 1
    rebuilt = builder.build()
    assert initial.version == 0
    assert rebuilt.version == 1
    assert initial.products == rebuilt.products


def test_snapshot_rejects_aggregate_map_key_that_differs_from_entity_id() -> None:
    initial = world()
    inconsistent_products = {ProductId("WRONG-KEY"): initial.products[PRODUCT]}

    with pytest.raises(DomainViolation) as exc_info:
        replace(initial, products=inconsistent_products)

    assert exc_info.value.code == DomainViolationCode.INVALID_REFERENCE


def test_snapshot_rejects_duplicate_skus_case_insensitively() -> None:
    initial = world()
    duplicate = Product(ProductId("P-DUP"), "sku-100", "Duplicate", UnitOfMeasure.EACH, True)
    with pytest.raises(DomainViolation) as exc_info:
        initial.to_builder().product(duplicate).build()
    assert exc_info.value.code == DomainViolationCode.DUPLICATE_SKU


def test_snapshot_rejects_overlapping_approved_substitution_windows() -> None:
    initial = world()
    overlapping = ProductSubstitution(
        SubstitutionId("SUB-OVERLAP"),
        PRODUCT,
        ProductId("SKU-100A"),
        2,
        SubstitutionStatus.APPROVED,
        NOW + timedelta(days=1),
        NOW + timedelta(days=5),
    )
    with pytest.raises(DomainViolation) as exc_info:
        initial.to_builder().substitution(overlapping).build()
    assert exc_info.value.code == DomainViolationCode.CONFLICT


def test_snapshot_rejects_unknown_order_line_in_reservation() -> None:
    initial = world()
    bad_reservation = InventoryReservation(
        ReservationId("RES-UNKNOWN-LINE"),
        ORDER,
        OrderLineId("MISSING-LINE"),
        LOT,
        PRODUCT,
        None,
        q("1"),
        q("1"),
        ReservationStatus.ACTIVE,
        NOW,
    )
    with pytest.raises(DomainViolation) as exc_info:
        initial.to_builder().reservation(bad_reservation).build()
    assert exc_info.value.code == DomainViolationCode.INVALID_REFERENCE
