"""Immutable, versioned supply-chain world snapshot with cross-entity invariants."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from typing import TypeVar

from .catalog import Product, ProductSubstitution
from .common import DomainViolation, DomainViolationCode, Quantity
from .disruption import Disruption
from .enums import (
    OrderStatus,
    ReservationStatus,
    ShipmentStatus,
    SubstitutionStatus,
)
from .identifiers import (
    CarrierId,
    CustomerOrderId,
    DisruptionId,
    InventoryLocationId,
    InventoryLotId,
    OrderLineId,
    ProductId,
    PurchaseOrderId,
    RecoveryCandidateId,
    RecoveryObjectiveId,
    ReservationId,
    RouteId,
    ShipmentId,
    SubstitutionId,
    SupplierId,
)
from .inventory import InventoryLocation, InventoryLot, InventoryReservation
from .logistics import Carrier, Route, Shipment
from .orders import CustomerOrder
from .procurement import PurchaseOrder
from .recovery import RecoveryCandidate, RecoveryObjective
from .supplier import Supplier

K = TypeVar("K")
V = TypeVar("V")


def _immutable_map[K, V](values: Mapping[K, V], collection_name: str) -> Mapping[K, V]:
    copied = dict(values)
    for key, entity in copied.items():
        entity_id = getattr(entity, "id", None)
        if key != entity_id:
            raise DomainViolation(
                DomainViolationCode.INVALID_REFERENCE,
                f"{collection_name} map key does not match entity identifier: {key}",
            )
    return MappingProxyType(copied)


def _require(values: Mapping[K, V], key: K, description: str) -> V:
    value = values.get(key)
    if value is None:
        raise DomainViolation(
            DomainViolationCode.INVALID_REFERENCE,
            f"Unknown {description}: {key}",
        )
    return value


def _invalid_reference(message: str) -> None:
    raise DomainViolation(DomainViolationCode.INVALID_REFERENCE, message)


def _add(left: Quantity | None, right: Quantity) -> Quantity:
    return right if left is None else left.plus(right)


@dataclass(frozen=True, slots=True)
class SupplyChainSnapshot:
    version: int
    captured_at: datetime
    products: Mapping[ProductId, Product] = field(default_factory=dict)
    substitutions: Mapping[SubstitutionId, ProductSubstitution] = field(default_factory=dict)
    suppliers: Mapping[SupplierId, Supplier] = field(default_factory=dict)
    locations: Mapping[InventoryLocationId, InventoryLocation] = field(default_factory=dict)
    inventory_lots: Mapping[InventoryLotId, InventoryLot] = field(default_factory=dict)
    customer_orders: Mapping[CustomerOrderId, CustomerOrder] = field(default_factory=dict)
    purchase_orders: Mapping[PurchaseOrderId, PurchaseOrder] = field(default_factory=dict)
    carriers: Mapping[CarrierId, Carrier] = field(default_factory=dict)
    routes: Mapping[RouteId, Route] = field(default_factory=dict)
    shipments: Mapping[ShipmentId, Shipment] = field(default_factory=dict)
    reservations: Mapping[ReservationId, InventoryReservation] = field(default_factory=dict)
    disruptions: Mapping[DisruptionId, Disruption] = field(default_factory=dict)
    recovery_objectives: Mapping[RecoveryObjectiveId, RecoveryObjective] = field(
        default_factory=dict
    )
    recovery_candidates: Mapping[RecoveryCandidateId, RecoveryCandidate] = field(
        default_factory=dict
    )

    def __post_init__(self) -> None:
        if self.version < 0:
            raise ValueError("version cannot be negative")
        if self.captured_at.tzinfo is None or self.captured_at.utcoffset() is None:
            raise ValueError("captured_at must be timezone-aware")
        for name in (
            "products",
            "substitutions",
            "suppliers",
            "locations",
            "inventory_lots",
            "customer_orders",
            "purchase_orders",
            "carriers",
            "routes",
            "shipments",
            "reservations",
            "disruptions",
            "recovery_objectives",
            "recovery_candidates",
        ):
            object.__setattr__(self, name, _immutable_map(getattr(self, name), name))
        self._validate_references_and_balances()

    @classmethod
    def builder(cls, version: int, captured_at: datetime) -> SnapshotBuilder:
        return SnapshotBuilder(version, captured_at)

    def to_builder(self) -> SnapshotBuilder:
        return SnapshotBuilder.from_snapshot(self)

    def product(self, entity_id: ProductId) -> Product:
        return _require(self.products, entity_id, "product")

    def supplier(self, entity_id: SupplierId) -> Supplier:
        return _require(self.suppliers, entity_id, "supplier")

    def inventory_lot(self, entity_id: InventoryLotId) -> InventoryLot:
        return _require(self.inventory_lots, entity_id, "inventory lot")

    def customer_order(self, entity_id: CustomerOrderId) -> CustomerOrder:
        return _require(self.customer_orders, entity_id, "customer order")

    def purchase_order(self, entity_id: PurchaseOrderId) -> PurchaseOrder:
        return _require(self.purchase_orders, entity_id, "purchase order")

    def shipment(self, entity_id: ShipmentId) -> Shipment:
        return _require(self.shipments, entity_id, "shipment")

    def reservation(self, entity_id: ReservationId) -> InventoryReservation:
        return _require(self.reservations, entity_id, "reservation")

    def approved_substitution(
        self, required_product_id: ProductId, substitute_product_id: ProductId, at: datetime
    ) -> ProductSubstitution | None:
        return next(
            (
                rule
                for rule in self.substitutions.values()
                if rule.required_product_id == required_product_id
                and rule.substitute_product_id == substitute_product_id
                and rule.approved_at(at)
            ),
            None,
        )

    def reserved_physical_quantity(self, lot_id: InventoryLotId) -> Quantity:
        lot = self.inventory_lot(lot_id)
        total = Quantity.zero(lot.quantity_on_hand.unit)
        for reservation in self.reservations.values():
            if reservation.lot_id == lot_id and reservation.status == ReservationStatus.ACTIVE:
                total = total.plus(reservation.reserved_quantity)
        return total

    def available_inventory(self, lot_id: InventoryLotId, at: datetime) -> Quantity:
        lot = self.inventory_lot(lot_id)
        return lot.available_quantity(self.reserved_physical_quantity(lot_id), at)

    def reserved_fulfillment_quantity(
        self, order_id: CustomerOrderId, line_id: OrderLineId
    ) -> Quantity:
        order = self.customer_order(order_id)
        line = order.lines.get(line_id)
        if line is None:
            raise DomainViolation(DomainViolationCode.NOT_FOUND, f"Order line not found: {line_id}")
        total = Quantity.zero(line.requested_quantity.unit)
        for reservation in self.reservations.values():
            if (
                reservation.order_id == order_id
                and reservation.order_line_id == line_id
                and reservation.status == ReservationStatus.ACTIVE
            ):
                total = total.plus(reservation.fulfillment_quantity)
        return total

    def committed_shipment_fulfillment_quantity(
        self, order_id: CustomerOrderId, line_id: OrderLineId
    ) -> Quantity:
        return self._shipment_quantity(
            order_id,
            line_id,
            {
                ShipmentStatus.PLANNED,
                ShipmentStatus.DISPATCHED,
                ShipmentStatus.IN_TRANSIT,
                ShipmentStatus.DELAYED,
            },
        )

    def delivered_shipment_quantity(
        self, order_id: CustomerOrderId, line_id: OrderLineId
    ) -> Quantity:
        return self._shipment_quantity(order_id, line_id, {ShipmentStatus.DELIVERED})

    def _shipment_quantity(
        self,
        order_id: CustomerOrderId,
        line_id: OrderLineId,
        statuses: set[ShipmentStatus],
    ) -> Quantity:
        order = self.customer_order(order_id)
        order_line = order.lines.get(line_id)
        if order_line is None:
            raise DomainViolation(DomainViolationCode.NOT_FOUND, f"Order line not found: {line_id}")
        total = Quantity.zero(order_line.requested_quantity.unit)
        for shipment in self.shipments.values():
            if shipment.status not in statuses:
                continue
            for shipment_line in shipment.lines:
                if shipment_line.order_id == order_id and shipment_line.order_line_id == line_id:
                    total = total.plus(shipment_line.fulfillment_quantity)
        return total

    def open_supplier_commitment(self, supplier_id: SupplierId, product_id: ProductId) -> Quantity:
        supplier = self.suppliers.get(supplier_id)
        if supplier is None:
            raise DomainViolation(
                DomainViolationCode.NOT_FOUND,
                f"Supplier not found: {supplier_id}",
            )
        capability = supplier.capability(product_id)
        if capability is None:
            raise DomainViolation(
                DomainViolationCode.UNQUALIFIED_SUPPLIER,
                f"Supplier is not qualified for product {product_id}",
            )
        total = Quantity.zero(capability.capacity.unit)
        for purchase_order in self.purchase_orders.values():
            if (
                purchase_order.supplier_id == supplier_id
                and purchase_order.status.consumes_supplier_capacity
            ):
                for line in purchase_order.lines:
                    if line.product_id == product_id:
                        total = total.plus(line.open_quantity)
        return total

    def _validate_references_and_balances(self) -> None:
        self._validate_unique_skus()
        for supplier in self.suppliers.values():
            for capability in supplier.capabilities.values():
                product = _require(
                    self.products, capability.product_id, "supplier capability product"
                )
                if product.unit != capability.capacity.unit:
                    _invalid_reference(f"Supplier capacity unit mismatch for {product.sku}")
        for lot in self.inventory_lots.values():
            product = _require(self.products, lot.product_id, "inventory product")
            _require(self.locations, lot.location_id, "inventory location")
            if product.unit != lot.quantity_on_hand.unit:
                _invalid_reference(f"Inventory unit mismatch for lot {lot.id}")
        for rule in self.substitutions.values():
            required = _require(
                self.products, rule.required_product_id, "substitution required product"
            )
            substitute = _require(self.products, rule.substitute_product_id, "substitution product")
            if required.unit != substitute.unit:
                _invalid_reference(f"M1 substitution requires identical units for {rule.id}")
        self._validate_substitution_windows()
        for order in self.customer_orders.values():
            for line in order.lines.values():
                product = _require(self.products, line.product_id, "order-line product")
                if product.unit != line.requested_quantity.unit:
                    _invalid_reference(f"Order-line unit mismatch: {line.id}")
        for order in self.purchase_orders.values():
            _require(self.suppliers, order.supplier_id, "purchase-order supplier")
            for line in order.lines:
                product = _require(self.products, line.product_id, "purchase-order product")
                if product.unit != line.ordered_quantity.unit:
                    _invalid_reference(f"Purchase-order unit mismatch: {line.product_id}")
        for carrier in self.carriers.values():
            for route_id in carrier.supported_routes:
                _require(self.routes, route_id, "carrier route")
        for shipment in self.shipments.values():
            _require(self.carriers, shipment.carrier_id, "shipment carrier")
            route = _require(self.routes, shipment.route_id, "shipment route")
            if route.id not in carrier.supported_routes:
                _invalid_reference(f"Carrier does not support shipment route: {shipment.id}")
            for shipment_line in shipment.lines:
                order = _require(self.customer_orders, shipment_line.order_id, "shipment order")
                order_line = order.lines.get(shipment_line.order_line_id)
                if order_line is None:
                    _invalid_reference(
                        f"Shipment line references an unknown customer order line: {shipment.id}"
                    )
                shipped_product = _require(
                    self.products, shipment_line.product_id, "shipment product"
                )
                required_product = _require(
                    self.products, order_line.product_id, "shipment required product"
                )
                if (
                    shipped_product.unit != shipment_line.shipped_quantity.unit
                    or required_product.unit != shipment_line.fulfillment_quantity.unit
                ):
                    _invalid_reference("Shipment quantity unit mismatch")
                if shipment_line.product_id == order_line.product_id:
                    if (
                        shipment_line.substitution_id is not None
                        or shipment_line.shipped_quantity != shipment_line.fulfillment_quantity
                    ):
                        _invalid_reference(
                            "Exact-product shipment must not cite a substitution and "
                            "quantities must match"
                        )
                else:
                    if shipment_line.substitution_id is None:
                        _invalid_reference("Substitute shipment requires a substitution rule")
                    rule = _require(
                        self.substitutions,
                        shipment_line.substitution_id,
                        "shipment substitution rule",
                    )
                    if (
                        rule.required_product_id != order_line.product_id
                        or rule.substitute_product_id != shipment_line.product_id
                        or not rule.approved_at(shipment_line.allocated_at)
                    ):
                        _invalid_reference(
                            "Shipment substitution rule was not valid when the shipment "
                            "line was allocated"
                        )
                    expected = shipment_line.fulfillment_quantity.multiplied_by(
                        rule.substitute_units_per_required_unit
                    )
                    if expected != shipment_line.shipped_quantity:
                        _invalid_reference(
                            "Shipment substitute quantity does not match the approved ratio"
                        )
        self._validate_reservations()
        self._validate_order_fulfillment_commitments()
        for objective in self.recovery_objectives.values():
            for order_id in objective.affected_orders:
                _require(self.customer_orders, order_id, "recovery objective order")
        for candidate in self.recovery_candidates.values():
            _require(
                self.recovery_objectives,
                candidate.objective_id,
                "recovery candidate objective",
            )

    def _validate_unique_skus(self) -> None:
        seen: set[str] = set()
        for product in self.products.values():
            key = product.sku.upper()
            if key in seen:
                raise DomainViolation(
                    DomainViolationCode.DUPLICATE_SKU,
                    f"Duplicate product SKU {product.sku}",
                )
            seen.add(key)

    def _validate_substitution_windows(self) -> None:
        approved = [
            rule
            for rule in self.substitutions.values()
            if rule.status == SubstitutionStatus.APPROVED
        ]
        for index, first in enumerate(approved):
            for second in approved[index + 1 :]:
                if (
                    first.required_product_id == second.required_product_id
                    and first.substitute_product_id == second.substitute_product_id
                    and _intervals_overlap(
                        first.valid_from, first.valid_until, second.valid_from, second.valid_until
                    )
                ):
                    raise DomainViolation(
                        DomainViolationCode.CONFLICT,
                        "Overlapping approved substitution rules for "
                        f"{first.required_product_id} -> {first.substitute_product_id}",
                    )

    def _validate_order_fulfillment_commitments(self) -> None:
        for order in self.customer_orders.values():
            for line in order.lines.values():
                reserved = self.reserved_fulfillment_quantity(order.id, line.id)
                shipped = self.committed_shipment_fulfillment_quantity(order.id, line.id)
                delivered = self.delivered_shipment_quantity(order.id, line.id)
                if delivered > line.fulfilled_quantity:
                    raise DomainViolation(
                        DomainViolationCode.CONFLICT,
                        "Delivered shipment quantity exceeds recorded fulfillment for "
                        f"{order.id}/{line.id}",
                    )
                committed = line.fulfilled_quantity.plus(reserved).plus(shipped)
                if committed > line.requested_quantity:
                    raise DomainViolation(
                        DomainViolationCode.ORDER_QUANTITY_EXCEEDED,
                        "Fulfilled, reserved and in-flight shipment quantities exceed demand for "
                        f"{order.id}/{line.id}",
                    )
                if (
                    order.status == OrderStatus.FULFILLED
                    and line.fulfilled_quantity != line.requested_quantity
                ):
                    _invalid_reference(
                        f"FULFILLED order contains an unfulfilled line: {order.id}/{line.id}"
                    )

    def _validate_reservations(self) -> None:
        physical_totals: dict[InventoryLotId, Quantity] = {}
        fulfillment_totals: dict[tuple[CustomerOrderId, OrderLineId], Quantity] = {}
        for reservation in self.reservations.values():
            lot = _require(self.inventory_lots, reservation.lot_id, "reservation lot")
            order = _require(self.customer_orders, reservation.order_id, "reservation order")
            line = order.lines.get(reservation.order_line_id)
            if line is None:
                _invalid_reference(
                    f"Reservation references an unknown order line: {reservation.id}"
                )
            if lot.product_id != reservation.reserved_product_id:
                _invalid_reference("Reservation product does not match lot")
            actual_product = _require(
                self.products, reservation.reserved_product_id, "reservation product"
            )
            required_product = _require(
                self.products, line.product_id, "reservation required product"
            )
            if (
                actual_product.unit != reservation.reserved_quantity.unit
                or required_product.unit != reservation.fulfillment_quantity.unit
            ):
                _invalid_reference(f"Reservation quantity unit mismatch: {reservation.id}")
            if reservation.reserved_product_id == line.product_id:
                if reservation.substitution_id is not None:
                    _invalid_reference(
                        "Exact-product reservation must not name a substitution rule"
                    )
                if reservation.reserved_quantity != reservation.fulfillment_quantity:
                    _invalid_reference("Exact-product reservation quantities must match")
            else:
                if reservation.substitution_id is None:
                    _invalid_reference(
                        "Substitute reservation requires an approved substitution rule"
                    )
                rule = _require(
                    self.substitutions, reservation.substitution_id, "reservation substitution rule"
                )
                if (
                    rule.required_product_id != line.product_id
                    or rule.substitute_product_id != reservation.reserved_product_id
                    or not rule.approved_at(reservation.created_at)
                ):
                    _invalid_reference(
                        "Reservation substitution rule was not valid at reservation time"
                    )
                expected = reservation.fulfillment_quantity.multiplied_by(
                    rule.substitute_units_per_required_unit
                )
                if expected != reservation.reserved_quantity:
                    _invalid_reference("Substitution quantity ratio mismatch")
            if reservation.status == ReservationStatus.ACTIVE:
                physical_totals[lot.id] = _add(
                    physical_totals.get(lot.id), reservation.reserved_quantity
                )
                key = (reservation.order_id, reservation.order_line_id)
                fulfillment_totals[key] = _add(
                    fulfillment_totals.get(key), reservation.fulfillment_quantity
                )
        for lot_id, reserved in physical_totals.items():
            on_hand = self.inventory_lots[lot_id].quantity_on_hand
            if reserved > on_hand:
                raise DomainViolation(
                    DomainViolationCode.INSUFFICIENT_INVENTORY,
                    f"Active reservations exceed on-hand quantity for lot {lot_id}",
                )
        for (order_id, line_id), reserved in fulfillment_totals.items():
            line = self.customer_orders[order_id].lines[line_id]
            if line.fulfilled_quantity.plus(reserved) > line.requested_quantity:
                raise DomainViolation(
                    DomainViolationCode.ORDER_QUANTITY_EXCEEDED,
                    f"Fulfilled plus reserved quantity exceeds demand for {order_id}/{line_id}",
                )


def _intervals_overlap(
    first_start: datetime,
    first_end: datetime | None,
    second_start: datetime,
    second_end: datetime | None,
) -> bool:
    first_before_second_end = second_end is None or first_start < second_end
    second_before_first_end = first_end is None or second_start < first_end
    return first_before_second_end and second_before_first_end


@dataclass(slots=True)
class SnapshotBuilder:
    version: int
    captured_at: datetime
    products: dict[ProductId, Product] = field(default_factory=dict)
    substitutions: dict[SubstitutionId, ProductSubstitution] = field(default_factory=dict)
    suppliers: dict[SupplierId, Supplier] = field(default_factory=dict)
    locations: dict[InventoryLocationId, InventoryLocation] = field(default_factory=dict)
    inventory_lots: dict[InventoryLotId, InventoryLot] = field(default_factory=dict)
    customer_orders: dict[CustomerOrderId, CustomerOrder] = field(default_factory=dict)
    purchase_orders: dict[PurchaseOrderId, PurchaseOrder] = field(default_factory=dict)
    carriers: dict[CarrierId, Carrier] = field(default_factory=dict)
    routes: dict[RouteId, Route] = field(default_factory=dict)
    shipments: dict[ShipmentId, Shipment] = field(default_factory=dict)
    reservations: dict[ReservationId, InventoryReservation] = field(default_factory=dict)
    disruptions: dict[DisruptionId, Disruption] = field(default_factory=dict)
    recovery_objectives: dict[RecoveryObjectiveId, RecoveryObjective] = field(default_factory=dict)
    recovery_candidates: dict[RecoveryCandidateId, RecoveryCandidate] = field(default_factory=dict)

    @classmethod
    def from_snapshot(cls, snapshot: SupplyChainSnapshot) -> SnapshotBuilder:
        return cls(
            snapshot.version,
            snapshot.captured_at,
            dict(snapshot.products),
            dict(snapshot.substitutions),
            dict(snapshot.suppliers),
            dict(snapshot.locations),
            dict(snapshot.inventory_lots),
            dict(snapshot.customer_orders),
            dict(snapshot.purchase_orders),
            dict(snapshot.carriers),
            dict(snapshot.routes),
            dict(snapshot.shipments),
            dict(snapshot.reservations),
            dict(snapshot.disruptions),
            dict(snapshot.recovery_objectives),
            dict(snapshot.recovery_candidates),
        )

    def _put(self, collection: dict[K, V], key: K, value: V) -> SnapshotBuilder:
        if key in collection:
            raise DomainViolation(
                DomainViolationCode.DUPLICATE_ID,
                f"Duplicate domain identifier: {key}",
            )
        collection[key] = value
        return self

    def _replace(self, collection: dict[K, V], key: K, value: V) -> SnapshotBuilder:
        if key not in collection:
            raise DomainViolation(
                DomainViolationCode.NOT_FOUND,
                f"Cannot replace missing domain identifier: {key}",
            )
        collection[key] = value
        return self

    def product(self, value: Product) -> SnapshotBuilder:
        return self._put(self.products, value.id, value)

    def substitution(self, value: ProductSubstitution) -> SnapshotBuilder:
        return self._put(self.substitutions, value.id, value)

    def supplier(self, value: Supplier) -> SnapshotBuilder:
        return self._put(self.suppliers, value.id, value)

    def location(self, value: InventoryLocation) -> SnapshotBuilder:
        return self._put(self.locations, value.id, value)

    def inventory_lot(self, value: InventoryLot) -> SnapshotBuilder:
        return self._put(self.inventory_lots, value.id, value)

    def customer_order(self, value: CustomerOrder) -> SnapshotBuilder:
        return self._put(self.customer_orders, value.id, value)

    def purchase_order(self, value: PurchaseOrder) -> SnapshotBuilder:
        return self._put(self.purchase_orders, value.id, value)

    def carrier(self, value: Carrier) -> SnapshotBuilder:
        return self._put(self.carriers, value.id, value)

    def route(self, value: Route) -> SnapshotBuilder:
        return self._put(self.routes, value.id, value)

    def shipment(self, value: Shipment) -> SnapshotBuilder:
        return self._put(self.shipments, value.id, value)

    def reservation(self, value: InventoryReservation) -> SnapshotBuilder:
        return self._put(self.reservations, value.id, value)

    def disruption(self, value: Disruption) -> SnapshotBuilder:
        return self._put(self.disruptions, value.id, value)

    def recovery_objective(self, value: RecoveryObjective) -> SnapshotBuilder:
        return self._put(self.recovery_objectives, value.id, value)

    def recovery_candidate(self, value: RecoveryCandidate) -> SnapshotBuilder:
        return self._put(self.recovery_candidates, value.id, value)

    def replace_supplier(self, value: Supplier) -> SnapshotBuilder:
        return self._replace(self.suppliers, value.id, value)

    def replace_inventory_lot(self, value: InventoryLot) -> SnapshotBuilder:
        return self._replace(self.inventory_lots, value.id, value)

    def replace_customer_order(self, value: CustomerOrder) -> SnapshotBuilder:
        return self._replace(self.customer_orders, value.id, value)

    def replace_shipment(self, value: Shipment) -> SnapshotBuilder:
        return self._replace(self.shipments, value.id, value)

    def replace_reservation(self, value: InventoryReservation) -> SnapshotBuilder:
        return self._replace(self.reservations, value.id, value)

    def build(self) -> SupplyChainSnapshot:
        return SupplyChainSnapshot(
            self.version,
            self.captured_at,
            self.products,
            self.substitutions,
            self.suppliers,
            self.locations,
            self.inventory_lots,
            self.customer_orders,
            self.purchase_orders,
            self.carriers,
            self.routes,
            self.shipments,
            self.reservations,
            self.disruptions,
            self.recovery_objectives,
            self.recovery_candidates,
        )


__all__ = ["SnapshotBuilder", "SupplyChainSnapshot"]
