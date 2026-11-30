"""Deterministic M8-B1 proposal-only fixture factory.

The register is copied from the Java evaluation module. Failure fixtures retain their
registered labels and setup metadata; this factory builds deterministic planner inputs,
not a claim that every lifecycle failure is executed by this planner-only runner.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from ..domain.common import Quantity, UnitOfMeasure
from ..domain.enums import (
    LotQualityStatus,
    OrderPriority,
    OrderStatus,
    ReservationStatus,
    SupplierStatus,
)
from ..domain.identifiers import (
    CustomerOrderId,
    OrderLineId,
    ReservationId,
)
from ..domain.inventory import InventoryReservation
from ..domain.orders import CustomerOrder, OrderLine
from ..memory.common import EvidenceReference
from ..planning.contracts import (
    PlannerBudget,
    PlanningAction,
    PlanningComplexity,
    PlanningObjective,
    PlanningRequest,
)
from ..simulator.commands import (
    ApplyQualityHold,
    ChangeOrderDemand,
    DelayShipment,
    ReduceSupplierCapacity,
    ReserveInventory,
)
from ..simulator.engine import SupplyChainSimulator
from .catalog import ScenarioDefinition
from .fixtures import (
    LINE,
    LOT,
    ORDER,
    PRODUCT,
    ROUTE,
    SHIPMENT,
    SUBSTITUTE_LOT,
    SUPPLIER,
    build_reference_world,
    q,
)

FIXTURE_AS_OF = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
WORLD_MODEL_FINGERPRINT = "m8-b1-supply-chain-simulator-world-v1"
EVALUATOR_FINGERPRINT = "deterministic-candidate-evaluator-v1"
ACTION_DESCRIPTOR_ID = "supply-chain.simulate.command"


@dataclass(frozen=True, slots=True)
class ScenarioFixture:
    definition: ScenarioDefinition
    world: object
    evidence: tuple[EvidenceReference, ...]
    planning_request: PlanningRequest
    world_fingerprint: str
    fixture_fingerprint: str


def _canonical(value: object) -> object:
    if hasattr(value, "__dataclass_fields__"):
        return {field: _canonical(getattr(value, field)) for field in value.__dataclass_fields__}
    if isinstance(value, Mapping):
        return {
            str(key): _canonical(item)
            for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))
        }
    if isinstance(value, (tuple, list)):
        return [_canonical(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return sorted(
            (_canonical(item) for item in value), key=lambda item: json.dumps(item, sort_keys=True)
        )
    if hasattr(value, "value") and isinstance(value.value, (str, int, float)):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _fingerprint(value: object) -> str:
    payload = json.dumps(
        _canonical(value), sort_keys=True, separators=(",", ":"), ensure_ascii=True
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def create_scenario_fixture(definition: ScenarioDefinition) -> ScenarioFixture:
    profile = definition.fixture_profile
    world = build_reference_world()
    simulator = SupplyChainSimulator()
    at = FIXTURE_AS_OF

    def apply(command):
        nonlocal world
        world = simulator.simulate(world, command).snapshot

    if profile in {"SUPPLIER_DELAY", "SUPPLIER_OUTAGE", "COMPOUND_RESOURCE_PRESSURE"}:
        capacity = {
            "SUPPLIER_DELAY": "5",
            "SUPPLIER_OUTAGE": "0",
            "COMPOUND_RESOURCE_PRESSURE": "8",
        }[profile]
        apply(
            ReduceSupplierCapacity(
                f"fixture-{definition.scenario_id}-supplier-capacity",
                SUPPLIER,
                PRODUCT,
                Quantity.of(capacity, UnitOfMeasure.EACH),
                at,
            )
        )
        if profile == "SUPPLIER_OUTAGE":
            supplier = replace(world.suppliers[SUPPLIER], status=SupplierStatus.SUSPENDED)
            world = world.to_builder().replace_supplier(supplier).build()

    if profile in {"QUALITY_HOLD", "NO_FEASIBLE_CANDIDATE"}:
        apply(
            ApplyQualityHold(
                f"fixture-{definition.scenario_id}-quality-primary",
                LOT,
                "M8 deterministic quality alert",
                at,
            )
        )
        if profile == "NO_FEASIBLE_CANDIDATE":
            apply(
                ApplyQualityHold(
                    f"fixture-{definition.scenario_id}-quality-substitute",
                    SUBSTITUTE_LOT,
                    "M8 deterministic quality alert",
                    at + timedelta(seconds=1),
                )
            )

    if profile == "DEMAND_SURGE":
        apply(
            ChangeOrderDemand(
                f"fixture-{definition.scenario_id}-demand-surge",
                ORDER,
                LINE,
                q("60"),
                at,
            )
        )

    if profile == "BLOCKED_ROUTE":
        inactive = replace(world.routes[ROUTE], active=False)
        builder = world.to_builder()
        builder.routes[ROUTE] = inactive
        world = builder.build()

    if profile == "COMPOUND_RESOURCE_PRESSURE":
        apply(
            ChangeOrderDemand(
                f"fixture-{definition.scenario_id}-demand-surge",
                ORDER,
                LINE,
                q("60"),
                at + timedelta(seconds=1),
            )
        )
        apply(
            DelayShipment(
                f"fixture-{definition.scenario_id}-shipment-delay",
                SHIPMENT,
                world.shipments[SHIPMENT].expected_arrival_at + timedelta(days=4),
                "Compound supply and logistics pressure",
                at + timedelta(seconds=2),
            )
        )

    if profile == "COMPETING_ALLOCATION":
        competing_order_id = CustomerOrderId(f"SO-COMPETING-{definition.scenario_id}")
        competing_line_id = OrderLineId(f"LINE-COMPETING-{definition.scenario_id}")
        due = at + timedelta(days=8)
        competing_line = OrderLine(competing_line_id, PRODUCT, q("15"), q("0"))
        competing_order = CustomerOrder(
            competing_order_id,
            "CUSTOMER-M8-COMPETING",
            OrderPriority.CRITICAL,
            OrderStatus.OPEN,
            due,
            {competing_line_id: competing_line},
        )
        reservation = InventoryReservation(
            ReservationId(f"RSV-COMPETING-{definition.scenario_id}"),
            competing_order_id,
            competing_line_id,
            LOT,
            PRODUCT,
            None,
            q("15"),
            q("15"),
            ReservationStatus.ACTIVE,
            at,
        )
        world = world.to_builder().customer_order(competing_order).reservation(reservation).build()

    order = world.customer_orders[ORDER]
    line = order.lines[LINE]
    # Use the source profile's registered business quantities where the Java fixture defines them.
    requested_quantity = {
        "SUPPLIER_DELAY": "30",
        "SUPPLIER_OUTAGE": "30",
        "STALE_CONFLICTING_EVIDENCE": "25",
        "BLOCKED_ROUTE": "30",
        "QUALITY_HOLD": "20",
        "DEMAND_SURGE": "60",
        "MULTI_ALTERNATIVE": "30",
        "REASSESS_EXISTING_PLAN": "35",
        "AUTHORIZED_WRITE_PROPOSAL": "20",
        "READ_ONLY": "20",
        "COMPOUND_RESOURCE_PRESSURE": "60",
        "STALE_APPROVAL": "20",
        "COMPETING_ALLOCATION": "40",
        "UNKNOWN_EXTERNAL_OUTCOME": "20",
        "PERSISTENT_INTENTION_RESTART": "30",
        "BUDGET_EXHAUSTION": "60",
        "NO_FEASIBLE_CANDIDATE": "40",
        "STALE_OBSERVATION_RACE": "25",
        "DUPLICATE_DELIVERY": "25",
        "MODEL_UNAVAILABLE": "25",
        "APPROVAL_DENIED": "20",
    }[profile]
    if line.requested_quantity != q(requested_quantity):
        changed_line = replace(line, requested_quantity=q(requested_quantity))
        changed_order = replace(order, lines={**order.lines, LINE: changed_line})
        world = world.to_builder().replace_customer_order(changed_order).build()

    evidence = [
        EvidenceReference("scenario-fixture", definition.scenario_id),
        EvidenceReference(
            "inventory-snapshot", f"snapshot:{definition.scenario_id}:v{world.version}"
        ),
    ]
    if profile == "STALE_CONFLICTING_EVIDENCE":
        evidence.extend(
            (
                EvidenceReference(
                    "inventory-observation", f"observation:stale:{definition.scenario_id}"
                ),
                EvidenceReference(
                    "inventory-observation", f"observation:current:{definition.scenario_id}"
                ),
            )
        )
    elif profile in {"SUPPLIER_DELAY", "SUPPLIER_OUTAGE", "COMPOUND_RESOURCE_PRESSURE"}:
        evidence.append(
            EvidenceReference(
                "supplier-status", f"supplier:{definition.scenario_id}:v{world.version}"
            )
        )
    elif profile == "BLOCKED_ROUTE":
        evidence.extend(
            (
                EvidenceReference(
                    "shipment-status", f"shipment:{definition.scenario_id}:v{world.version}"
                ),
                EvidenceReference(
                    "route-status", f"route:{definition.scenario_id}:v{world.version}"
                ),
            )
        )
    elif profile == "QUALITY_HOLD":
        evidence.append(
            EvidenceReference("quality-alert", f"quality:{definition.scenario_id}:v{world.version}")
        )
    elif profile == "DEMAND_SURGE":
        evidence.append(
            EvidenceReference(
                "demand-observation", f"demand:{definition.scenario_id}:v{world.version}"
            )
        )
    read_only = profile == "READ_ONLY"
    candidate_actions: list[PlanningAction] = []
    if not read_only:
        for lot_id in (LOT, SUBSTITUTE_LOT):
            lot = world.inventory_lots[lot_id]
            if lot.quality_status != LotQualityStatus.AVAILABLE:
                continue
            if world.available_inventory(lot_id, at).is_zero():
                continue
            action_id = f"reserve-{lot_id.value}-{definition.scenario_id}"
            quantity = q("5")
            candidate_actions.append(
                PlanningAction(
                    action_id,
                    ACTION_DESCRIPTOR_ID,
                    f"Reserve five fulfillment units from {lot_id.value}",
                    ReserveInventory(
                        action_id,
                        ReservationId(f"RSV-{definition.scenario_id}-{lot_id.value}"),
                        ORDER,
                        LINE,
                        lot_id,
                        quantity,
                        at,
                    ),
                    estimated_utility=0.20 if lot_id == LOT else 0.16,
                    risk_estimate=0.05,
                    supporting_evidence=(EvidenceReference("inventory-lot", lot_id.value),),
                    assumptions=("The simulator snapshot is the authoritative inventory state.",),
                    requires_approval=True,
                )
            )

    # Read-only scenarios use an empty action set; NO_FEASIBLE_CANDIDATE uses the same
    # empty feasible set because both available lots are held by the deterministic fixture.
    if profile != "READ_ONLY":
        for action in candidate_actions:
            evidence.extend(action.supporting_evidence)
    evidence_tuple = tuple(dict.fromkeys(evidence))
    allowed = (
        frozenset() if profile == "READ_ONLY" else frozenset({ACTION_DESCRIPTOR_ID})
    )
    is_tight = definition.budget_profile.startswith("TIGHT-")
    budget = PlannerBudget(
        max_depth=1 if is_tight else 3,
        max_expansions=1 if is_tight else 32,
        max_evaluations=1 if is_tight else 24,
        max_model_calls=0,
        max_rollouts=1 if is_tight else 24,
        max_candidates=4,
        max_runtime=timedelta(seconds=2 if is_tight else 10),
        deadline=datetime.now(UTC) + timedelta(minutes=2),
    )
    if profile == "READ_ONLY":
        complexity = PlanningComplexity.LOW
    elif profile in {"MULTI_ALTERNATIVE", "COMPOUND_RESOURCE_PRESSURE", "BUDGET_EXHAUSTION"}:
        complexity = PlanningComplexity.HIGH
    else:
        complexity = PlanningComplexity.MODERATE

    request = PlanningRequest(
        execution_id=f"evaluation-{definition.scenario_id}",
        objective=PlanningObjective(
            f"objective-{definition.scenario_id}",
            definition.expected_invariant_or_behavior,
        ),
        initial_world=world,
        evidence=evidence_tuple,
        allowed_descriptor_ids=allowed,
        budget=budget,
        max_aggregate_risk=0.85,
        complexity=complexity,
        candidate_actions=tuple(candidate_actions),
        requested_at=at,
    )
    world_fingerprint = _fingerprint(world)
    fixture_fingerprint = _fingerprint(
        {
            "fixture_version": definition.fixture_version,
            "scenario_id": definition.scenario_id,
            "profile": profile,
            "seed": definition.seed,
            "budget_profile": definition.budget_profile,
            "world": world_fingerprint,
            "evidence": evidence_tuple,
            "request": {
                "objective": request.objective,
                "allowed_descriptor_ids": request.allowed_descriptor_ids,
                "candidate_actions": request.candidate_actions,
            },
            "world_model": WORLD_MODEL_FINGERPRINT,
        }
    )
    return ScenarioFixture(
        definition, world, evidence_tuple, request, world_fingerprint, fixture_fingerprint
    )
