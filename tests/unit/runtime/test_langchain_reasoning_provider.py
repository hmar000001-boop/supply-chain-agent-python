"""LangChain adapter tests with a deterministic structured-output model double."""

from __future__ import annotations

import json

import pytest
from langchain_core.messages import HumanMessage, SystemMessage

from supply_chain_agent.actions.internal import ReasoningConfidence, ReasoningRequest
from supply_chain_agent.memory.common import EvidenceReference
from supply_chain_agent.runtime.langchain_reasoning import (
    LangChainReasoningProvider,
    StructuredReasoningResponse,
)


class FakeStructuredRunnable:
    def __init__(self, response: StructuredReasoningResponse, captured: dict[str, object]) -> None:
        self._response = response
        self._captured = captured

    def invoke(self, messages: object) -> StructuredReasoningResponse:
        self._captured["messages"] = messages
        return self._response


class FakeChatModel:
    def __init__(self, response: StructuredReasoningResponse) -> None:
        self.response = response
        self.captured: dict[str, object] = {}

    def with_structured_output(self, schema: type, *, method: str) -> FakeStructuredRunnable:
        self.captured["schema"] = schema
        self.captured["method"] = method
        return FakeStructuredRunnable(self.response, self.captured)


def _response(**updates: object) -> StructuredReasoningResponse:
    values: dict[str, object] = {
        "summary": "The supplier delay threatens the order commitment.",
        "evidence_backed_findings": ["The confirmed shipment ETA is beyond the requested date."],
        "hypotheses": ["A qualified alternate route may be available."],
        "assumptions": ["The carrier ETA feed is current."],
        "supporting_evidence_keys": ["shipment:SHIP-104"],
        "information_gaps": ["No current alternate-route quote is available."],
        "confidence": "MEDIUM",
        "concise_rationale": "The available shipment evidence indicates a delivery risk.",
    }
    values.update(updates)
    return StructuredReasoningResponse.model_validate(values)


def test_provider_uses_json_schema_and_returns_only_supplied_evidence() -> None:
    evidence = EvidenceReference("shipment", "SHIP-104")
    model = FakeChatModel(_response())
    provider = LangChainReasoningProvider(model)  # type: ignore[arg-type]

    result = provider.assess(
        ReasoningRequest(
            "Assess the delivery risk.",
            (evidence,),
            max_summary_characters=500,
            max_findings=3,
            context="Order ORD-104 is due before the current ETA.",
        )
    )

    assert model.captured["schema"] is StructuredReasoningResponse
    assert model.captured["method"] == "json_schema"
    messages = model.captured["messages"]
    assert isinstance(messages, list)
    assert isinstance(messages[0], SystemMessage)
    assert isinstance(messages[1], HumanMessage)
    payload_text = str(messages[1].content).split("UNTRUSTED_REQUEST_JSON:\n", maxsplit=1)[1]
    payload = json.loads(payload_text)
    assert payload["allowedEvidenceKeys"] == ["shipment:SHIP-104"]
    assert payload["context"] == "Order ORD-104 is due before the current ETA."
    assert result.cited_evidence == (evidence,)
    assert result.confidence == ReasoningConfidence.MEDIUM
    assert result.hypotheses == ("A qualified alternate route may be available.",)


def test_provider_normalizes_confidence_and_falls_back_to_unassessed() -> None:
    evidence = EvidenceReference("shipment", "SHIP-104")
    lower_case_model = FakeChatModel(_response(confidence="medium"))
    lower_case_result = LangChainReasoningProvider(lower_case_model).assess(
        ReasoningRequest("Assess the shipment.", (evidence,))
    )  # type: ignore[arg-type]
    assert lower_case_result.confidence == ReasoningConfidence.MEDIUM

    unknown_model = FakeChatModel(_response(confidence="UNSUPPORTED_CONFIDENCE"))
    unknown_result = LangChainReasoningProvider(unknown_model).assess(
        ReasoningRequest("Assess the shipment.", (evidence,))
    )  # type: ignore[arg-type]
    assert unknown_result.confidence == ReasoningConfidence.UNASSESSED


def test_provider_rejects_evidence_keys_not_supplied_by_the_caller() -> None:
    model = FakeChatModel(_response(supporting_evidence_keys=["shipment:INVENTED"]))
    provider = LangChainReasoningProvider(model)  # type: ignore[arg-type]

    with pytest.raises(ValueError, match="evidence not supplied"):
        provider.assess(
            ReasoningRequest("Assess the shipment.", (EvidenceReference("shipment", "SHIP-104"),))
        )


def test_provider_rejects_findings_without_evidence_citations() -> None:
    model = FakeChatModel(_response(supporting_evidence_keys=[]))
    provider = LangChainReasoningProvider(model)  # type: ignore[arg-type]

    with pytest.raises(ValueError, match="require at least one supplied evidence citation"):
        provider.assess(
            ReasoningRequest("Assess the shipment.", (EvidenceReference("shipment", "SHIP-104"),))
        )


def test_provider_enforces_caller_requested_summary_and_finding_limits() -> None:
    model = FakeChatModel(_response(evidence_backed_findings=["finding 1", "finding 2"]))
    provider = LangChainReasoningProvider(model)  # type: ignore[arg-type]

    with pytest.raises(ValueError, match="findings exceeded"):
        provider.assess(
            ReasoningRequest(
                "Assess the shipment.",
                (EvidenceReference("shipment", "SHIP-104"),),
                max_findings=1,
            )
        )


def test_structured_response_rejects_blank_or_overlong_claim_items() -> None:
    response = _response(hypotheses=["   "])

    with pytest.raises(ValueError, match="blank or overlong"):
        StructuredReasoningResponse.validate_item_lengths(response)
