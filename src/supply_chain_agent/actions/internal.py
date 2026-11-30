"""Internal CoALA actions: retrieval, working-memory updates and bounded reasoning."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from ..memory.common import (
    EntityReference,
    EvidenceReference,
    MemoryScopeId,
    Provenance,
    ProvenanceSource,
    require_aware,
    require_text,
)
from ..memory.episodic import Episode, EpisodeEvent, EpisodeOutcome, EpisodicMemoryService
from ..memory.procedural import ProceduralMemoryService, ProcedureStatus, ProcedureVersion
from ..memory.retrieval import MemoryRetrievalQuery, MemoryRetrievalResult, MemoryRetrievalService
from ..memory.semantic import FactStatus, SemanticFact, SemanticMemoryService
from ..memory.working import MemoryValue, WorkingMemoryService, WorkingMemorySnapshot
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


@dataclass(frozen=True, slots=True)
class PutWorkingMemoryInput:
    working_memory_id: str
    expected_version: int
    scope_id: str
    key: str
    value: MemoryValue
    evidence: tuple[EvidenceReference, ...] = ()


class PutWorkingMemoryHandler:
    descriptor = ActionDescriptor(
        ActionId("memory.working.put"),
        "Update working memory",
        "Write one typed working-memory slot using optimistic version control.",
        ActionCategory.INTERNAL,
        ActionEffect.INTERNAL_WRITE,
        Capability.MEMORY_UPDATE_WORKING,
        True,
    )
    input_type = PutWorkingMemoryInput
    output_type = WorkingMemorySnapshot

    def __init__(self, service: WorkingMemoryService) -> None:
        self._service = service

    def resources(self, value: PutWorkingMemoryInput) -> frozenset[ResourceReference]:
        current = self._service.load(value.working_memory_id)
        return frozenset({ResourceReference("memory-scope", current.scope_id.value)})

    def precondition(
        self, context: ActionContext, value: PutWorkingMemoryInput
    ) -> PreconditionCheck:
        current = self._service.load(value.working_memory_id)
        if current.scope_id.value != value.scope_id:
            return PreconditionCheck.reject(
                "SCOPE_MISMATCH", "working memory belongs to another scope"
            )
        if current.version != value.expected_version:
            return PreconditionCheck.reject(
                "STALE_MEMORY_VERSION", "working-memory version changed"
            )
        if current.expires_at <= context.now:
            return PreconditionCheck.reject("MEMORY_EXPIRED", "working memory has expired")
        return PreconditionCheck.pass_()

    def execute(
        self, context: ActionContext, value: PutWorkingMemoryInput
    ) -> WorkingMemorySnapshot:
        return self._service.put(
            value.working_memory_id,
            value.expected_version,
            value.key,
            value.value,
            value.evidence,
            context.now,
        )

    def fingerprint(self, value: PutWorkingMemoryInput) -> str:
        return canonical_fingerprint(value)

    def result_reference(self, output: WorkingMemorySnapshot) -> str:
        return f"working-memory:{output.id}:v{output.version}"


@dataclass(frozen=True, slots=True)
class RetrieveMemoryInput:
    query: MemoryRetrievalQuery


class RetrieveMemoryHandler:
    descriptor = ActionDescriptor(
        ActionId("memory.retrieve"),
        "Retrieve CoALA memory",
        "Perform exact retrieval from the four memory stores; no B1 scoring is applied.",
        ActionCategory.INTERNAL,
        ActionEffect.READ_ONLY,
        Capability.MEMORY_RETRIEVE,
    )
    input_type = RetrieveMemoryInput
    output_type = MemoryRetrievalResult

    def __init__(self, service: MemoryRetrievalService) -> None:
        self._service = service

    def resources(self, value: RetrieveMemoryInput) -> frozenset[ResourceReference]:
        return frozenset({ResourceReference("memory-scope", value.query.scope_id.value)})

    def precondition(self, context: ActionContext, value: RetrieveMemoryInput) -> PreconditionCheck:
        return PreconditionCheck.pass_()

    def execute(self, context: ActionContext, value: RetrieveMemoryInput) -> MemoryRetrievalResult:
        return self._service.retrieve(value.query)

    def fingerprint(self, value: RetrieveMemoryInput) -> str:
        return canonical_fingerprint(value)

    def result_reference(self, output: MemoryRetrievalResult) -> str:
        counts = (
            len(output.verified_episodes),
            len(output.active_semantic_facts),
            len(output.active_procedures),
        )
        return f"memory-retrieval:episodes={counts[0]}:facts={counts[1]}:procedures={counts[2]}"


class ReasoningConfidence(StrEnum):
    """Categorical confidence contract preserved from the Java implementation."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    UNASSESSED = "UNASSESSED"


