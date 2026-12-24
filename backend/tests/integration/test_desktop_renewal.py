import json
from time import monotonic, time

import httpx
import pytest

from app.llm import desktop_renewal as renewal
from app.llm.nvidia_smoke import DESTINATION
from app.providers.catalogue import CatalogueEntry
from app.providers.qualification import PROMPT, SYSTEM_PROMPT


@pytest.fixture
def release(monkeypatch):
    entry = CatalogueEntry(id=renewal.BOLT_MODEL, discovered_at=1)
    monkeypatch.setattr(renewal, 'reviewed_bolt_route', lambda root: entry)
    return 'a' * 40


def test_local_check_requires_runtime_denial_without_transport(authenticated_client, tmp_path, release, monkeypatch):
    from app.mission.controller import mission_controller

    monkeypatch.setattr(httpx, 'HTTPTransport', lambda *a, **kw: pytest.fail('transport created'))
    renewal.check_runtime(tmp_path)
    monkeypatch.setattr(mission_controller, 'run_qualification', lambda *args: None)
    with pytest.raises(RuntimeError):
        renewal.check_runtime(tmp_path)


def test_renewal_only_once_through_runtime(authenticated_client, tmp_path, release, monkeypatch):
    calls = []
    records = {}

    def create(label, value):
        if label in records:
            raise FileExistsError
        records[label] = value

    def dispatch(request):
        assert 'reserved' in records and len(records) == 1
        assert request.method == 'POST' and str(request.url) == DESTINATION
        assert request.headers['authorization'] == 'Bearer test-only'
        assert json.loads(request.content) == {'model': renewal.BOLT_MODEL, 'max_tokens': 128, 'messages': [
            {'role': 'system', 'content': SYSTEM_PROMPT}, {'role': 'user', 'content': PROMPT}]}
        calls.append(True)
        return httpx.Response(200, json=reply())

    def run():
        renewal.renew(tmp_path, release, create, lambda: 'test-only', lambda: True,
                      monotonic() + 25, httpx.MockTransport(dispatch))

    run()
    with pytest.raises(FileExistsError):
        run()
    assert calls == [True] and 'test-only' not in str(records) and PROMPT not in str(records)
    entry = renewal.admit(tmp_path, release, records.__getitem__)
    assert entry.observations[-1].verified_at <= time()
    with pytest.raises(ValueError):
        renewal.admit(tmp_path, 'b' * 40, records.__getitem__)
    with monkeypatch.context() as clock:
        verified = entry.observations[-1].verified_at
        for now in (verified - 1, verified + 7 * 86400):
            clock.setattr(renewal, 'time', lambda: now)
            with pytest.raises(ValueError):
                renewal.admit(tmp_path, release, records.__getitem__)
    records['passed'] += b'!'
    with pytest.raises(ValueError):
        renewal.admit(tmp_path, release, records.__getitem__)


def reply():
    return {'model': renewal.BOLT_MODEL, 'choices': [{'index': 0, 'finish_reason': 'stop',
            'message': {'role': 'assistant', 'content': '42'}}],
            'usage': {'prompt_tokens': 41, 'completion_tokens': 3, 'total_tokens': 44}}


@pytest.mark.parametrize('fault', ['model', 'usage', 'length', 'tools', 'answer', 'redirect', 'expired', 'revoked'])
def test_fail_closed(authenticated_client, tmp_path, release, fault):
    records = {}
    attempts = []

    def dispatch(request):
        attempts.append(True)
        data = reply()
        if fault == 'redirect':
            return httpx.Response(302, headers={'location': 'https://example.invalid'})
        if fault == 'model':
            data['model'] += '-other'
        if fault == 'usage':
            data['usage']['prompt_tokens'] = '41'
        if fault == 'length':
            data['choices'][0]['finish_reason'] = 'length'
        if fault == 'tools':
            data['choices'][0]['message']['tool_calls'] = [{}]
        if fault == 'answer':
            data['choices'][0]['message']['content'] = 'wrong'
        return httpx.Response(200, json=data)

    deadline = monotonic() + (-1 if fault == 'expired' else 25)
    with pytest.raises((RuntimeError, ValueError, PermissionError)):
        renewal.renew(tmp_path, release, records.__setitem__, lambda: 'test-only', lambda: fault != 'revoked',
                      deadline, httpx.MockTransport(dispatch))
    if fault in ('expired', 'revoked'):
        assert not attempts and not records
    else:
        assert attempts == [True] and set(records) == {'reserved'}
