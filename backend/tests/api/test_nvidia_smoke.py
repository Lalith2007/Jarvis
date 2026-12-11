import json
from time import monotonic

import httpx
import pytest
from openai import APIConnectionError, APIStatusError

from app.athena.engines.orchestrator import athena
from app.athena.models import ModelRecommendation, ModelType, RouteDecision
from app.agents.hermes.models import PromptContext
from app.config.settings import settings
from app.llm import orchestrator
from app.llm.nvidia_smoke import DESTINATION, MODEL, NvidiaSmokeTransport, message_digest
from app.llm.prompts.loader import prompt_loader
from app.llm.provider import LLMProvider
from app.mission.models import MissionStatus
from app.mission.service import mission_service
from app.providers.registry import provider_registry
from app.security.conversation import SESSION_TOKEN_HEADER, new_session

MESSAGES = [{"role": "system", "content": "Use plain English."}, {"role": "user", "content": "Say hello."}]


def policy(upstream, *, messages=MESSAGES, count=lambda _: 1024, entitled=lambda: True, expires=None):
    return NvidiaSmokeTransport(httpx.MockTransport(upstream), owner_authorized=entitled,
                                public_messages_digest=message_digest(messages), count_input_tokens=count,
                                expires_at=expires if expires is not None else monotonic() + 10)


@pytest.mark.parametrize("case", ["host", "scheme", "path", "query", "method", "model", "output", "body",
                                  "private", "history", "tokens", "entitlement", "expired"])
def test_policy_denies_before_dispatch(case):
    def upstream(_):
        pytest.fail("Rejected request reached upstream")

    url = {"host": DESTINATION.replace("integrate.api.nvidia.com", "other.example"),
           "scheme": DESTINATION.replace("https:", "http:"), "path": DESTINATION + "/other",
           "query": DESTINATION + "?test=1"}.get(case, DESTINATION)
    payload = {"model": MODEL, "messages": MESSAGES, "max_tokens": 128, **{
        "model": {"model": "meta/llama-3.1-70b-instruct"}, "output": {"max_tokens": 129},
        "body": {"extra": "z" * 16_384},
        "private": {"messages": [MESSAGES[0], {"role": "user", "content": "Private fixture"}]},
        "history": {"messages": [*MESSAGES, {"role": "assistant", "content": "Private fixture"}]},
    }.get(case, {})}
    with httpx.Client(transport=policy(upstream, count=lambda _: 1025 if case == "tokens" else 1024,
                                     entitled=lambda: case != "entitlement",
                                     expires=monotonic()-1 if case == "expired" else None)) as client:
        with pytest.raises(ValueError):
            client.request("GET" if case == "method" else "POST", url, json=payload)


@pytest.fixture
def configured_smoke(monkeypatch):
    monkeypatch.setattr(settings, "LLM_MODEL_OVERRIDE", MODEL)
    monkeypatch.setattr(settings, "BASE_URL", DESTINATION.removesuffix("/chat/completions"))
    monkeypatch.setattr(settings, "LLM_MAX_RETRIES", 3)
    monkeypatch.setattr(settings, "NVIDIA_API_KEY", "fixture")


@pytest.mark.parametrize("status", [302, 429, 500])
def test_sdk_does_not_redirect_or_retry_and_failure_spends_the_attempt(configured_smoke, status):
    requests = []

    def upstream(request):
        requests.append(request)
        return httpx.Response(status, headers={"Location": "https://other.example/"}, json={})

    provider = LLMProvider(smoke=policy(upstream))
    try:
        with pytest.raises(APIConnectionError if status == 302 else APIStatusError):
            provider.chat(model=MODEL, messages=MESSAGES)
        with pytest.raises(APIConnectionError) as rejected:
            provider.chat(model=MODEL, messages=MESSAGES)
        assert str(rejected.value.__cause__) == "NVIDIA smoke approval unavailable"
        assert len(requests) == 1
        assert json.loads(requests[0].content)["max_tokens"] == 128
    finally:
        provider.client.close()


def test_estimated_verification_pins_an_exact_discovered_model_without_template(configured_smoke, monkeypatch):
    logical, exact = "z-ai/glm", "z-ai/glm-5.3"
    monkeypatch.setattr(settings, "LLM_MODEL_OVERRIDE", logical)
    calls = []

    def upstream(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={"id": "fixture", "object": "chat.completion", "created": 1,
            "model": exact, "choices": [{"index": 0, "message": {"role": "assistant", "content": "Hello."},
            "finish_reason": "stop"}], "usage": {"prompt_tokens": 17, "completion_tokens": 2, "total_tokens": 19}})

    def transport(messages):
        return NvidiaSmokeTransport(httpx.MockTransport(upstream), owner_authorized=lambda: True,
                                    model=exact, route_model=logical, public_messages_digest=message_digest(messages),
                                    expires_at=monotonic() + 10)

    provider = LLMProvider(smoke=transport(MESSAGES))
    oversized = [MESSAGES[0], {"role": "user", "content": "x" * 4000}]
    denied = LLMProvider(smoke=transport(oversized))
    try:
        assert provider.chat(model=logical, messages=MESSAGES) == "Hello."
        with pytest.raises(APIConnectionError):
            denied.chat(model=logical, messages=oversized)
        assert calls == [{"model": exact, "messages": MESSAGES, "max_tokens": 128}]
    finally:
        provider.client.close()
        denied.client.close()