@dataclass(frozen=True, slots=True)
class ReasoningRequest:
    prompt: str
    evidence: tuple[EvidenceReference, ...]
    max_summary_characters: int = 2_000
    max_findings: int = 12
    context: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "prompt", require_text(self.prompt, "reasoning prompt"))
        if not isinstance(self.context, str) or len(self.context) > 48_000:
            raise ValueError("reasoning context must be text no longer than 48000 characters")
        object.__setattr__(self, "evidence", tuple(self.evidence))
        if not 1 <= self.max_summary_characters <= 10_000 or not 1 <= self.max_findings <= 50:
            raise ValueError("reasoning output bounds are invalid")
        if len(set(self.evidence)) != len(self.evidence):
            raise ValueError("reasoning evidence references must be unique")
        if len(self.evidence) > 200:
            raise ValueError("reasoning evidence exceeds 200 references")


@dataclass(frozen=True, slots=True)
class ReasoningAssessment:
    summary: str
    findings: tuple[str, ...]
    cited_evidence: tuple[EvidenceReference, ...]
    confidence: float | ReasoningConfidence
    hypotheses: tuple[str, ...] = ()
    assumptions: tuple[str, ...] = ()
    information_gaps: tuple[str, ...] = ()
    concise_rationale: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "summary", require_text(self.summary, "reasoning summary"))
        if len(self.summary) > 4_000:
            raise ValueError("reasoning summary exceeds 4000 characters")
        for name in ("findings", "hypotheses", "assumptions", "information_gaps"):
            values = tuple(
                dict.fromkeys(require_text(item, f"{name} item") for item in getattr(self, name))
            )
            if len(values) > 50 or any(len(item) > 1_000 for item in values):
                raise ValueError(f"{name} exceeds its item/length bound")
            object.__setattr__(self, name, values)
        object.__setattr__(self, "cited_evidence", tuple(self.cited_evidence))
        if len(self.cited_evidence) > 200 or len(set(self.cited_evidence)) != len(
            self.cited_evidence
        ):
            raise ValueError("reasoning citations must be unique and contain at most 200 items")
        if isinstance(self.confidence, ReasoningConfidence):
            pass
        elif isinstance(self.confidence, (int, float)) and not isinstance(self.confidence, bool):
            if not 0.0 <= self.confidence <= 1.0:
                raise ValueError("numeric reasoning confidence must be in [0,1]")
        else:
            raise TypeError("confidence must be a ReasoningConfidence or a legacy numeric score")
        rationale = (
            self.concise_rationale.strip() if isinstance(self.concise_rationale, str) else ""
        )
        object.__setattr__(self, "concise_rationale", rationale or self.summary)
        if len(self.concise_rationale) > 2_000:
            raise ValueError("concise rationale exceeds 2000 characters")
        if self.findings and not self.cited_evidence:
            raise ValueError("evidence-backed findings require supporting evidence")


class ReasoningProvider(Protocol):
    def assess(self, request: ReasoningRequest) -> ReasoningAssessment: ...


class ReasoningActionHandler:
    descriptor = ActionDescriptor(
        ActionId("reasoning.assess"),
        "Assess supplied evidence",
        "Call a bounded model-facing reasoning provider; returned claims remain proposals.",
        ActionCategory.INTERNAL,
        ActionEffect.READ_ONLY,
        Capability.REASONING_INVOKE,
    )
    input_type = ReasoningRequest
    output_type = ReasoningAssessment

    def __init__(self, provider: ReasoningProvider) -> None:
        self._provider = provider

    def resources(self, value: ReasoningRequest) -> frozenset[ResourceReference]:
        return frozenset()

    def precondition(self, context: ActionContext, value: ReasoningRequest) -> PreconditionCheck:
        return PreconditionCheck.pass_()

    def execute(self, context: ActionContext, value: ReasoningRequest) -> ReasoningAssessment:
        assessment = self._provider.assess(value)
        if not isinstance(assessment, ReasoningAssessment):
            raise ActionExecutionError(
                ActionFailureCode.INVALID_INPUT, "reasoning provider returned an invalid assessment"
            )
        if (
            len(assessment.summary) > value.max_summary_characters
            or len(assessment.findings) > value.max_findings
        ):
            raise ActionExecutionError(
                ActionFailureCode.INVALID_INPUT,
                "reasoning provider exceeded the requested output bounds",
            )
        if not set(assessment.cited_evidence).issubset(set(value.evidence)):
            raise ActionExecutionError(
                ActionFailureCode.INVALID_INPUT,
                "reasoning provider cited evidence not supplied by the caller",
            )
        return assessment

    def fingerprint(self, value: ReasoningRequest) -> str:
        return canonical_fingerprint(value)

    def result_reference(self, output: ReasoningAssessment) -> str:
        return f"reasoning-assessment:citations={len(output.cited_evidence)}"


