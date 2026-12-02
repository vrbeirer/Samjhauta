import asyncio
import json
import logging
from uuid import uuid4

import httpx
import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from backend import telemetry
from backend.agents import routing
from backend.agents.routing import (
    AgentUnavailable,
    ContentBlocked,
    InvalidAgentOutput,
    LLMRouter,
    ModelBudgetUnavailable,
    OutOfScope,
)
from backend.agents.schemas import MediatorNote

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(autouse=True)
def configure_providers(monkeypatch):
    for provider in routing.PROVIDERS:
        monkeypatch.setenv(
            f"{provider.name.upper()}_API_KEY", f"test-{provider.name}-key"
        )


def completion(content, finish_reason="stop"):
    return httpx.Response(
        200,
        json={
            "choices": [
                {"finish_reason": finish_reason, "message": {"content": content}}
            ]
        },
    )


async def dummy(router, context=None):
    return await router.run(
        "mediator", "Summarize the logistics.", context, MediatorNote
    )


async def test_success_and_provider_fallback_order(caplog):
    requests = []
    context = {"notes": "Set seating for 80."}

    def respond(request):
        requests.append(str(request.url))
        if request.url.host == "api.groq.com":
            return httpx.Response(429, text="private upstream error")
        if request.url.host == "generativelanguage.googleapis.com":
            raise httpx.ReadTimeout("private upstream timeout", request=request)
        if request.url.host == "openrouter.ai":
            return httpx.Response(200, json={"error": "upstream error with no choices"})
        assert request.headers["authorization"] == "Bearer test-nvidia-key"
        body = json.loads(request.content)
        assert body["model"] == "nvidia/nemotron-3.5-lightning-30b-a3b"
        system, user = body["messages"]
        assert system["role"] == "system" and context["notes"] not in system["content"]
        assert user["role"] == "user" and json.loads(user["content"]) == context
        assert "tools" not in body
        return completion('{"note":"A hall fits the requested seating."}')

    caplog.set_level(logging.INFO, logger=routing.__name__)
    negotiation_id = uuid4()
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        result = await dummy(LLMRouter(client, negotiation_id), context)

    assert result == MediatorNote(note="A hall fits the requested seating.")
    assert requests == [provider.url for provider in routing.PROVIDERS]
    assert caplog.records[-1].provider == "nvidia"
    assert caplog.records[-1].negotiation_id == str(negotiation_id)
    assert "private upstream" not in caplog.text
    assert context["notes"] not in caplog.text


async def test_breaker_counts_consecutive_failures_and_is_run_local():
    groq_responses = iter((503, 200, 503, 503, 200))
    groq_calls = 0

    def respond(request):
        nonlocal groq_calls
        if request.url.host == "api.groq.com":
            groq_calls += 1
            status = next(groq_responses)
            if status == 503:
                return httpx.Response(status)
            return completion('{"note":"Groq result"}')
        assert request.url.host == "generativelanguage.googleapis.com"
        return completion('{"note":"Gemini result"}')

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        router = LLMRouter(client, uuid4())
        assert (await dummy(router)).note == "Gemini result"
        assert (await dummy(router)).note == "Groq result"
        for _ in range(3):
            assert (await dummy(router)).note == "Gemini result"
        assert groq_calls == 4
        assert (await dummy(LLMRouter(client, uuid4()))).note == "Groq result"


