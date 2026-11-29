"""Deterministic supply-chain baseline fixture shared by demos and evaluation."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from supply_chain_agent.domain import (
    Carrier,
    CarrierId,
    CustomerOrder,
    CustomerOrderId,
    InventoryLocation,
    InventoryLocationId,
    InventoryLot,
    InventoryLotId,
    LotQualityStatus,
    Money,
    OrderLine,
    OrderLineId,
    OrderPriority,
    OrderStatus,
    Product,
    ProductId,
    ProductSubstitution,
    PurchaseOrder,
    PurchaseOrderId,
    PurchaseOrderLine,
    PurchaseOrderStatus,
    Quantity,
    RecoveryCandidate,
    RecoveryCandidateId,
    RecoveryCandidateStatus,
    RecoveryConstraint,
    RecoveryObjective,
    RecoveryObjectiveId,
    RecoveryObjectiveStatus,
    RecoveryReserveInventory,
    Route,
    RouteId,
    Shipment,
    ShipmentId,
    ShipmentLine,
    ShipmentStatus,
    SubstitutionId,
    SubstitutionStatus,
    Supplier,
    SupplierId,
    SupplierProductCapability,
    SupplierStatus,
    SupplyChainSnapshot,
    UnitOfMeasure,
)

NOW = datetime(2026, 11, 17, 13, 0, tzinfo=UTC)
PRODUCT = ProductId("SKU-100")
SUBSTITUTE = ProductId("SKU-100A")
SUPPLIER = SupplierId("SUP-1")
LOCATION = InventoryLocationId("WH-MTL")
LOT = InventoryLotId("LOT-100")
SUBSTITUTE_LOT = InventoryLotId("LOT-100A")
ORDER = CustomerOrderId("SO-100")
LINE = OrderLineId("SO-100-1")
OPEN_PO = PurchaseOrderId("PO-OPEN")
CARRIER = CarrierId("CARRIER-1")
ROUTE = RouteId("ROUTE-MTL-TOR")
ALTERNATIVE_ROUTE = RouteId("ROUTE-MTL-OTT")
SHIPMENT = ShipmentId("SHIP-100")
SUBSTITUTION = SubstitutionId("SUB-QUAL-1")
OBJECTIVE = RecoveryObjectiveId("REC-100")
CANDIDATE = RecoveryCandidateId("CAND-1")


def q(value: str | int | Decimal) -> Quantity:
    return Quantity.of(value, UnitOfMeasure.EACH)


def build_reference_world(
    substitution_status: SubstitutionStatus = SubstitutionStatus.APPROVED,
) -> SupplyChainSnapshot:
    product = Product(PRODUCT, "SKU-100", "Precision valve", UnitOfMeasure.EACH, True)
    substitute = Product(
        SUBSTITUTE,
        "SKU-100A",
        "Approved valve alternative",
        UnitOfMeasure.EACH,
        True,
    )
    supplier = Supplier(
        SUPPLIER,
        "Northstar Components",
        SupplierStatus.ACTIVE,
        {
            PRODUCT: SupplierProductCapability(
                PRODUCT, q("100"), timedelta(days=2), True
            )
        },
    )
    location = InventoryLocation(LOCATION, "MTL-01", "Quebec", True)
    lot = InventoryLot(
        LOT,
        PRODUCT,
        LOCATION,
        q("50"),
        LotQualityStatus.AVAILABLE,
        NOW + timedelta(days=60),
    )
    substitute_lot = InventoryLot(
        SUBSTITUTE_LOT,
        SUBSTITUTE,
        LOCATION,
        q("100"),
        LotQualityStatus.AVAILABLE,
        NOW + timedelta(days=60),
    )
    order_line = OrderLine(LINE, PRODUCT, q("40"), q("0"))
    order = CustomerOrder(
        ORDER,
        "CUSTOMER-ALPHA",
        OrderPriority.HIGH,
        OrderStatus.OPEN,
        NOW + timedelta(days=10),
        {LINE: order_line},
    )
    open_po = PurchaseOrder(
        OPEN_PO,
        SUPPLIER,
        NOW - timedelta(days=1),
        NOW + timedelta(days=3),
        PurchaseOrderStatus.CONFIRMED,
        (
            PurchaseOrderLine(
                PRODUCT, q("30"), q("0"), Money.of("12.50", "CAD")
            ),
        ),
    )
    route = Route(ROUTE, "Montreal", "Toronto", timedelta(days=3), True)
    alternative_route = Route(
        ALTERNATIVE_ROUTE, "Montreal", "Ottawa", timedelta(days=2), True
    )
    carrier = Carrier(CARRIER, "Reliable Freight", frozenset({ROUTE, ALTERNATIVE_ROUTE}), True)
    shipment = Shipment(
        SHIPMENT,
        CARRIER,
        ROUTE,
        (ShipmentLine(ORDER, LINE, PRODUCT, None, q("5"), q("5"), NOW),),
        NOW + timedelta(days=3),
        None,
        ShipmentStatus.IN_TRANSIT,
    )
    substitution = ProductSubstitution(
        SUBSTITUTION,
        PRODUCT,
        SUBSTITUTE,
        Decimal("2"),
        substitution_status,
        NOW - timedelta(days=5),
        NOW + timedelta(days=30),
    )
    objective = RecoveryObjective(
        OBJECTIVE,
        "Restore order SO-100 fulfillment",
        frozenset({ORDER}),
        order.due_at,
        frozenset(
            {
                RecoveryConstraint.NO_UNQUALIFIED_SUBSTITUTION,
                RecoveryConstraint.NO_OVER_ALLOCATION,
            }
        ),
        RecoveryObjectiveStatus.ACTIVE,
    )
    candidate = RecoveryCandidate(
        CANDIDATE,
        OBJECTIVE,
        "Reserve available stock",
        (RecoveryReserveInventory(ORDER, LINE, LOT, q("10")),),
        RecoveryCandidateStatus.PROPOSED,
        NOW,
    )
    return (
        SupplyChainSnapshot.builder(0, NOW)
        .product(product)
        .product(substitute)
        .substitution(substitution)
        .supplier(supplier)
        .location(location)
        .inventory_lot(lot)
        .inventory_lot(substitute_lot)
        .customer_order(order)
        .purchase_order(open_po)
        .route(route)
        .route(alternative_route)
        .carrier(carrier)
        .shipment(shipment)
        .recovery_objective(objective)
        .recovery_candidate(candidate)
        .build()
    )