@dataclass(frozen=True, slots=True)
class RecordEpisodeInput:
    scope_id: MemoryScopeId
    title: str
    summary: str
    outcome: EpisodeOutcome
    started_at: datetime
    completed_at: datetime
    entities: tuple[EntityReference, ...]
    events: tuple[EpisodeEvent, ...]
    evidence: tuple[EvidenceReference, ...]
    provenance_source: ProvenanceSource
    provenance_source_id: str
    observed_at: datetime
    source_version: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.scope_id, MemoryScopeId):
            raise TypeError("scope_id must be a MemoryScopeId")
        if not isinstance(self.outcome, EpisodeOutcome):
            raise TypeError("outcome must be an EpisodeOutcome")
        if not isinstance(self.provenance_source, ProvenanceSource):
            raise TypeError("provenance_source must be a ProvenanceSource")
        object.__setattr__(self, "title", require_text(self.title, "title"))
        object.__setattr__(self, "summary", require_text(self.summary, "summary"))
        object.__setattr__(
            self,
            "provenance_source_id",
            require_text(
                self.provenance_source_id,
                "provenance_source_id",
            ),
        )
        require_aware(self.started_at, "started_at")
        require_aware(self.completed_at, "completed_at")
        require_aware(self.observed_at, "observed_at")
        if self.completed_at < self.started_at:
            raise ValueError("episode completion precedes start")
        if any(not isinstance(item, EntityReference) for item in self.entities):
            raise TypeError("episode entities must be EntityReference values")
        if any(not isinstance(item, EpisodeEvent) for item in self.events):
            raise TypeError("episode events must be EpisodeEvent values")
        if any(not isinstance(item, EvidenceReference) for item in self.evidence):
            raise TypeError("episode evidence must be EvidenceReference values")
        object.__setattr__(self, "entities", tuple(self.entities))
        object.__setattr__(self, "events", tuple(self.events))
        object.__setattr__(self, "evidence", tuple(self.evidence))
        if self.source_version is not None:
            normalized = self.source_version.strip()
            object.__setattr__(self, "source_version", normalized or None)


class RecordEpisodeHandler:
    """Append an unverified experience; this action cannot verify its own episode."""

    descriptor = ActionDescriptor(
        ActionId("coala.memory.episode.record"),
        "Record an episode",
        "Append an unverified experience with explicit provenance and evidence.",
        ActionCategory.INTERNAL,
        ActionEffect.INTERNAL_WRITE,
        Capability.MEMORY_RECORD_EPISODE,
        True,
    )
    input_type = RecordEpisodeInput
    output_type = Episode

    def __init__(
        self, service: EpisodicMemoryService, bound_scope: MemoryScopeId | None = None
    ) -> None:
        if bound_scope is not None and not isinstance(bound_scope, MemoryScopeId):
            raise TypeError("bound_scope must be a MemoryScopeId")
        self._service = service
        self._bound_scope = bound_scope

    def resources(self, value: RecordEpisodeInput) -> frozenset[ResourceReference]:
        return frozenset({ResourceReference("memory-scope", value.scope_id.value)})

    def precondition(self, context: ActionContext, value: RecordEpisodeInput) -> PreconditionCheck:
        if self._bound_scope is not None and value.scope_id != self._bound_scope:
            return PreconditionCheck.reject(
                "MEMORY_SCOPE_MISMATCH",
                "episode record is outside the host-bound memory scope",
            )
        if context.now < value.completed_at or context.now < value.observed_at:
            return PreconditionCheck.reject(
                "EPISODE_TIME_IN_FUTURE",
                "episode completion and evidence observation must precede recording",
            )
        return PreconditionCheck.pass_()

    def execute(self, context: ActionContext, value: RecordEpisodeInput) -> Episode:
        provenance = Provenance(
            value.provenance_source,
            value.provenance_source_id,
            value.observed_at,
            context.now,
            value.source_version,
        )
        return self._service.record(
            value.scope_id,
            value.title,
            value.summary,
            value.outcome,
            value.started_at,
            value.completed_at,
            context.now,
            value.entities,
            value.events,
            value.evidence,
            provenance,
            context.idempotency_key,
        )

    def fingerprint(self, value: RecordEpisodeInput) -> str:
        return canonical_fingerprint(value)

    def result_reference(self, output) -> str:
        return f"episode:{output.id}:{output.status.value}"


