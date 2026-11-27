# M1 — Domain foundation and deterministic simulator

## Reference basis

This milestone ports the active Java application's `supply-chain-agent-domain` and
`supply-chain-agent-simulator` responsibilities. Its behavior is grounded in the Java source
archive supplied for the Python port, especially:

- `supply-chain-agent-domain/src/main/java/dev/supplychain/agent/domain/**`
- `supply-chain-agent-domain/src/test/java/dev/supplychain/agent/domain/**`
- `supply-chain-agent-simulator/src/main/java/dev/supplychain/agent/simulator/**`
- `supply-chain-agent-simulator/src/test/java/dev/supplychain/agent/simulator/**`

The Python implementation groups related Java value types into bounded-context modules rather
than copying Java's one-record-per-file organization. It preserves typed identifiers, immutable
value objects, `Decimal` arithmetic, snapshot validation, typed commands and deterministic
transitions.

## Implemented domain responsibilities

- Common values: `Money`, `Quantity`, `UnitOfMeasure`, and typed `DomainViolation` codes.
- Catalog: products and time-bounded approved substitutions.
- Supplier: product-specific capacity, quality qualification and lead time.
- Inventory: locations, lots, quality holds and order-linked reservations.
- Orders/procurement: customer demand, fulfillment quantities and purchase-order lifecycle rules.
- Logistics: carriers, supported routes, shipments and separate physical/fulfillment quantities.
- Disruption/recovery: typed disruption records, recovery objectives, constraints and candidates.
- World: immutable/versioned `SupplyChainSnapshot`, cross-entity references, demand/capacity
  accounting, reservation invariants, a builder for controlled snapshot changes, and identity
  checks that prevent public snapshot constructor maps from associating an entity with the wrong
  identifier.

## Implemented simulator commands

1. `ReduceSupplierCapacity`
2. `PlacePurchaseOrder`
3. `ApplyQualityHold`
4. `DelayShipment`
5. `RerouteShipment`
6. `ReserveInventory`
7. `ReleaseReservation`
8. `ChangeOrderDemand`
9. `RecordDisruption`

A successful command advances the snapshot version exactly once and returns auditable
`SimulationEffect` records. The original input snapshot remains unchanged. Effects describe modeled
state transitions only: no external supplier communication, carrier dispatch or operational side
effect occurs.

## Core invariants retained

- Money cannot be negative, and money arithmetic rejects currency mixing.
- Quantities cannot be negative; arithmetic rejects unit mixing and underflow.
- Product SKUs are unique case-insensitively within a world snapshot.
- Domain references and quantity units must agree across suppliers, inventory, orders, procurement,
  shipments and reservations.
- Each aggregate map key must equal the referenced entity's typed identifier. This also protects the
  public Python snapshot constructor; Java snapshot construction is exposed through its builder.
- Approved substitution rules for the same required/substitute pair cannot overlap in time.
- A substitution must be approved at the time the physical reservation or shipment allocation was
  made; physical quantities must agree with the declared substitution ratio.
- Active reservations cannot exceed physical lot stock or customer order demand.
- Delivered shipment fulfillment cannot exceed fulfillment recorded on the order line.
- Fulfilled, actively reserved and in-flight shipment quantities cannot exceed requested demand.
- In-flight shipment records consume demand before additional reservations are admitted.
- Supplier purchase-order commitments consume the product capability's modeled planning-horizon
  capacity only while their purchase-order status is PLACED, CONFIRMED or PARTIALLY_RECEIVED.
- Only planned or delayed shipments may be rerouted; the carrier must be active and support the
  target route, and the revised ETA must satisfy the target route's modeled transit duration.

## Regression basis

`tests/support/scenarios.py` recreates the Java simulator's fixed `ScenarioFixtures` world. The
Python domain and simulator tests port the Java tests for value arithmetic, purchase-order state
invariants, snapshot consistency, the nine command behaviors, rejection cases, and deterministic
replay. The focused Python regression suite currently has 35 passing tests. Method-level
Java-to-Python correspondence is recorded in `M1_TEST_COVERAGE_MAP.md`.

## Boundaries

This milestone does not implement memory, planning, mechanism services, LangGraph nodes, database
repositories or real integrations. A `SupplyChainSnapshot` is an immutable simulation view, not a
transactional database or authorization boundary. A simulation effect is not proof that an external
operation occurred.

## Validation state

M0 was accepted after the user confirmed a green GitHub Actions run. M1's local focused test run
passes (35 tests); GitHub Actions validation of this M1 change-set is still pending. The local
authoring environment does not have Ruff installed, so Ruff lint and formatter results must come
from the repository CI.