async def test_attempt_deadline_and_unconfigured_providers(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY")
    monkeypatch.setenv("OPENROUTER_API_KEY", "  ")
    monkeypatch.setattr(routing, "ATTEMPT_TIMEOUT_SECONDS", 0.01)

    async def respond(request):
        if request.url.host == "generativelanguage.googleapis.com":
            await asyncio.Event().wait()
        assert request.url.host == "integrate.api.nvidia.com"
        return completion('{"note":"Fallback succeeded."}')

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        assert (await dummy(LLMRouter(client, uuid4()))).note == "Fallback succeeded."


async def test_all_providers_unavailable():
    transport = httpx.MockTransport(lambda _: httpx.Response(503))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(AgentUnavailable, match="Retry the round"):
            await dummy(LLMRouter(client, uuid4()))


@pytest.mark.parametrize(
    "retry_content", ['{"note":"A hall is available."}', '{"note":123}']
)
async def test_invalid_output_gets_one_retry(retry_content):
    requests = []

    def respond(request):
        requests.append(request.content)
        assert request.url.host == "api.groq.com"
        if len(requests) == 1:
            return completion('{"note":"Partial content."}', finish_reason="length")
        return completion(retry_content)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        router = LLMRouter(client, uuid4())
        if retry_content == '{"note":123}':
            with pytest.raises(InvalidAgentOutput, match="Retry the round"):
                await dummy(router)
        else:
            assert (await dummy(router)).note == "A hall is available."
    assert len(requests) == 2
    first, retry = (json.loads(request)["messages"] for request in requests)
    assert first[1] == retry[1]
    assert "failed validation" in retry[0]["content"]
    assert "Partial content" not in retry[0]["content"]


async def test_output_retry_budget_survives_provider_fallback(caplog):
    requests = []
    rejected = "private invalid completion"

    def respond(request):
        host = request.url.host
        requests.append(host)
        if host == "api.groq.com" and len(requests) == 1:
            return completion(rejected)
        assert b"failed validation" in request.content
        assert rejected.encode() not in request.content
        if host == "api.groq.com":
            return httpx.Response(503)
        return completion('{"note":123}')

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(InvalidAgentOutput, match="Retry the round"):
            await dummy(LLMRouter(client, uuid4()))

    assert requests == [
        "api.groq.com",
        "api.groq.com",
        "generativelanguage.googleapis.com",
    ]
    assert rejected not in caplog.text


@pytest.mark.parametrize("boundary", ["input", "output"])
async def test_scope_guard_rejects_and_logs_only_metadata(boundary, caplog):
    blocked = "da\u200bhej"
    calls = 0

    def respond(_):
        nonlocal calls
        calls += 1
        return completion(json.dumps({"note": blocked}))

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        context = {"nested": [{"note": blocked}]} if boundary == "input" else None
        with pytest.raises(OutOfScope):
            await dummy(LLMRouter(client, uuid4()), context)

    assert calls == (0 if boundary == "input" else 1)
    assert [(record.message, record.boundary) for record in caplog.records] == [
        ("scope_guard", boundary)
    ]
    assert blocked not in caplog.text


@pytest.mark.parametrize("boundary", ["input", "output"])
async def test_abuse_filter_rejects_with_redacted_span(boundary, caplog, monkeypatch):
    exporter = InMemorySpanExporter()
    monkeypatch.setattr(telemetry, "tracer", telemetry.application_tracer(exporter))
    blocked = "private fixture You are " + "stu\u200bpid"
    calls = 0

    def respond(_):
        nonlocal calls
        calls += 1
        return completion(json.dumps({"note": blocked}), finish_reason="length")

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        context = {"notes": [blocked]} if boundary == "input" else None
        with pytest.raises(ContentBlocked) as rejected:
            await dummy(LLMRouter(client, uuid4()), context)

    assert rejected.value.filters == ["abuse_filter"]
    assert calls == (0 if boundary == "input" else 1)
    spans = exporter.get_finished_spans()
    trigger = next(span for span in spans if span.name == "content_filter.trigger")
    assert trigger.attributes["boundary"] == boundary
    assert trigger.attributes["filter_name"] == "abuse_filter"
    assert trigger.attributes["filter_version"] == "1"
    assert all(not span.events for span in spans)
    assert "private fixture" not in "".join(span.to_json() for span in spans)
    assert "private fixture" not in caplog.text


async def test_provider_fallback_and_validation_retry_both_spend_budget(
    caplog, monkeypatch
):
    exporter = InMemorySpanExporter()
    monkeypatch.setattr(telemetry, "tracer", telemetry.application_tracer(exporter))
    remaining = 2
    providers = []

    async def reserve():
        nonlocal remaining
        if remaining == 0:
            return False
        remaining -= 1
        return True

    def respond(request):
        providers.append(request.url.host)
        if len(providers) == 1:
            return httpx.Response(429, text="private upstream error")
        response = completion('{"note":123}')
        body = {**response.json(), "usage": {"total_tokens": 31}}
        return httpx.Response(200, json=body)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(ModelBudgetUnavailable):
            await dummy(
                LLMRouter(client, uuid4(), reserve),
                {"round_number": 3, "note": "private family data"},
            )

    assert providers == ["api.groq.com", "generativelanguage.googleapis.com"]
    spans = exporter.get_finished_spans()
    attempts = [span for span in spans if span.name == "agent.provider_attempt"]
    assert [span.attributes["provider"] for span in attempts] == ["groq", "gemini"]
    assert all(span.attributes["round_number"] == 3 for span in attempts)
    assert all(span.attributes["elapsed_ms"] >= 0 for span in attempts)
    assert attempts[1].attributes["token_count"] == 31
    output = "".join(span.to_json() for span in spans) + caplog.text
    for secret in ("private family data", "private upstream error", "test-groq-key"):
        assert secret not in output
