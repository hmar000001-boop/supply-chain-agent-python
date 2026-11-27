"""Recorded disruption observations; provenance evidence is added by later milestones."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .enums import DisruptionSeverity, DisruptionStatus, DisruptionType
from .identifiers import DisruptionId


@dataclass(frozen=True, slots=True)
class Disruption:
    id: DisruptionId
    type: DisruptionType
    severity: DisruptionSeverity
    status: DisruptionStatus
    description: str
    occurred_at: datetime
    affected_entity_references: frozenset[str]

    def __post_init__(self) -> None:
        description = self.description.strip()
        if not description:
            raise ValueError("description cannot be blank")
        if self.occurred_at.tzinfo is None or self.occurred_at.utcoffset() is None:
            raise ValueError("occurred_at must be timezone-aware")
        object.__setattr__(self, "description", description)
        object.__setattr__(
            self,
            "affected_entity_references",
            frozenset(self.affected_entity_references),
        )


__all__ = ["Disruption"]
