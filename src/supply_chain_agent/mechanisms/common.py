"""Shared mechanism identifiers and the seven-field traceability contract."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType


class MechanismId(StrEnum):
    B1 = "B1"
    B2 = "B2"
    B3 = "B3"
    B4 = "B4"
    B6 = "B6"


@dataclass(frozen=True, slots=True)
class MechanismTraceability:
    """Fan & Lan seven-field representation: State, Control, Trigger, Persistence,
    Failure, Learning and Resource/governance. These are project trace fields, not E/D codes.
    """

    state: str
    control: str
    trigger: str
    persistence: str
    failure: str
    learning: str
    resources: str

    def __post_init__(self) -> None:
        for field_name in (
            "state",
            "control",
            "trigger",
            "persistence",
            "failure",
            "learning",
            "resources",
        ):
            value = getattr(self, field_name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"traceability field {field_name} cannot be blank")
            object.__setattr__(self, field_name, value.strip())

    def as_fields(self) -> Mapping[str, str]:
        return MappingProxyType(
            {
                "S": self.state,
                "C": self.control,
                "T": self.trigger,
                "P": self.persistence,
                "F": self.failure,
                "L": self.learning,
                "R": self.resources,
            }
        )


class MechanismInvariantError(RuntimeError):
    """Raised when a mechanism transition would violate an authoritative invariant."""


class MechanismVersionConflict(MechanismInvariantError):
    """Raised when optimistic concurrency detects a stale mechanism version."""


class DownstreamOutcomeSignal(StrEnum):
    USEFUL = "USEFUL"
    HARMFUL = "HARMFUL"
    NEUTRAL = "NEUTRAL"
