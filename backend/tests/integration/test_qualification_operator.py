import json
from threading import Event
from time import time

import httpx
import pytest

from app.config.settings import settings
from app.llm import provider
from app.providers.catalogue import CatalogueEntry
from app.providers.models import ProviderCapability
from app.providers import qualification, registry as registries
from app.providers.qualification import PROMPT, SYSTEM_PROMPT
from app.providers import qualification_operator as operator
from app.providers.registry import ProviderRegistry

BOLT, ULTRA = operator.PRIORITY[:2]
NEW = 'vendor/reviewed-successor'
SPECIALIST = 'vendor/embedding'


def configure(tmp_path, monkeypatch, routes, entries):
    monkeypatch.setattr(settings, 'NVIDIA_DISCOVERY_ENABLED', True)
    monkeypatch.setattr(settings, 'BASE_URL', provider.DESTINATION.removesuffix('/chat/completions'))
    monkeypatch.setattr(settings, 'NVIDIA_API_KEY', 'synthetic-fixture')
    root = tmp_path / 'private'
    root.mkdir(mode=0o700)
    approval = dict(expires_at=int(time()) + 600, free_requests_remaining=3, max_attempts=3,
                    max_attempts_per_day=3, min_interval_seconds=60, developer_program_free_only=True,
                    paid_overage_disabled=True, free_chat_routes=routes)
    path = root / 'approval.json'
    path.write_text(json.dumps(approval))
    path.chmod(0o600)
    registry = ProviderRegistry()
    registry.open_catalogue(root / 'catalogue.json')
    registry.record_catalogue({model: CatalogueEntry(id=model, discovered_at=1, declared_capabilities=caps)
                               for model, caps in entries.items()})
    return root, registry, approval


def reply(model, *, reported=None):
    return httpx.Response(200, json={'id': 'fixture', 'object': 'chat.completion', 'created': 1,
        'model': reported or model, 'choices': [{'index': 0, 'finish_reason': 'stop',
                                               'message': {'role': 'assistant', 'content': '42'}}],
        'usage': {'prompt_tokens': 25, 'completion_tokens': 2, 'total_tokens': 27}})


def use_mock(monkeypatch, upstream):
    def transport(*, retries, trust_env):
        assert retries == 0 and trust_env is False
        return httpx.MockTransport(upstream)

    monkeypatch.setattr(provider.httpx, 'HTTPTransport', transport)


def test_standing_operator_uses_mission_runtime_priority_and_durable_limits(authenticated_client, monkeypatch, tmp_path):
    root, registry, _ = configure(tmp_path, monkeypatch,
        {BOLT: 'plain', ULTRA: 'disable_thinking', NEW: 'plain', SPECIALIST: 'plain'},
        {NEW: (ProviderCapability.CHAT,), BOLT: (), ULTRA: (), SPECIALIST: (ProviderCapability.EMBEDDING,)})
    clock = time()
    monkeypatch.setattr(operator, 'time', lambda: clock)
    calls = []

    def upstream(request):
        assert str(request.url) == provider.DESTINATION
        payload = json.loads(request.content)
        model = payload.pop('model')
        if model == ULTRA:
            assert payload.pop('chat_template_kwargs') == {'enable_thinking': False}
        assert payload == {'max_tokens': 128, 'messages': [{'role': 'system', 'content': SYSTEM_PROMPT},
                                                         {'role': 'user', 'content': PROMPT}]}
        assert run() == {}  # Another tick cannot overlap the in-flight mission.
        calls.append(model)
        return reply(model)

    use_mock(monkeypatch, upstream)

    def run():
        return operator.run_operator_tick(root, registry, Event())

    assert run() == {BOLT: 'observed_chat'}
    assert run() == {}
    registry = ProviderRegistry()  # Restart does not reset spacing, attempts or authority.
    registry.open_catalogue(root / 'catalogue.json')
    assert run() == {}
    for model in (ULTRA, NEW):
        clock += 61
        assert run() == {model: 'observed_chat'}
    clock += 61
    assert run() == {}
    assert calls == [BOLT, ULTRA, NEW]
    assert registry.qualified() == []
    assert registry.discovered()[NEW].observations[0].capabilities == (ProviderCapability.CHAT,)
    rows = [json.loads(line) for line in (root / 'attempts.jsonl').read_text().splitlines()]
    assert [row['event'] for row in rows] == ['start', 'end'] * 3
    assert [(row['input_tokens'], row['output_tokens'], row['total_tokens'])
            for row in rows if row['event'] == 'end'] == [(25, 2, 27)] * 3


