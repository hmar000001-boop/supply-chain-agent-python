# M1 Java-to-Python Regression Coverage Map

The Python tests are organized by bounded context instead of reproducing Java's one-class-per-test
layout. A pytest function may assert several Java cases when they exercise the same lifecycle rule.

## Domain value and lifecycle coverage

| Java source test | Python regression test | Mapping |
|---|---|---|
| `MoneyTest.moneyArithmeticIsCurrencySafe` | `test_money_arithmetic_is_currency_safe` | Direct behavior mapping |
| `QuantityTest.arithmeticPreservesUnitAndNormalizesScale` | `test_quantity_arithmetic_preserves_unit_and_normalizes_numeric_scale` | Direct behavior mapping |
| `QuantityTest.arithmeticRejectsUnitMismatchAndUnderflow` | `test_quantity_rejects_unit_mismatch_underflow_and_negative_values` | Combined with negative-value rejection |
| `QuantityTest.quantitiesCannotBeNegative` | `test_quantity_rejects_unit_mismatch_underflow_and_negative_values` | Combined assertion |
| `PurchaseOrderInvariantTest.draftPurchaseOrderCannotContainReceivedQuantity` | `test_purchase_order_lifecycle_invariants` | Combined lifecycle test |
| `PurchaseOrderInvariantTest.receivedPurchaseOrderMustHaveNoOpenQuantity` | `test_purchase_order_lifecycle_invariants` | Combined lifecycle test |
| `PurchaseOrderInvariantTest.partiallyReceivedPurchaseOrderMustHaveBothReceivedAndOpenQuantity` | `test_purchase_order_lifecycle_invariants` | Both invalid partial states tested |
| `PurchaseOrderInvariantTest.validPartialReceiptIsAccepted` | `test_purchase_order_lifecycle_invariants` | Valid partial receipt tested |

Python adds focused checks for quantity multiplication/division and invalid money input; those cases
are beyond the cited Java test methods but support the same value-object contracts.

## Snapshot invariant coverage

| Java source test | Python regression test | Mapping |
|---|---|---|
| `snapshotRejectsReservationsThatOverAllocatePhysicalStock` | `test_snapshot_rejects_active_reservations_that_overallocate_physical_stock` | Direct behavior mapping |
| `shipmentCanUseApprovedSubstituteWhileCountingRequiredProductQuantity` | `test_approved_substitute_shipment_counts_required_product_fulfillment` | Direct behavior mapping |
| `snapshotCountsInFlightShipmentQuantityAgainstOrderDemand` | `test_snapshot_rejects_inflight_shipment_over_order_demand` | Direct behavior mapping |
| `deliveredShipmentQuantityMustBeReflectedInFulfilledQuantity` | `test_delivered_shipment_quantity_must_be_reflected_in_fulfilled_order_quantity` | Direct behavior mapping |
| `snapshotRejectsOverlappingApprovedSubstitutionRulesForSamePair` | `test_snapshot_rejects_overlapping_approved_substitution_windows` | Direct behavior mapping |
| `snapshotRejectsDuplicateSkuEvenWhenProductIdsDiffer` | `test_snapshot_rejects_duplicate_skus_case_insensitively` | Direct behavior mapping |

Additional Python-only defensive coverage:

- `test_snapshot_is_immutable_and_builder_copies_maps` checks the frozen snapshot/mutable builder
  boundary.
- `test_snapshot_rejects_unknown_order_line_in_reservation` checks broken reservation references.
- `test_snapshot_rejects_aggregate_map_key_that_differs_from_entity_id` checks the public Python
  snapshot constructor cannot associate an entity with the wrong map key. Java exposes construction
  through its builder, which makes this malformed state unavailable through the equivalent public API.

## Simulator command coverage

| Java source test | Python regression test |
|---|---|
| `supplierCapacityReductionFlagsExistingOpenCommitmentsAtRisk` | `test_supplier_capacity_reduction_flags_open_commitments_and_preserves_input` |
| `capacityCommandRejectsAnIncrease` | `test_supplier_capacity_reduction_rejects_an_increase` |
| `purchaseOrderPlacementChecksQualificationLeadTimeAndCapacity` | `test_purchase_order_placement_checks_qualification_lead_time_and_capacity` |
| `purchaseOrderPlacementRejectsCapacityExceeded` | `test_purchase_order_placement_rejects_capacity_exceeded` |
| `exactProductReservationReducesAvailableInventoryAndIsImmutable` | `test_exact_product_reservation_reduces_available_inventory_immutably` |
| `approvedSubstitutionUsesItsDeclaredPhysicalQuantityRatio` | `test_approved_substitution_applies_physical_quantity_ratio` |
| `expiredInventoryLotCannotBeReserved` | `test_expired_inventory_lot_cannot_be_reserved` |
| `pendingSubstitutionCannotBeUsedForReservation` | `test_pending_substitution_cannot_be_used` |
| `inFlightShipmentQuantityConsumesOrderDemandBeforeNewReservation` | `test_in_flight_shipment_quantity_consumes_order_demand` |
| `reservationsCannotExceedRemainingOrderDemand` | `test_multiple_reservations_cannot_exceed_remaining_order_demand` |
| `qualityHoldBlocksNewReservationsAndFlagsExistingReservations` | `test_quality_hold_blocks_reservation_and_flags_active_reservations` |
| `shipmentDelayUpdatesEtaAndIdentifiesAffectedOrders` | `test_shipment_delay_updates_eta_and_affected_orders` |
| `plannedShipmentCanBeReroutedToActiveCarrierSupportedRoute` | `test_planned_shipment_can_be_rerouted_to_supported_active_route` |
| `shipmentInTransitCannotBeRerouted` | `test_shipment_in_transit_cannot_be_rerouted` |
| `rerouteRejectsArrivalEarlierThanTargetRouteTransitTime` | `test_reroute_rejects_eta_earlier_than_route_transit_time` |
| `releasingReservationRestoresAvailability` | `test_releasing_reservation_restores_inventory_availability` |
| `demandCannotBeReducedBelowFulfilledPlusReservedQuantity` | `test_demand_cannot_be_reduced_below_fulfilled_reserved_and_inflight` |
| `demandCanIncreaseAndPreservesOrderIdentity` | `test_demand_can_increase_without_changing_order_identity` |
| `disruptionObservationIsRecordedWithoutExternalSideEffects` | `test_disruption_observation_is_recorded_as_a_modeled_effect` |
| `simulationIsDeterministicForSameSnapshotAndCommand` | `test_same_snapshot_and_command_produce_deterministic_result` |

## Fixture correspondence

`tests/support/scenarios.py` mirrors Java `ScenarioFixtures`:

- Fixed clock: `2026-11-17T13:00:00Z`.
- Product/substitute: `SKU-100` and `SKU-100A`.
- Customer demand: 40 EACH.
- Primary/substitute lot stock: 50 EACH / 100 EACH.
- Existing in-flight shipment fulfillment: 5 EACH.
- Existing confirmed purchase order: 30 EACH.
- Supplier planning capacity: 100 EACH.
- Approved substitution ratio: 2 physical substitute units per required unit.

The fixture is a comparable deterministic input, not evidence of a real supply-chain integration.
