"""Result of a successful deterministic simulation transition."""

from __future__ import annotations

from dataclasses import dataclass

from ..domain.world import SupplyChainSnapshot
from .effects import SimulationEffect


@dataclass(frozen=True, slots=True)
class SimulationResult:
    command_id: str
    previous_version: int
    new_version: int
    snapshot: SupplyChainSnapshot
    effects: tuple[SimulationEffect, ...]

    def __post_init__(self) -> None:
        if (
            self.new_version != self.previous_version + 1
            or self.snapshot.version != self.new_version
        ):
            raise ValueError("A successful transition must advance snapshot version exactly once")
        object.__setattr__(self, "effects", tuple(self.effects))


__all__ = ["SimulationResult"]
