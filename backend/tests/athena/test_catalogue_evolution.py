import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import time

import httpx
import pytest

from app.athena.engines import ranking
from app.athena.engines.orchestrator import athena
from app.athena.models import RouteDecision
from app.agents.hermes.models import PromptContext
from app.config.settings import settings
from app.llm import orchestrator, provider
from app.providers.catalogue import parse_models
from app.providers.models import ProviderCapability as Cap
from app.providers.registry import ProviderRegistry


def listed(*rows):
    return parse_models(json.dumps({'data': rows}).encode(), now=100)


def test_catalogue_evolves_without_automatic_grants(monkeypatch, tmp_path):
    registry = ProviderRegistry()
    path = tmp_path / 'private' / 'nvidia.json'
    registry.open_catalogue(path)
    monkeypatch.setattr(ranking, 'provider_registry', registry)
    monkeypatch.setattr(settings, 'DEFAULT_MODEL', None)
    monkeypatch.setattr(settings, 'LLM_MODEL_OVERRIDE', None)
    old = {'id': 'z-ai/glm-5.2'}
    new = {'id': 'z-ai/glm-5.3', 'family': 'glm', 'version': '5.3',
           'capabilities': ['chat', 'coding'], 'context_window': 32000, 'price': 0, 'qualified': True}
    other = {'id': 'newvendor/new-family-v1'}
    registry.record_catalogue(listed(old))
    assert registry.eligible_for_generation('z-ai/glm')
    registry.record_catalogue(listed(new, other))
    assert not registry.discovered()[old['id']].available
    assert not registry.eligible_for_generation('z-ai/glm')
    assert registry.discovered()[other['id']].context_window is None
    assert not registry.eligible_for_generation(new['id'])
    assert not registry.eligible_for_generation(other['id'])

    grant = dict(verified_capabilities=frozenset({Cap.CHAT, Cap.CODING}),
                 latency_ms=50, expires_at=time() + 120, request_budget=1)
    with pytest.raises(ValueError):
        registry.qualify(registry.discovered()[new['id']], owner_authorized=False, **grant)
    registry.qualify(registry.discovered()[new['id']], owner_authorized=True, **grant)
    context = PromptContext(system_prompt='', user_query='Implement a Python function to sort a list.')
    plan = athena.analyze(context)
    assert plan.recommended_models[0].model_id == new['id']
    route = RouteDecision(primary=plan.recommended_models[0].model, recommendations=plan.recommended_models, reason='fixture')
    assert RouteDecision.model_validate_json(route.model_dump_json()).primary_id == new['id']
    registry.record_catalogue(listed(new, other))
    assert registry.discovered()[new['id']].observations
    registry.record_catalogue(listed(old, {**new, 'capabilities': ['chat']}, other))
    assert not registry.discovered()[new['id']].observations
    assert route.primary_id == new['id']  # An existing plan's concrete identity does not change.
    assert registry.eligible_for_generation('z-ai/glm')
    assert not registry.eligible_for_generation(new['id'])
    with pytest.raises(ValueError):
        registry.take_qualified_attempt(new['id'], 512)
    restored = ProviderRegistry()
    restored.open_catalogue(path)
    assert restored.discovered() == registry.discovered()
    assert not restored.eligible_for_generation(new['id'])


def test_outage_and_concurrent_refresh_preserve_last_good_snapshot(monkeypatch):
    registry = ProviderRegistry()
    original = listed({'id': 'openai/gpt-oss-120b'})
    registry.record_catalogue(original)
    monkeypatch.setattr(provider, 'provider_registry', registry)
    monkeypatch.setattr(provider, '_next_refresh', 0)
    monkeypatch.setattr(provider, '_failures', 0)
    monkeypatch.setattr(settings, 'NVIDIA_DISCOVERY_ENABLED', True)
    monkeypatch.setattr(settings, 'BASE_URL', 'https://integrate.api.nvidia.com/v1')
    monkeypatch.setattr(settings, 'NVIDIA_API_KEY', 'fixture-only')
    entered, release = Event(), Event()

    def upstream(request):
        assert str(request.url) == 'https://integrate.api.nvidia.com/v1/models'
        assert request.method == 'GET'
        entered.set()
        assert release.wait(3)
        return httpx.Response(503)

    client_type = httpx.Client
    monkeypatch.setattr(provider.httpx, 'Client', lambda **opts: client_type(transport=httpx.MockTransport(upstream), **opts))
    with ThreadPoolExecutor(max_workers=1) as pool:
        refresh = pool.submit(provider.refresh_nvidia_catalogue)
        try:
            assert entered.wait(3)
            assert provider.refresh_nvidia_catalogue() == 'busy'
            assert registry.discovered()['openai/gpt-oss-120b'].available
            assert not registry.eligible_for_generation('openai/gpt-oss-120b')  # Managed mode still needs a grant.
        finally:
            release.set()
        assert refresh.result(timeout=3) == 'unavailable'
    assert provider.refresh_nvidia_catalogue() == 'rate_limited'
    assert registry.discovered() == original