def test_athena_uses_the_configured_registry_identity_only(configured_smoke, monkeypatch):
    context = PromptContext(system_prompt="", user_query="Hello.")
    assert [r.model.value for r in athena.analyze(context).recommended_models] == [MODEL]
    entry = provider_registry.get(MODEL)
    assert entry.display_name == "Llama 3.3 70B"
    monkeypatch.setattr(entry, "healthy", False)
    assert athena.analyze(context).recommended_models == []
    monkeypatch.setattr(settings, "LLM_MODEL_OVERRIDE", "unrecognized")
    assert athena.analyze(context).recommended_models == []


def test_explicit_fallback_route_is_rejected(configured_smoke, monkeypatch):
    def upstream(_):
        pytest.fail("Invalid route transmitted")

    provider = LLMProvider(smoke=policy(upstream))
    monkeypatch.setattr(orchestrator, "llm_provider", provider)
    decision = RouteDecision(primary=ModelType.LLAMA33, recommendations=[
        ModelRecommendation(model=ModelType.LLAMA33, score=1),
        ModelRecommendation(model=ModelType.GPT_OSS_120B, score=0.5),
    ], reason="fixture")
    try:
        with pytest.raises(ValueError, match="single eligible route"):
            list(orchestrator.llm_orchestrator.execute_stream(decision=decision, messages=MESSAGES))
    finally:
        provider.client.close()


@pytest.mark.parametrize("reported_model", [MODEL, "unexpected"])
def test_canonical_sse_dispatches_the_bounded_http_request(authenticated_client, configured_smoke, monkeypatch, reported_model):
    goal = "Hello."
    calls = []
    selection = athena.analyze(PromptContext(system_prompt="", user_query=goal)).recommended_models[0]
    assert selection.model.value == MODEL
    public_system = (
        prompt_loader.load("system.md")
        + "\n\n---\n\nYou currently have no stored memories or knowledge about the user. "
          "If asked about the user's identity, preferences, or past, explicitly state that you have no stored memories."
        + "\n\n---\n\nRuntime Execution Context (Do not reveal unless asked):"
          "\n- Selected Model: Llama 3.3 70B\n- Provider: nvidia"
          "\n- Routing Reason: Pre-computed by AthenaOrchestrator (Sprint 12.8 unified Athena authority)."
    )
    if selection.estimated_latency is not None:
        public_system += f"\n- Estimated Latency: {selection.estimated_latency}s"
    public_messages = [{"role": "system", "content": public_system}, {"role": "user", "content": goal}]

    def count_messages(messages):
        assert messages == public_messages
        return 1024  # fixture for the policy edge; not a NVIDIA tokenizer assertion

    def upstream(request):
        body = json.loads(request.content)
        calls.append(body)
        chunk = {"id": "fixture", "object": "chat.completion.chunk", "created": 1, "model": reported_model,
                 "choices": [{"index": 0, "delta": {"content": "Hello from fixture."}, "finish_reason": "stop"}]}
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"},
                              text=f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n")

    provider = LLMProvider(smoke=policy(upstream, messages=public_messages, count=count_messages))
    monkeypatch.setattr(orchestrator, "llm_provider", provider)
    session_id, credential = new_session()
    from app.memory.conversation.service import conversation
    conversation.add_turn(session_id, "private history fixture", "private response fixture")
    try:
        response = authenticated_client.post("/api/chat/stream", json={"message": goal, "session_id": session_id},
                                             headers={SESSION_TOKEN_HEADER: credential})
        assert response.status_code == 200
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
        assert calls == [{"model": MODEL, "messages": public_messages, "max_tokens": 128, "stream": True}]
        mission = next(m for m in mission_service.all() if m.session_id == session_id)
        if reported_model == MODEL:
            assert [e["type"] for e in events] == ["chunk", "done"]
            assert mission.status == MissionStatus.COMPLETED and mission.result.response == "Hello from fixture."
        else:
            assert [e["type"] for e in events] == ["error"]
            assert mission.status == MissionStatus.FAILED
    finally:
        provider.client.close()
