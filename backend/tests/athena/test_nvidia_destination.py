import json
from time import time

import httpx
import pytest

from app.llm.nvidia_smoke import DESTINATION
from app.llm.provider import OfficialNvidiaTransport


@pytest.mark.parametrize(('method', 'url'), [
    ('GET', DESTINATION),
    ('POST', DESTINATION + '?redirect=elsewhere'),
    ('POST', DESTINATION + '/'),
    ('POST', DESTINATION.replace('https:', 'http:')),
    ('POST', DESTINATION.replace('.com', '.com.example.invalid')),
    ('POST', DESTINATION.replace('.com', '.com:8443')),
])
def test_official_transport_rejects_before_forwarding(method, url):
    def unexpected(_):
        pytest.fail('Unapproved request reached upstream')

    with httpx.Client(transport=OfficialNvidiaTransport(httpx.MockTransport(unexpected))) as client:
        with pytest.raises(ValueError, match='destination denied'):
            client.request(method, url)


def test_official_transport_rejects_an_overridden_host():
    def unexpected(_):
        pytest.fail('An overridden Host reached upstream')

    with httpx.Client(transport=OfficialNvidiaTransport(httpx.MockTransport(unexpected))) as client:
        with pytest.raises(ValueError, match='destination denied'):
            client.post(DESTINATION, headers={'Host': 'example.invalid'})


def test_official_transport_never_follows_redirect_even_if_client_would():
    sent = []

    def reply(request):
        sent.append(str(request.url))
        return httpx.Response(307, headers={'Location': 'https://example.invalid/elsewhere'})

    with httpx.Client(transport=OfficialNvidiaTransport(httpx.MockTransport(reply)), follow_redirects=True) as client:
        with pytest.raises(ValueError, match='redirect denied'):
            client.post(DESTINATION, json={'stream': True})
    assert sent == [DESTINATION]


def test_production_client_refuses_legacy_lane_without_generation_grant(monkeypatch):
    from app.llm import provider

    def unexpected(_):
        pytest.fail('An ungranted attempt reached the network transport')

    monkeypatch.setattr(provider.httpx, 'HTTPTransport', lambda **_: httpx.MockTransport(unexpected))
    monkeypatch.setattr(provider.settings, 'BASE_URL', DESTINATION.removesuffix('/chat/completions'))
    monkeypatch.setattr(provider.provider_registry, 'eligible_for_generation', lambda _: True)
    monkeypatch.setattr(provider.provider_registry, 'take_qualified_attempt', lambda *a, **kw: False)
    p = provider.LLMProvider()
    with p.client:
        with pytest.raises(PermissionError, match='grant required'):
            p.chat(model='nvidia/model', messages=[{'role': 'user', 'content': 'synthetic'}])


@pytest.mark.parametrize('reported', ['exact', 'different'])
def test_official_stream_checks_reported_model_before_yield(monkeypatch, caplog, reported):
    from app.llm import provider
    from app.providers.catalogue import parse_models
    from app.providers.models import ProviderCapability
    from app.providers.registry import ProviderRegistry

    model = 'nvidia/nemotron-3.5-bolt-e4b'
    registry = ProviderRegistry()
    registry.record_catalogue(parse_models(json.dumps({'data': [{'id': model}]}).encode(), int(time())))
    registry.qualify(registry.discovered()[model], verified_capabilities=frozenset({ProviderCapability.CHAT}),
                     latency_ms=20, expires_at=time() + 60, request_budget=1, owner_authorized=True)
    monkeypatch.setattr(provider, 'provider_registry', registry)
    monkeypatch.setattr(provider.settings, 'BASE_URL', DESTINATION.removesuffix('/chat/completions'))
    sent = []

    def reply(request):
        assert str(request.url) == DESTINATION
        sent.append(json.loads(request.content))
        base = {'id': 'fixture', 'object': 'chat.completion.chunk', 'created': 1,
                'model': model if reported == 'exact' else 'nvidia/other'}
        chunks = [{**base, 'choices': [{'index': 0, 'delta': {'content': 'synthetic result'}}]},
                  {**base, 'choices': [], 'usage': {'prompt_tokens': 4, 'completion_tokens': 2, 'total_tokens': 6}}]
        return httpx.Response(200, text=''.join(f'data: {json.dumps(chunk)}\n\n' for chunk in chunks) + 'data: [DONE]\n\n')

    monkeypatch.setattr(provider.httpx, 'HTTPTransport', lambda **_: httpx.MockTransport(reply))
    p = provider.LLMProvider()
    with p.client, caplog.at_level('INFO', logger=provider.__name__):
        stream = p.stream(model=model, messages=[{'role': 'user', 'content': 'synthetic input'}])
        if reported == 'different':
            with pytest.raises(ValueError, match='model mismatch'):
                next(stream)
        else:
            assert list(stream) == ['synthetic result']
    assert len(sent) == 1 and sent[0]['model'] == model and sent[0]['max_tokens'] == 128
    assert sent[0]['stream_options'] == {'include_usage': True}
    assert (f'NVIDIA Runtime provider_reported={model}' in caplog.text) == (reported == 'exact')
    assert ('NVIDIA Runtime usage input=4 output=2 total=6' in caplog.text) == (reported == 'exact')
    assert 'synthetic input' not in caplog.text and 'synthetic result' not in caplog.text
    assert not registry.eligible_for_generation(model)
