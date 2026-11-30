"""External-facing ports backed only by the deterministic simulator in this project."""

from __future__ import annotations

from dataclasses import dataclass
from threading import RLock

from ..domain.common import DomainViolation
from ..domain.world import SupplyChainSnapshot
from ..memory.common import EvidenceReference, Provenance, ProvenanceSource
from ..simulator.commands import SimulationCommand
from ..simulator.engine import SupplyChainSimulator
from ..simulator.result import SimulationResult
from .contracts import (
    ActionCategory,
    ActionContext,
    ActionDescriptor,
    ActionEffect,
    ActionExecutionError,
    ActionFailureCode,
    ActionId,
    Capability,
    PreconditionCheck,
    ResourceReference,
)
from .dispatcher import canonical_fingerprint


class SimulationWorldVersionConflict(RuntimeError):
    pass


class InMemorySimulationWorld:
    """Thread-safe simulated world; it does not represent a live ERP/WMS or carrier system."""

    def __init__(
        self, initial: SupplyChainSnapshot, simulator: SupplyChainSimulator | None = None
    ) -> None:
        self._snapshot = initial
        self._simulator = simulator or SupplyChainSimulator()
        self._lock = RLock()

    @property
    def current_snapshot(self) -> SupplyChainSnapshot:
        with self._lock:
            return self._snapshot

    def apply(self, expected_version: int, command: SimulationCommand) -> SimulationResult:
        with self._lock:
            if self._snapshot.version != expected_version:
                raise SimulationWorldVersionConflict(
                    f"world version is {self._snapshot.version}, expected {expected_version}"
                )
            result = self._simulator.simulate(self._snapshot, command)
            self._snapshot = result.snapshot
            return result


@dataclass(frozen=True, slots=True)
class SnapshotObservation:
    snapshot: SupplyChainSnapshot
    source_version: int
    evidence: EvidenceReference
    provenance: Provenance


class ReadSimulationWorldHandler:
    descriptor = ActionDescriptor(
        ActionId("supply-chain.observe.snapshot"),
        "Observe simulated supply chain",
        "Read the current immutable simulation snapshot and attach simulator provenance.",
        ActionCategory.PERCEPTION,
        ActionEffect.READ_ONLY,
        Capability.SUPPLY_CHAIN_READ,
    )
    input_type = type(None)
    output_type = SnapshotObservation

    def __init__(self, world: InMemorySimulationWorld) -> None:
        self._world = world

    def resources(self, value: None) -> frozenset[ResourceReference]:
        return frozenset({ResourceReference("world", "supply-chain")})

    def precondition(self, context: ActionContext, value: None) -> PreconditionCheck:
        return PreconditionCheck.pass_()

    def execute(self, context: ActionContext, value: None) -> SnapshotObservation:
        snapshot = self._world.current_snapshot
        evidence = EvidenceReference("simulator-snapshot", f"snapshot-v{snapshot.version}:world")
        provenance = Provenance(
            ProvenanceSource.SIMULATOR,
            evidence.evidence_id,
            context.now,
            context.now,
            str(snapshot.version),
        )
        return SnapshotObservation(snapshot, snapshot.version, evidence, provenance)

    def fingerprint(self, value: None) -> str:
        return canonical_fingerprint({"read": "supply-chain-snapshot"})

    def result_reference(self, output: SnapshotObservation) -> str:
        return f"snapshot:v{output.source_version}"


@dataclass(frozen=True, slots=True)
class ApplySimulationCommandInput:
    expected_world_version: int
    command: SimulationCommand

    def __post_init__(self) -> None:
        if self.expected_world_version < 0:
            raise ValueError("expected_world_version cannot be negative")


class ApplySimulationCommandHandler:
    descriptor = ActionDescriptor(
        ActionId("supply-chain.simulate.command"),
        "Apply simulated supply-chain command",
        (
            "Apply one validated command to the deterministic simulated world; "
            "no real external effect occurs."
        ),
        ActionCategory.GROUNDING,
        ActionEffect.DOMAIN_WRITE,
        Capability.SUPPLY_CHAIN_SIMULATE,
        True,
    )
    input_type = ApplySimulationCommandInput
    output_type = SimulationResult

    def __init__(self, world: InMemorySimulationWorld) -> None:
        self._world = world

    def resources(self, value: ApplySimulationCommandInput) -> frozenset[ResourceReference]:
        refs = {ResourceReference("world", "supply-chain")}
        command = value.command
        for field_name, resource_type in (
            ("supplier_id", "supplier"),
            ("product_id", "product"),
            ("lot_id", "inventory-lot"),
            ("shipment_id", "shipment"),
            ("reservation_id", "reservation"),
            ("order_id", "customer-order"),
            ("route_id", "route"),
            ("new_route_id", "route"),
        ):
            raw = getattr(command, field_name, None)
            if raw is not None:
                refs.add(ResourceReference(resource_type, str(raw)))
        purchase_order = getattr(command, "purchase_order", None)
        if purchase_order is not None:
            refs.add(ResourceReference("supplier", str(purchase_order.supplier_id)))
            refs.add(ResourceReference("purchase-order", str(purchase_order.id)))
            refs.update(
                ResourceReference("product", str(line.product_id)) for line in purchase_order.lines
            )
        disruption = getattr(command, "disruption", None)
        if disruption is not None:
            refs.add(ResourceReference("disruption", str(disruption.id)))
        return frozenset(refs)

    def precondition(
        self, context: ActionContext, value: ApplySimulationCommandInput
    ) -> PreconditionCheck:
        current = self._world.current_snapshot
        if value.expected_world_version != current.version:
            return PreconditionCheck.reject(
                "STALE_WORLD_VERSION", "simulation world version changed"
            )
        return PreconditionCheck.pass_()

    def execute(
        self, context: ActionContext, value: ApplySimulationCommandInput
    ) -> SimulationResult:
        try:
            return self._world.apply(value.expected_world_version, value.command)
        except SimulationWorldVersionConflict as exc:
            raise ActionExecutionError(ActionFailureCode.CONFLICT, str(exc)) from exc
        except DomainViolation as exc:
            raise ActionExecutionError(ActionFailureCode.INVALID_INPUT, str(exc)) from exc

    def fingerprint(self, value: ApplySimulationCommandInput) -> str:
        return canonical_fingerprint(value)

    def result_reference(self, output: SimulationResult) -> str:
        return (
            f"simulation:v{output.previous_version}->v{output.new_version}:"
            f"command={output.command_id}"
        )
