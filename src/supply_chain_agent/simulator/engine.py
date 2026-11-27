"""Pure deterministic supply-chain world transition engine."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from ..domain.common import DomainViolation, DomainViolationCode, Quantity
from ..domain.enums import (
    LotQualityStatus,
    OrderStatus,
    PurchaseOrderStatus,
    ReservationStatus,
    ShipmentStatus,
    SupplierStatus,
)
from ..domain.identifiers import ProductId
from ..domain.inventory import InventoryReservation
from ..domain.logistics import Shipment
from ..domain.world import SnapshotBuilder, SupplyChainSnapshot
from .commands import (
    ApplyQualityHold,
    ChangeOrderDemand,
    DelayShipment,
    PlacePurchaseOrder,
    RecordDisruption,
    ReduceSupplierCapacity,
    ReleaseReservation,
    ReserveInventory,
    RerouteShipment,
    SimulationCommand,
)
from .effects import SimulationEffect, SimulationEffectType
from .result import SimulationResult


class SupplyChainSimulator:
    """Validate and apply one modeled transition without database/network/operational effects."""

    def simulate(
        self,
        current: SupplyChainSnapshot,
        command: SimulationCommand,
    ) -> SimulationResult:
        effects: list[SimulationEffect] = []
        if isinstance(command, ReduceSupplierCapacity):
            next_snapshot = self._reduce_supplier_capacity(current, command, effects)
        elif isinstance(command, PlacePurchaseOrder):
            next_snapshot = self._place_purchase_order(current, command, effects)
        elif isinstance(command, ApplyQualityHold):
            next_snapshot = self._apply_quality_hold(current, command, effects)
        elif isinstance(command, DelayShipment):
            next_snapshot = self._delay_shipment(current, command, effects)
        elif isinstance(command, RerouteShipment):
            next_snapshot = self._reroute_shipment(current, command, effects)
        elif isinstance(command, ReserveInventory):
            next_snapshot = self._reserve_inventory(current, command, effects)
        elif isinstance(command, ReleaseReservation):
            next_snapshot = self._release_reservation(current, command, effects)
        elif isinstance(command, ChangeOrderDemand):
            next_snapshot = self._change_order_demand(current, command, effects)
        elif isinstance(command, RecordDisruption):
            next_snapshot = self._record_disruption(current, command, effects)
        else:  # Defensive: the command union is closed for type checking, not at runtime.
            raise TypeError(f"Unsupported simulation command: {type(command).__name__}")
        return SimulationResult(
            command.command_id,
            current.version,
            next_snapshot.version,
            next_snapshot,
            tuple(effects),
        )

    def _reduce_supplier_capacity(
        self,
        current: SupplyChainSnapshot,
        command: ReduceSupplierCapacity,
        effects: list[SimulationEffect],
    ) -> SupplyChainSnapshot:
        supplier = current.supplier(command.supplier_id)
        capability = supplier.capability(command.product_id)
        if capability is None:
            raise DomainViolation(
                DomainViolationCode.UNQUALIFIED_SUPPLIER,
                f"Supplier {supplier.id} is not qualified for product {command.product_id}",
            )
        if capability.capacity.unit != command.new_capacity.unit:
            raise DomainViolation(
                DomainViolationCode.INVALID_QUANTITY,
                "Supplier capacity unit mismatch",
            )
        if command.new_capacity >= capability.capacity:
            raise DomainViolation(
                DomainViolationCode.INVALID_TRANSITION,
                "ReduceSupplierCapacity requires a strictly lower capacity",
            )
        changed_supplier = supplier.with_capability(
            capability.with_capacity(command.new_capacity)
        )
        committed = current.open_supplier_commitment(command.supplier_id, command.product_id)
        effects.append(
            _effect(
                SimulationEffectType.SUPPLIER_CAPACITY_REDUCED,
                "Supplier product capacity reduced from "
                f"{capability.capacity} to {command.new_capacity}",
                {str(supplier.id), str(command.product_id)},
                {
                    "previousCapacity": str(capability.capacity),
                    "newCapacity": str(command.new_capacity),
                },
            )
        )
        if committed > command.new_capacity:
            references = {str(supplier.id), str(command.product_id)}
            for order in current.purchase_orders.values():
                if (
                    order.supplier_id == supplier.id
                    and order.status.consumes_supplier_capacity
                    and any(
                        line.product_id == command.product_id and line.open_quantity.is_positive()
                        for line in order.lines
                    )
                ):
                    references.add(str(order.id))
            effects.append(
                _effect(
                    SimulationEffectType.OPEN_PURCHASE_ORDERS_AT_RISK,
                    "Open supplier commitments exceed the reduced planning-horizon capacity",
                    references,
                    {
                        "openCommitment": str(committed),
                        "newCapacity": str(command.new_capacity),
                    },
                )
            )
        return self._advance(
            current,
            command.occurred_at,
            lambda builder: builder.replace_supplier(changed_supplier),
        )

    def _place_purchase_order(
        self,
        current: SupplyChainSnapshot,
        command: PlacePurchaseOrder,
        effects: list[SimulationEffect],
    ) -> SupplyChainSnapshot:
        draft = command.purchase_order
        if draft.status != PurchaseOrderStatus.DRAFT:
            raise DomainViolation(
                DomainViolationCode.INVALID_STATE,
                "Only a DRAFT purchase order can be placed",
            )
        if draft.id in current.purchase_orders:
            raise DomainViolation(
                DomainViolationCode.DUPLICATE_ID,
                f"Purchase order already exists: {draft.id}",
            )
        supplier = current.supplier(draft.supplier_id)
        if supplier.status != SupplierStatus.ACTIVE:
            raise DomainViolation(
                DomainViolationCode.INVALID_STATE,
                f"Supplier is not active: {supplier.id}",
            )

        requested_by_product: dict[ProductId, Quantity] = {}
        for line in draft.lines:
            existing = requested_by_product.get(line.product_id)
            requested_by_product[line.product_id] = (
                line.open_quantity if existing is None else existing.plus(line.open_quantity)
            )
        for product_id, requested in requested_by_product.items():
            capability = supplier.capability(product_id)
            if capability is None:
                raise DomainViolation(
                    DomainViolationCode.UNQUALIFIED_SUPPLIER,
                    f"Supplier is not qualified for product {product_id}",
                )
            if not capability.quality_qualified:
                raise DomainViolation(
                    DomainViolationCode.UNQUALIFIED_SUPPLIER,
                    f"Supplier lacks required quality qualification for {product_id}",
                )
            if requested.unit != capability.capacity.unit:
                raise DomainViolation(
                    DomainViolationCode.INVALID_QUANTITY,
                    "Purchase-order quantity unit mismatch",
                )
            earliest_delivery = draft.created_at + capability.lead_time
            if draft.expected_delivery_at < earliest_delivery:
                raise DomainViolation(
                    DomainViolationCode.INVALID_DATE,
                    f"Expected delivery is earlier than supplier lead time for {product_id}",
                )
            committed = current.open_supplier_commitment(supplier.id, product_id)
            if committed.plus(requested) > capability.capacity:
                raise DomainViolation(
                    DomainViolationCode.CAPACITY_EXCEEDED,
                    "Purchase order would exceed supplier capacity for "
                    f"{product_id}: existing={committed}, requested={requested}, "
                    f"capacity={capability.capacity}",
                )
        placed = draft.with_status(PurchaseOrderStatus.PLACED)
        effects.append(
            _effect(
                SimulationEffectType.PURCHASE_ORDER_PLACED,
                "Purchase order placed in the simulation model; "
                "no external supplier communication occurred",
                {str(placed.id), str(supplier.id)},
                {"status": placed.status.value},
            )
        )
        return self._advance(
            current,
            command.occurred_at,
            lambda builder: builder.purchase_order(placed),
        )

    def _apply_quality_hold(
        self,
        current: SupplyChainSnapshot,
        command: ApplyQualityHold,
        effects: list[SimulationEffect],
    ) -> SupplyChainSnapshot:
        lot = current.inventory_lot(command.lot_id)
        if lot.quality_status == LotQualityStatus.QUALITY_HOLD:
            raise DomainViolation(
                DomainViolationCode.INVALID_STATE,
                "Inventory lot is already on quality hold",
            )
        held = lot.apply_quality_hold(command.reason, command.occurred_at)
        effects.append(
            _effect(
                SimulationEffectType.QUALITY_HOLD_APPLIED,
                "Inventory lot is blocked from new reservations pending quality disposition",
                {str(lot.id)},
                {"reason": command.reason},
            )
        )
        at_risk = {str(lot.id)}
        for reservation in current.reservations.values():
            if (
                reservation.lot_id == lot.id
                and reservation.status == ReservationStatus.ACTIVE
            ):
                at_risk.add(str(reservation.id))
        if len(at_risk) > 1:
            effects.append(
                _effect(
                    SimulationEffectType.ACTIVE_RESERVATIONS_AT_RISK,
                    "Existing reservations reference a lot newly placed on quality hold",
                    at_risk,
                    {},
                )
            )
        return self._advance(
            current,
            command.occurred_at,
            lambda builder: builder.replace_inventory_lot(held),
        )

    def _delay_shipment(
        self,
        current: SupplyChainSnapshot,
        command: DelayShipment,
        effects: list[SimulationEffect],
    ) -> SupplyChainSnapshot:
        shipment = current.shipment(command.shipment_id)
        if shipment.status in {ShipmentStatus.DELIVERED, ShipmentStatus.CANCELLED}:
            raise DomainViolation(
                DomainViolationCode.INVALID_STATE,
                f"Delivered or cancelled shipments cannot be delayed: {shipment.id}",
            )
        if command.revised_arrival_at <= shipment.expected_arrival_at:
            raise DomainViolation(
                DomainViolationCode.INVALID_DATE,
                "Revised arrival must be later than the current expected arrival",
            )
        changed = shipment.delayed_until(command.revised_arrival_at)
        affected = {str(shipment.id)} | {str(order_id) for order_id in shipment.affected_orders}
        effects.append(
            _effect(
                SimulationEffectType.SHIPMENT_DELAYED,
                "Shipment expected arrival moved from "
                f"{shipment.expected_arrival_at.isoformat()} to "
                f"{command.revised_arrival_at.isoformat()}; affected orders require reassessment",
                affected,
                {"reason": command.reason},
            )
        )
        return self._advance(
            current,
            command.occurred_at,
            lambda builder: builder.replace_shipment(changed),
        )

    def _reroute_shipment(
        self,
        current: SupplyChainSnapshot,
        command: RerouteShipment,
        effects: list[SimulationEffect],
    ) -> SupplyChainSnapshot:
        shipment = current.shipment(command.shipment_id)
        if shipment.status not in {ShipmentStatus.PLANNED, ShipmentStatus.DELAYED}:
            raise DomainViolation(
                DomainViolationCode.INVALID_STATE,
                f"Only planned or delayed shipments can be rerouted: {shipment.id}",
            )
        if shipment.route_id == command.new_route_id:
            raise DomainViolation(
                DomainViolationCode.INVALID_TRANSITION,
                "A shipment cannot be rerouted to its current route",
            )
        route = current.routes.get(command.new_route_id)
        if route is None:
            raise DomainViolation(
                DomainViolationCode.NOT_FOUND,
                f"Route not found: {command.new_route_id}",
            )
        if not route.active:
            raise DomainViolation(
                DomainViolationCode.INVALID_STATE,
                f"Target route is inactive: {route.id}",
            )
        carrier = current.carriers.get(shipment.carrier_id)
        if carrier is None:
            raise DomainViolation(
                DomainViolationCode.NOT_FOUND,
                f"Carrier not found: {shipment.carrier_id}",
            )
        if not carrier.active or route.id not in carrier.supported_routes:
            raise DomainViolation(
                DomainViolationCode.INVALID_STATE,
                f"Carrier is not active and qualified for target route {route.id}",
            )
        earliest_arrival = command.occurred_at + route.transit_time
        if command.revised_arrival_at < earliest_arrival:
            raise DomainViolation(
                DomainViolationCode.INVALID_DATE,
                "Revised arrival is earlier than the target route's modeled transit time",
            )
        rerouted = Shipment(
            shipment.id,
            shipment.carrier_id,
            route.id,
            shipment.lines,
            command.revised_arrival_at,
            None,
            ShipmentStatus.PLANNED,
            shipment.version + 1,
        )
        affected = {str(shipment.id)} | {str(order_id) for order_id in shipment.affected_orders}
        effects.append(
            _effect(
                SimulationEffectType.SHIPMENT_REROUTED,
                "Shipment route changed in the simulation model from "
                f"{shipment.route_id} to {route.id}; affected orders require reassessment",
                affected,
                {
                    "previousRoute": str(shipment.route_id),
                    "newRoute": str(route.id),
                    "reason": command.reason,
                    "revisedArrivalAt": command.revised_arrival_at.isoformat(),
                },
            )
        )
        return self._advance(
            current,
            command.occurred_at,
            lambda builder: builder.replace_shipment(rerouted),
        )

    def _reserve_inventory(
        self,
        current: SupplyChainSnapshot,
        command: ReserveInventory,
        effects: list[SimulationEffect],
    ) -> SupplyChainSnapshot:
        if command.reservation_id in current.reservations:
            raise DomainViolation(
                DomainViolationCode.DUPLICATE_ID,
                f"Reservation already exists: {command.reservation_id}",
            )
        order = current.customer_order(command.order_id)
        if not order.accepts_reservations:
            raise DomainViolation(
                DomainViolationCode.INVALID_STATE,
                f"Order does not accept new reservations: {order.id}",
            )
        line = order.lines.get(command.order_line_id)
        if line is None:
            raise DomainViolation(
                DomainViolationCode.NOT_FOUND,
                f"Order line not found: {command.order_line_id}",
            )
        if command.fulfillment_quantity.unit != line.requested_quantity.unit:
            raise DomainViolation(
                DomainViolationCode.INVALID_QUANTITY,
                "Requested fulfillment unit mismatch",
            )
        already_reserved = current.reserved_fulfillment_quantity(order.id, line.id)
        already_in_flight = current.committed_shipment_fulfillment_quantity(order.id, line.id)
        outstanding = (
            line.requested_quantity
            .minus(line.fulfilled_quantity)
            .minus(already_reserved)
            .minus(already_in_flight)
        )
        if command.fulfillment_quantity > outstanding:
            raise DomainViolation(
                DomainViolationCode.ORDER_QUANTITY_EXCEEDED,
                f"Reservation would over-allocate order line {line.id}",
            )
        lot = current.inventory_lot(command.lot_id)
        location = current.locations.get(lot.location_id)
        if location is None or not location.active:
            raise DomainViolation(
                DomainViolationCode.INVALID_STATE,
                f"Inventory location is not active: {lot.location_id}",
            )
        required_product = current.product(line.product_id)
        reserved_product = current.product(lot.product_id)
        if not required_product.active or not reserved_product.active:
            raise DomainViolation(
                DomainViolationCode.INVALID_STATE,
                "Inactive products cannot be reserved",
            )
        substitution_id = None
        physical_quantity = command.fulfillment_quantity
        if line.product_id != lot.product_id:
            rule = current.approved_substitution(
                line.product_id, lot.product_id, command.occurred_at
            )
            if rule is None:
                raise DomainViolation(
                    DomainViolationCode.UNQUALIFIED_SUBSTITUTE,
                    "No approved substitution from "
                    f"{line.product_id} to {lot.product_id}",
                )
            substitution_id = rule.id
            physical_quantity = command.fulfillment_quantity.multiplied_by(
                rule.substitute_units_per_required_unit
            )
        if lot.quality_status != LotQualityStatus.AVAILABLE:
            raise DomainViolation(
                DomainViolationCode.INVALID_STATE,
                "Inventory lot is not eligible for reservation: "
                f"{lot.id} ({lot.quality_status.value})",
            )
        if lot.expires_at is not None and lot.expires_at <= command.occurred_at:
            raise DomainViolation(
                DomainViolationCode.INVALID_STATE,
                f"Expired inventory lot cannot be reserved: {lot.id}",
            )
        available = current.available_inventory(lot.id, command.occurred_at)
        if available < physical_quantity:
            raise DomainViolation(
                DomainViolationCode.INSUFFICIENT_INVENTORY,
                "Insufficient available inventory in lot "
                f"{lot.id}: available={available}, required={physical_quantity}",
            )
        reservation = InventoryReservation(
            command.reservation_id,
            order.id,
            line.id,
            lot.id,
            lot.product_id,
            substitution_id,
            physical_quantity,
            command.fulfillment_quantity,
            ReservationStatus.ACTIVE,
            command.occurred_at,
        )
        effects.append(
            _effect(
                SimulationEffectType.INVENTORY_RESERVED,
                "Inventory reserved in the simulation model",
                {str(order.id), str(line.id), str(lot.id), str(reservation.id)},
                {
                    "physicalQuantity": str(physical_quantity),
                    "fulfillmentQuantity": str(command.fulfillment_quantity),
                },
            )
        )
        return self._advance(
            current,
            command.occurred_at,
            lambda builder: builder.reservation(reservation),
        )

    def _release_reservation(
        self,
        current: SupplyChainSnapshot,
        command: ReleaseReservation,
        effects: list[SimulationEffect],
    ) -> SupplyChainSnapshot:
        reservation = current.reservation(command.reservation_id)
        if reservation.status != ReservationStatus.ACTIVE:
            raise DomainViolation(
                DomainViolationCode.INVALID_STATE,
                "Only active reservations can be released",
            )
        released = reservation.release()
        effects.append(
            _effect(
                SimulationEffectType.RESERVATION_RELEASED,
                "Inventory reservation released in the simulation model",
                {str(reservation.id)},
                {},
            )
        )
        return self._advance(
            current,
            command.occurred_at,
            lambda builder: builder.replace_reservation(released),
        )

    def _change_order_demand(
        self,
        current: SupplyChainSnapshot,
        command: ChangeOrderDemand,
        effects: list[SimulationEffect],
    ) -> SupplyChainSnapshot:
        order = current.customer_order(command.order_id)
        if order.status not in {OrderStatus.OPEN, OrderStatus.IN_PROGRESS}:
            raise DomainViolation(
                DomainViolationCode.INVALID_STATE,
                f"Order demand cannot change in status {order.status.value}",
            )
        line = order.lines.get(command.order_line_id)
        if line is None:
            raise DomainViolation(
                DomainViolationCode.NOT_FOUND,
                f"Order line not found: {command.order_line_id}",
            )
        if line.requested_quantity.unit != command.new_requested_quantity.unit:
            raise DomainViolation(
                DomainViolationCode.INVALID_QUANTITY,
                "Demand quantity unit mismatch",
            )
        already_reserved = current.reserved_fulfillment_quantity(order.id, line.id)
        already_in_flight = current.committed_shipment_fulfillment_quantity(order.id, line.id)
        minimum = line.fulfilled_quantity.plus(already_reserved).plus(already_in_flight)
        if command.new_requested_quantity < minimum:
            raise DomainViolation(
                DomainViolationCode.ORDER_QUANTITY_EXCEEDED,
                "New demand cannot be lower than fulfilled, actively reserved and "
                "in-flight shipment quantities",
            )
        changed = order.with_line(line.with_requested_quantity(command.new_requested_quantity))
        effects.append(
            _effect(
                SimulationEffectType.ORDER_DEMAND_CHANGED,
                "Customer-order demand changed in the simulation model",
                {str(order.id), str(line.id)},
                {
                    "previousDemand": str(line.requested_quantity),
                    "newDemand": str(command.new_requested_quantity),
                },
            )
        )
        return self._advance(
            current,
            command.occurred_at,
            lambda builder: builder.replace_customer_order(changed),
        )

    def _record_disruption(
        self,
        current: SupplyChainSnapshot,
        command: RecordDisruption,
        effects: list[SimulationEffect],
    ) -> SupplyChainSnapshot:
        if command.disruption.id in current.disruptions:
            raise DomainViolation(
                DomainViolationCode.DUPLICATE_ID,
                f"Disruption already exists: {command.disruption.id}",
            )
        effects.append(
            _effect(
                SimulationEffectType.DISRUPTION_RECORDED,
                "Disruption observation recorded in the simulation snapshot",
                {str(command.disruption.id)},
                {
                    "type": command.disruption.type.value,
                    "severity": command.disruption.severity.value,
                },
            )
        )
        return self._advance(
            current,
            command.occurred_at,
            lambda builder: builder.disruption(command.disruption),
        )

    @staticmethod
    def _advance(
        current: SupplyChainSnapshot,
        at: datetime,
        mutation: Callable[[SnapshotBuilder], SnapshotBuilder],
    ) -> SupplyChainSnapshot:
        captured_at = max(at, current.captured_at)
        builder: SnapshotBuilder = current.to_builder()
        builder.version = current.version + 1
        builder.captured_at = captured_at
        mutation(builder)
        return builder.build()


def _effect(
    effect_type: SimulationEffectType,
    description: str,
    affected: set[str],
    attributes: dict[str, str],
) -> SimulationEffect:
    return SimulationEffect.of(effect_type, description, affected, attributes)


__all__ = ["SupplyChainSimulator"]