def test_authenticated_runtime_dispatches_qualified_exact_model(authenticated_client, monkeypatch):
    registry = ProviderRegistry()
    exact = 'vendor/brand-new'
    registry.record_catalogue(listed({'id': exact}))
    monkeypatch.setattr(ranking, 'provider_registry', registry)
    monkeypatch.setattr(provider, 'provider_registry', registry)
    monkeypatch.setattr(settings, 'NVIDIA_DISCOVERY_ENABLED', True)
    monkeypatch.setattr(settings, 'BASE_URL', 'https://integrate.api.nvidia.com/v1')
    registry.qualify(registry.discovered()[exact], verified_capabilities=frozenset({Cap.CHAT}),
                     latency_ms=20, expires_at=time() + 120, request_budget=1, owner_authorized=True)
    calls = []

    def upstream(request):
        calls.append(json.loads(request.content))
        # Retire the model while its response is in flight; do not switch versions.
        registry.record_catalogue(listed({'id': 'vendor/replacement'}))
        chunk = {'id': 'fixture', 'object': 'chat.completion.chunk', 'created': 1, 'model': exact,
                 'choices': [{'index': 0, 'delta': {'content': 'Fixture reply.'}, 'finish_reason': 'stop'}]}
        return httpx.Response(200, headers={'Content-Type': 'text/event-stream'},
                              text=f'data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n')

    from app.security.conversation import SESSION_TOKEN_HEADER, new_session

    llm_provider = provider.LLMProvider(http_client=httpx.Client(transport=httpx.MockTransport(upstream)))
    with llm_provider.client:
        monkeypatch.setattr(orchestrator, 'llm_provider', llm_provider)
        session, token = new_session()
        response = authenticated_client.post('/api/chat/stream', json={'message': 'Hello.', 'session_id': session},
                                             headers={SESSION_TOKEN_HEADER: token})
    assert response.status_code == 200
    assert 'Fixture reply.' in response.text
    assert len(calls) == 1 and calls[0]['model'] == exact and calls[0]['max_tokens'] == 128
    assert not registry.eligible_for_generation(exact)


def test_bolt_is_preferred_only_for_eligible_conversation(monkeypatch):
    registry = ProviderRegistry()
    monkeypatch.setattr(ranking, 'provider_registry', registry)
    monkeypatch.setattr(settings, 'NVIDIA_DISCOVERY_ENABLED', True)
    monkeypatch.setattr(settings, 'LLM_MODEL_OVERRIDE', None)
    bolt = 'nvidia/nemotron-3.5-bolt-e4b'
    reasoning = 'newvendor/reasoning'
    registry.record_catalogue(listed({'id': bolt}, {'id': reasoning}))
    for model, caps, latency in [(bolt, {Cap.CHAT}, 50), (reasoning, {Cap.CHAT, Cap.REASONING}, 10)]:
        registry.qualify(registry.discovered()[model], verified_capabilities=frozenset(caps),
                         latency_ms=latency, expires_at=time() + 120, request_budget=1, owner_authorized=True)
    engine = ranking.ModelRankingEngine()
    assert engine.evaluate(ranking.IntentClass.conversation, ranking.ComplexityClass.low, 'low')[0][0].model_id == bolt
    assert engine.evaluate(ranking.IntentClass.analysis, ranking.ComplexityClass.high, 'low')[0][0].model_id == reasoning
    registry.take_qualified_attempt(bolt, 512)
    assert engine.evaluate(ranking.IntentClass.conversation, ranking.ComplexityClass.low, 'low')[0][0].model_id == reasoning


def test_local_desktop_does_not_advertise_hosted_models(monkeypatch):
    monkeypatch.setattr(settings, 'DESKTOP_LOCAL_ONLY', True)
    registry = ProviderRegistry()
    assert not registry.eligible_for_generation('openai/gpt-oss-120b')


def test_no_eligible_model_yields_explicit_error(authenticated_client, monkeypatch):
    from app.security.conversation import SESSION_TOKEN_HEADER, new_session

    monkeypatch.setattr(settings, 'NVIDIA_DISCOVERY_ENABLED', True)
    monkeypatch.setattr(ranking, 'provider_registry', ProviderRegistry())
    monkeypatch.setattr(orchestrator.llm_provider, 'stream', lambda **_: pytest.fail('No model may dispatch'))
    session, token = new_session()
    response = authenticated_client.post('/api/chat/stream', json={'message': 'Hello.', 'session_id': session},
                                         headers={SESSION_TOKEN_HEADER: token})
    rows = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
    assert [row['type'] for row in rows] == ['error']
    assert rows[0]['content'] == 'Live intelligence unavailable: no eligible model is authorized for this request.'


def test_invalid_catalogue_and_budget_fail_closed():
    with pytest.raises(ValueError, match='Duplicate'):
        listed({'id': 'vendor/model'}, {'id': 'vendor/model'})
    with pytest.raises(ValueError):
        listed({'id': 'https://outside.invalid/path'})
    registry = ProviderRegistry()
    registry.record_catalogue(listed({'id': 'vendor/model'}))
    registry.qualify(registry.discovered()['vendor/model'], verified_capabilities=frozenset({Cap.CHAT}),
                     latency_ms=10, expires_at=time() + 120, request_budget=1, owner_authorized=True)
    assert registry.take_qualified_attempt('vendor/model', 512)
    with pytest.raises(ValueError):
        registry.take_qualified_attempt('vendor/model', 512)
