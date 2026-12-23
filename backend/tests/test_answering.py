import asyncio
import json

import httpx
import pytest

from app.services.answering import (
    AnsweringService,
    AnsweringServiceError,
    MalformedAnswerError,
    parse_answer_response,
)
from app.services.embeddings import EmbeddingService, EmbeddingUnavailableError


def test_parse_answer_response_preserves_status_and_source_ids():
    answer = {
        "status": "conflict",
        "answer": "The saved memories give two different locations.",
        "source_ids": ["memory-1", "memory-2"],
    }

    parsed = parse_answer_response(
        {"message": {"content": [{"type": "text", "text": json.dumps(answer)}]}}
    )

    assert parsed.model_dump() == {**answer, "sections": []}


@pytest.mark.parametrize(
    "payload",
    [
        None,
        {},
        {"message": {"content": [{"type": "text", "text": "not JSON"}]}},
        {"message": {"content": [{"type": "text", "text": '{"status":"supported"}'}]}},
        {"message": {"content": [{"type": "text", "text": '{"status":"invented","answer":"x","source_ids":[]}'}]}},
    ],
)
def test_parse_answer_response_rejects_malformed_model_output(payload):
    with pytest.raises(MalformedAnswerError):
        parse_answer_response(payload)


def test_answer_service_surfaces_rate_limit_without_exposing_provider_details(monkeypatch):
    monkeypatch.setattr(
        "app.services.answering.get_settings",
        lambda: type(
            "Settings",
            (),
            {"cohere_api_key": "test-key", "cohere_model": "test-model"},
        )(),
    )
    response = httpx.Response(
        429,
        request=httpx.Request("POST", "https://api.cohere.com/v2/chat"),
    )

    class FakeClient:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, *_args, **_kwargs):
            return response

    monkeypatch.setattr("app.services.answering.httpx.AsyncClient", FakeClient)
    with pytest.raises(AnsweringServiceError) as error:
        asyncio.run(AnsweringService().answer("question", []))

    assert error.value.code == "rate_limited"
    assert "try again shortly" in error.value.message


def test_answer_service_surfaces_timeout_as_retryable(monkeypatch):
    monkeypatch.setattr(
        "app.services.answering.get_settings",
        lambda: type(
            "Settings",
            (),
            {"cohere_api_key": "test-key", "cohere_model": "test-model"},
        )(),
    )

    class FakeClient:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, *_args, **_kwargs):
            raise httpx.ReadTimeout("private connection details")

    monkeypatch.setattr("app.services.answering.httpx.AsyncClient", FakeClient)
    with pytest.raises(AnsweringServiceError) as error:
        asyncio.run(AnsweringService().answer("question", []))

    assert error.value.code == "timeout"
    assert "try again" in error.value.message


def test_embedding_failure_is_reported_as_unavailable():
    class BrokenModel:
        def encode(self, *_args, **_kwargs):
            raise RuntimeError("internal provider details")

    service = object.__new__(EmbeddingService)
    service.model = BrokenModel()

    with pytest.raises(EmbeddingUnavailableError):
        service.encode("private memory")