def test_portfolio_window_survives_restart_and_rolling_day(authenticated_client, monkeypatch, tmp_path):
    models = [model for model in operator.PRIORITY if model not in (BOLT, operator.PRIORITY[2], operator.PRIORITY[7])]
    routes = {model: 'disable_thinking' if model == ULTRA else 'plain' for model in models}
    root, registry, values = configure(tmp_path, monkeypatch, routes, dict.fromkeys(models, ()))
    clock = int(time())
    monkeypatch.setattr(operator, 'time', lambda: clock)
    monkeypatch.setattr(qualification, 'time', lambda: clock)
    monkeypatch.setattr(registries, 'time', lambda: clock)
    digest = 'a' * 64
    path = root / 'portfolio-approval-v1.json'
    approval = dict(values, approved_at=clock, expires_at=clock + 48 * 3600,
                    qualification_class='observed-chat-v1', catalogue_sha256=digest,
                    free_requests_remaining=6, max_attempts=6, max_attempts_per_day=5)
    path.write_text(json.dumps(approval))
    path.chmod(0o600)
    (root / 'approval.json').unlink()
    calls = []

    def upstream(request):
        model = json.loads(request.content)['model']
        calls.append(model)
        return reply(model)

    use_mock(monkeypatch, upstream)

    def tick(pin=digest):
        return operator.run_portfolio_tick(root, registry, Event(), catalogue_sha256=pin)

    with pytest.raises(ValueError, match='catalogue'):
        tick('b' * 64)
    for model in models[:5]:
        assert tick() == {model: 'observed_chat'}
        assert tick() == {}
        clock += 61
    path.write_text(json.dumps(dict(approval, expires_at=approval['expires_at'] - 60)))
    clock = approval['approved_at'] + 86401
    assert tick() == {}  # Editing an active approval does not reset the reservation count.
    path.write_text(json.dumps(approval))
    clock = approval['approved_at'] + 305
    registry = ProviderRegistry()
    registry.open_catalogue(root / 'catalogue.json')
    assert tick() == {}
    clock = approval['approved_at'] + 86401
    assert tick() == {models[5]: 'observed_chat'}
    assert calls == models
    assert not registry.qualified()
    path.unlink()
    assert tick() == {}


def test_portfolio_missing_usage_spends_attempt_and_halts_batch(authenticated_client, monkeypatch, tmp_path):
    other = operator.PRIORITY[3]
    root, registry, values = configure(tmp_path, monkeypatch, {ULTRA: 'plain', other: 'plain'}, {ULTRA: (), other: ()})
    (root / 'approval.json').unlink()
    clock = int(time())
    digest = 'a' * 64
    path = root / 'portfolio-approval-v1.json'
    path.write_text(json.dumps(dict(values, approved_at=clock, qualification_class='observed-chat-v1',
                                    catalogue_sha256=digest, expires_at=clock + 1800)))
    path.chmod(0o600)
    monkeypatch.setattr(operator, 'time', lambda: clock)
    payload = reply(ULTRA).json()
    payload['usage'].pop('prompt_tokens')
    use_mock(monkeypatch, lambda _: httpx.Response(200, json=payload))
    assert operator.run_portfolio_tick(root, registry, Event(), catalogue_sha256=digest) == {ULTRA: 'failed'}
    assert not registry.discovered()[ULTRA].observations
    clock += 61
    use_mock(monkeypatch, lambda _: pytest.fail('a failed batch must not dispatch its next model'))
    assert operator.run_portfolio_tick(root, registry, Event(), catalogue_sha256=digest) == {}


