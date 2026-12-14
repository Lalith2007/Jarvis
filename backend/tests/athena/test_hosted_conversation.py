"""Scope B contract. No account credentials or external requests."""
import json
from time import monotonic, time

import httpx
import pytest

from app.llm.hosted_conversation import HostedConversation, HostedUsage, TextPair
from app.llm.nvidia_smoke import DESTINATION
from app.providers.catalogue import CatalogueEntry
from app.providers.models import ProviderCapability
from app.providers.registry import ProviderRegistry

BOLT = 'nvidia/nemotron-3.5-bolt-e4b'
CALL = dict(owner='owned-fixture', turn_id='1', model=BOLT, text='Name a color.')
USAGE = dict(prompt_tokens=12, completion_tokens=1, total_tokens=13)


@pytest.fixture
def registry():
    registry = ProviderRegistry()
    entry = CatalogueEntry(id=BOLT, context_window=8192, discovered_at=int(time()))
    registry.record_catalogue({BOLT: entry})
    registry.qualify(registry.discovered()[BOLT], verified_capabilities=frozenset({ProviderCapability.CHAT}),
                     latency_ms=10, expires_at=time() + 60, request_budget=0, owner_authorized=True)
    return registry


def broker(registry, handler, **kwargs):
    return HostedConversation(registry, upstream=httpx.MockTransport(handler), credential=lambda: 'fixture-key',
                              owner='owned-fixture', model=BOLT, minutes=5,
                              **({'requests': 2, 'free_entitlement': True, 'paid_overage_disabled': True,
                                  'scope_a_passed': True} | kwargs))


def reply(*, model=BOLT, usage=USAGE):
    return httpx.Response(200, json=dict(model=model, usage=usage, choices=[{
        'message': {'role': 'assistant', 'content': 'Blue'}, 'finish_reason': 'stop'}]))


def sse(*, model=BOLT, done=True):
    packets = [dict(model=BOLT, choices=[{'delta': {'content': 'Blue'}, 'finish_reason': None}]),
               dict(model=model, choices=[{'delta': {}, 'finish_reason': 'stop'}]),
               dict(model=BOLT, choices=[], usage=USAGE)]
    data = ''.join(f'data: {json.dumps(packet)}\n\n' for packet in packets)
    return httpx.Response(200, text=data + ('data: [DONE]\n\n' if done else ''),
                          headers={'Content-Type': 'text/event-stream'})


@pytest.mark.parametrize('flag', ['scope_a_passed', 'free_entitlement', 'paid_overage_disabled'])
def test_probe_observation_does_not_authorize_ordinary_dispatch(registry, flag):
    with pytest.raises(PermissionError):
        broker(registry, lambda _: pytest.fail('transport accessed'), **{flag: False})


def test_exact_scope_context_and_independent_budget(registry):
    sent = []

    def respond(request):
        assert str(request.url) == DESTINATION
        assert request.method == 'POST'
        assert request.headers['Authorization'] == 'Bearer fixture-key'
        sent.append(json.loads(request.content))
        return sse() if sent[-1]['stream'] else reply()

    with broker(registry, respond) as gate:
        with pytest.raises(PermissionError):
            list(gate.generate(**(CALL | {'model': 'alias'})))
        with pytest.raises(PermissionError):
            list(gate.generate(**(CALL | {'owner': 'another-fixture'})))
        assert list(gate.generate(**CALL)) == ['Blue', HostedUsage(BOLT, 12, 1, 13)]
        with pytest.raises(PermissionError):
            list(gate.generate(**CALL))
        assert list(gate.generate(**(CALL | {'turn_id': '2', 'text': 'Use that color.'}), stream=True,
                                  history=(TextPair(user='Name a color.', assistant='Blue'),))) == [
                                      'Blue', HostedUsage(BOLT, 12, 1, 13)]
        with pytest.raises(PermissionError):
            list(gate.generate(**(CALL | {'turn_id': '3'})))
    assert len(sent) == 2
    assert sent[1] == {'model': BOLT, 'max_tokens': 128, 'stream': True,
                       'stream_options': {'include_usage': True}, 'messages': [
                           {'role': 'user', 'content': 'Name a color.'},
                           {'role': 'assistant', 'content': 'Blue'},
                           {'role': 'user', 'content': 'Use that color.'}]}
    assert registry.qualified() == []  # B neither needs nor creates a registry dispatch grant.


def test_revocation_expiry_and_declaration_changes_deny_before_transport(registry, monkeypatch):
    import app.llm.hosted_conversation as module

    def denied(_):
        pytest.fail('transport accessed')

    with broker(registry, denied) as grant:
        grant.revoke()
        with pytest.raises(PermissionError):
            list(grant.generate(**CALL))
    with broker(registry, denied) as grant, monkeypatch.context() as clock:
        clock.setattr(module, 'monotonic', lambda: monotonic() + 500)
        with pytest.raises(PermissionError):
            list(grant.generate(**CALL))
    with broker(registry, denied) as grant:
        registry.record_catalogue({})
        with pytest.raises(PermissionError):
            list(grant.generate(**CALL))


def test_unsafe_input_and_upstream_errors_never_expand_scope(registry):
    count = 0

    def upstream(_):
        nonlocal count
        count += 1
        return httpx.Response(307, headers={'Location': 'https://example.invalid'}, text='fixture-private-error')

    with broker(registry, upstream) as gate:
        with pytest.raises(ValueError):
            list(gate.generate(**(CALL | {'text': 'x' * 4096})))
        with pytest.raises(RuntimeError, match='Hosted conversation unavailable') as error:
            list(gate.generate(**CALL))
        assert 'fixture-private-error' not in str(error.value)
        with pytest.raises(PermissionError):
            list(gate.generate(**CALL))
    assert count == 1


@pytest.mark.parametrize('response', [lambda: reply(model='wrong'),
    lambda: reply(usage=USAGE | {'completion_tokens': True}), lambda: reply(usage=None),
    lambda: reply(usage=dict(prompt_tokens=12, completion_tokens=0, total_tokens=12))])
def test_invalid_response_never_exposes_text(registry, response):
    with broker(registry, lambda _: response()) as gate:
        with pytest.raises(RuntimeError, match='Hosted conversation unavailable'):
            next(gate.generate(**CALL))


def test_truncated_stream_does_not_settle_even_with_usage_and_done(registry):
    def truncated(_):
        return httpx.Response(200, content=sse().content.replace(b'"stop"', b'"length"'),
                              headers={'Content-Type': 'text/event-stream'})

    with broker(registry, truncated) as gate:
        chunks = gate.generate(**CALL, stream=True)
        assert next(chunks) == 'Blue'
        with pytest.raises(RuntimeError, match='Hosted conversation unavailable'):
            next(chunks)


@pytest.mark.parametrize('changed_model, done', [('wrong', True), (BOLT, False)])
def test_partial_stream_cannot_finalize_or_retry(registry, changed_model, done):
    with broker(registry, lambda _: sse(model=changed_model, done=done)) as gate:
        chunks = gate.generate(**CALL, stream=True)
        assert next(chunks) == 'Blue'
        with pytest.raises(RuntimeError, match='Hosted conversation unavailable'):
            next(chunks)
        with pytest.raises(PermissionError):
            next(gate.generate(**CALL, stream=True))


def test_revocation_blocks_next_stream_chunk_and_terminal_usage(registry):
    with broker(registry, lambda _: sse()) as gate:
        chunks = gate.generate(**CALL, stream=True)
        assert next(chunks) == 'Blue'
        gate.revoke()
        with pytest.raises(PermissionError):
            next(chunks)