@dataclass(frozen=True, slots=True)
class ProposeSemanticFactInput:
    fact: SemanticFact

    def __post_init__(self) -> None:
        if not isinstance(self.fact, SemanticFact) or self.fact.status != FactStatus.PROPOSED:
            raise TypeError("fact must be a proposed SemanticFact")


class ProposeSemanticFactHandler:
    """Store proposed knowledge without granting it trusted/active status."""

    descriptor = ActionDescriptor(
        ActionId("coala.memory.semantic.propose"),
        "Propose semantic knowledge",
        "Store a proposed semantic fact; independent review is required before activation.",
        ActionCategory.INTERNAL,
        ActionEffect.INTERNAL_WRITE,
        Capability.MEMORY_PROPOSE_SEMANTIC_FACT,
        True,
    )
    input_type = ProposeSemanticFactInput
    output_type = SemanticFact

    def __init__(
        self, service: SemanticMemoryService, bound_scope: MemoryScopeId | None = None
    ) -> None:
        if bound_scope is not None and not isinstance(bound_scope, MemoryScopeId):
            raise TypeError("bound_scope must be a MemoryScopeId")
        self._service = service
        self._bound_scope = bound_scope

    def resources(self, value: ProposeSemanticFactInput) -> frozenset[ResourceReference]:
        return frozenset({ResourceReference("memory-scope", value.fact.scope_id.value)})

    def precondition(
        self, context: ActionContext, value: ProposeSemanticFactInput
    ) -> PreconditionCheck:
        if self._bound_scope is not None and value.fact.scope_id != self._bound_scope:
            return PreconditionCheck.reject(
                "MEMORY_SCOPE_MISMATCH",
                "semantic proposal is outside the host-bound memory scope",
            )
        if context.now < value.fact.recorded_at:
            return PreconditionCheck.reject(
                "FACT_RECORDING_IN_FUTURE",
                "semantic fact recording time is later than the action time",
            )
        return PreconditionCheck.pass_()

    def execute(self, context: ActionContext, value: ProposeSemanticFactInput) -> SemanticFact:
        return self._service.propose(value.fact)

    def fingerprint(self, value: ProposeSemanticFactInput) -> str:
        return canonical_fingerprint(value)

    def result_reference(self, output) -> str:
        return f"semantic-fact:{output.id}:r{output.revision}:{output.status.value}"


@dataclass(frozen=True, slots=True)
class StageProcedureInput:
    procedure: ProcedureVersion

    def __post_init__(self) -> None:
        if (
            not isinstance(self.procedure, ProcedureVersion)
            or self.procedure.status != ProcedureStatus.DRAFT
            or self.procedure.lifecycle_revision != 0
        ):
            raise TypeError("procedure must be a new DRAFT ProcedureVersion")


class StageProcedureHandler:
    """Stage a procedure draft; staging does not validate or activate the procedure."""

    descriptor = ActionDescriptor(
        ActionId("coala.memory.procedural.stage"),
        "Stage procedural knowledge",
        "Stage a procedure draft; independent validation and activation remain separate.",
        ActionCategory.INTERNAL,
        ActionEffect.INTERNAL_WRITE,
        Capability.MEMORY_STAGE_PROCEDURE,
        True,
    )
    input_type = StageProcedureInput
    output_type = ProcedureVersion

    def __init__(
        self, service: ProceduralMemoryService, bound_scope: MemoryScopeId | None = None
    ) -> None:
        if bound_scope is not None and not isinstance(bound_scope, MemoryScopeId):
            raise TypeError("bound_scope must be a MemoryScopeId")
        self._service = service
        self._bound_scope = bound_scope

    def resources(self, value: StageProcedureInput) -> frozenset[ResourceReference]:
        return frozenset({ResourceReference("memory-scope", value.procedure.scope_id.value)})

    def precondition(self, context: ActionContext, value: StageProcedureInput) -> PreconditionCheck:
        if self._bound_scope is not None and value.procedure.scope_id != self._bound_scope:
            return PreconditionCheck.reject(
                "MEMORY_SCOPE_MISMATCH",
                "procedure draft is outside the host-bound memory scope",
            )
        if context.now < value.procedure.created_at:
            return PreconditionCheck.reject(
                "PROCEDURE_CREATED_IN_FUTURE",
                "procedure creation time is later than the action time",
            )
        return PreconditionCheck.pass_()

    def execute(self, context: ActionContext, value: StageProcedureInput) -> ProcedureVersion:
        return self._service.stage(value.procedure)

    def fingerprint(self, value: StageProcedureInput) -> str:
        return canonical_fingerprint(value)

    def result_reference(self, output) -> str:
        return f"procedure:{output.id}:r{output.lifecycle_revision}:{output.status.value}"
