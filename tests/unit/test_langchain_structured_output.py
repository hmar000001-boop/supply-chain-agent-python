"""Test LangChain structured output without calling an external model provider."""

from __future__ import annotations

import json
from typing import Literal

import httpx
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, ConfigDict


class RequestClassification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcome: Literal["READY", "NEEDS_CLARIFICATION", "OUT_OF_SCOPE"]
    summary: str
    evidence_keys: list[str]


def test_openai_compatible_chat_model_returns_validated_pydantic_output() -> None:
    expected = {
        "outcome": "READY",
        "summary": "The request is specific enough for deterministic domain validation.",
        "evidence_keys": ["order:ORD-104"],
    }
    captured: dict[str, object] = {}

    def respond(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-m0-proof",
                "object": "chat.completion",
                "created": 1_764_000_000,
                "model": "gpt-4.1-mini",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": json.dumps(expected)},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 12, "total_tokens": 22},
            },
        )

    transport = httpx.MockTransport(respond)
    client = httpx.Client(transport=transport)
    model = ChatOpenAI(
        model="gpt-4.1-mini",
        api_key="m0-test-key-not-a-real-secret",
        base_url="https://model-provider.invalid/v1",
        http_client=client,
        max_retries=0,
    )

    try:
        result = model.with_structured_output(RequestClassification, method="json_schema").invoke(
            "Classify this supply-chain request."
        )
    finally:
        client.close()

    assert isinstance(result, RequestClassification)
    assert result.model_dump() == expected
    request_body = captured["body"]
    assert isinstance(request_body, dict)
    assert request_body["response_format"]["type"] == "json_schema"