def test_renewed_approval_moves_to_next_candidate(authenticated_client, monkeypatch, tmp_path):
    root, registry, approval = configure(tmp_path, monkeypatch, {BOLT: 'plain', ULTRA: 'plain'}, {BOLT: (), ULTRA: ()})
    use_mock(monkeypatch, lambda _: reply(BOLT))
    assert operator.run_operator_tick(root, registry, Event()) == {BOLT: 'observed_chat'}
    (root / 'approval.json').write_text(json.dumps(dict(approval, expires_at=approval['expires_at'] + 61)))
    monkeypatch.setattr(operator, 'time', lambda: time() + 61)
    use_mock(monkeypatch, lambda _: reply(ULTRA))
    assert operator.run_operator_tick(root, registry, Event()) == {ULTRA: 'observed_chat'}


def test_interrupted_reservation_is_not_replayed(authenticated_client, monkeypatch, tmp_path):
    root, registry, _ = configure(tmp_path, monkeypatch, {BOLT: 'plain', ULTRA: 'plain'}, {BOLT: (), ULTRA: ()})
    use_mock(monkeypatch, lambda _: reply(BOLT))
    assert operator.run_operator_tick(root, registry, Event()) == {BOLT: 'observed_chat'}
    journal = root / 'attempts.jsonl'
    # Reproduce the durable state left by process death just before settlement.
    journal.write_bytes(journal.read_bytes().splitlines(keepends=True)[0])
    monkeypatch.setattr(operator, 'time', lambda: time() + 61)
    use_mock(monkeypatch, lambda _: pytest.fail('interrupted attempt must not be replayed'))
    assert operator.run_operator_tick(root, registry, Event()) == {}


@pytest.mark.parametrize('status', [302, 429, 500, 'wrong_identity', 'revoked'])
def test_failure_spends_attempt_without_retry_or_next_model(authenticated_client, monkeypatch, tmp_path, status):
    root, registry, _ = configure(tmp_path, monkeypatch, {BOLT: 'plain', ULTRA: 'plain'}, {BOLT: (), ULTRA: ()})
    calls = []

    def upstream(request):
        calls.append(request.url)
        if status == 'revoked':
            (root / 'approval.json').unlink()
            return reply(BOLT)
        if status == 'wrong_identity':
            return reply(BOLT, reported=ULTRA)
        return httpx.Response(status, headers={'Location': 'https://other.invalid/'}, json={})

    use_mock(monkeypatch, upstream)
    expected = 'quota_unconfirmed' if status == 'revoked' else 'failed'
    assert operator.run_operator_tick(root, registry, Event()) == {BOLT: expected}
    monkeypatch.setattr(operator, 'time', lambda: time() + 61)
    assert operator.run_operator_tick(root, registry, Event()) == {}
    assert len(calls) == 1 and not registry.discovered()[BOLT].observations


def test_absent_unconfirmed_or_nonprivate_approval_does_not_dispatch(tmp_path, monkeypatch):
    root, registry, approval = configure(tmp_path, monkeypatch, {BOLT: 'plain'}, {BOLT: ()})
    use_mock(monkeypatch, lambda _: pytest.fail('unexpected dispatch'))
    path = root / 'approval.json'
    path.chmod(0o644)
    with pytest.raises(PermissionError):
        operator.run_operator_tick(root, registry, Event())
    path.chmod(0o600)
    path.write_text(json.dumps(dict(approval, paid_overage_disabled=False)))
    with pytest.raises(ValueError):
        operator.run_operator_tick(root, registry, Event())
    path.unlink()
    assert operator.run_operator_tick(root, registry, Event()) == {}
    assert not (root / 'attempts.jsonl').exists()
