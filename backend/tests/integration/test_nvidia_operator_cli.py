import hashlib
import json
from time import time

import pytest

import nvidia_operator as cli
from app.config.settings import settings
from app.llm import provider
from app.mission.store import mission_store
from app.providers.catalogue import CatalogueEntry
from app.providers.registry import ProviderRegistry
from .test_qualification_operator import reply, use_mock


def test_portfolio_tick_requires_an_approved_exact_snapshot(authenticated_client, monkeypatch, tmp_path):
    from app.providers import qualification_operator as operator, registry as registries

    root = tmp_path / 'owner'
    root.mkdir(mode=0o700)
    snapshot = root / 'snapshot.json'
    model = operator.PRIORITY[1]
    snapshot.write_text(json.dumps([CatalogueEntry(id=model, discovered_at=1).model_dump(mode='json')]))
    snapshot.chmod(0o600)
    source = snapshot.read_bytes()
    digest = hashlib.sha256(source).hexdigest()
    assert cli.run_portfolio(root, snapshot, digest) == {}
    now = int(time())
    grant = root / 'portfolio-approval-v1.json'
    grant.write_text(operator.PortfolioApproval(approved_at=now, expires_at=now + 48 * 3600,
        qualification_class='observed-chat-v1', catalogue_sha256=digest, free_requests_remaining=1,
        max_attempts=1, max_attempts_per_day=5, min_interval_seconds=60, developer_program_free_only=True,
        paid_overage_disabled=True, free_chat_routes={model: 'disable_thinking'}).model_dump_json())
    grant.chmod(0o600)
    monkeypatch.setattr(registries, 'provider_registry', ProviderRegistry())
    monkeypatch.setattr(settings, 'NVIDIA_API_KEY', 'fixture')
    monkeypatch.setattr(settings, 'BASE_URL', provider.DESTINATION.removesuffix('/chat/completions'))
    monkeypatch.setattr(settings, 'NVIDIA_DISCOVERY_ENABLED', False)
    monkeypatch.setattr(mission_store, 'root', tmp_path / 'unused')
    calls = []

    def dispatch(request):
        calls.append(json.loads(request.content))
        return reply(model)

    use_mock(monkeypatch, dispatch)
    snapshot.write_bytes(source + b' ')
    with pytest.raises(ValueError, match='reviewed portfolio catalogue'):
        cli.run_portfolio(root, snapshot, digest)
    assert not (root / 'attempts.jsonl').exists()
    snapshot.write_bytes(source)
    assert cli.run_portfolio(root, snapshot, digest) == {model: 'observed_chat'}
    assert cli.run_portfolio(root, snapshot, digest) == {}
    assert len(calls) == 1 and calls[0]['chat_template_kwargs'] == {'enable_thinking': False}


def test_saved_catalogue_one_shot_uses_real_mission_and_shared_ledger(authenticated_client, monkeypatch, tmp_path):
    root = tmp_path / 'owner'
    root.mkdir(mode=0o700)
    snapshot = tmp_path / 'accepted.json'
    snapshot.write_text(json.dumps([CatalogueEntry(id=cli.BOLT, discovered_at=1).model_dump(mode='json')]))
    monkeypatch.setattr(cli, 'SNAPSHOT_SHA256', hashlib.sha256(snapshot.read_bytes()).hexdigest())
    monkeypatch.setattr(settings, 'NVIDIA_API_KEY', 'fixture')
    monkeypatch.setattr(settings, 'BASE_URL', provider.DESTINATION.removesuffix('/chat/completions'))
    monkeypatch.setattr(settings, 'NVIDIA_DISCOVERY_ENABLED', False)
    monkeypatch.setattr(mission_store, 'root', tmp_path / 'unused')
    from app.providers import registry as registries

    registry = ProviderRegistry()
    monkeypatch.setattr(registries, 'provider_registry', registry)
    calls = []

    def dispatch(request):
        assert request.method == 'POST' and str(request.url) == provider.DESTINATION
        assert json.loads(request.content)['model'] == cli.BOLT
        assert json.loads(request.content)['max_tokens'] == 128
        calls.append(request.url)
        return reply(cli.BOLT)

    use_mock(monkeypatch, dispatch)
    snapshot.write_text('[]')
    with pytest.raises(ValueError, match='accepted NVIDIA catalogue'):
        cli.run_bolt(snapshot, root)
    assert not (root / 'attempts.jsonl').exists() and not calls
    snapshot.write_text(json.dumps([CatalogueEntry(id=cli.BOLT, discovered_at=1).model_dump(mode='json')]))
    assert cli.run_bolt(snapshot, root) == 'observed_chat'
    lane = root / 'one-shot-bolt'
    assert not (lane / 'approval.json').exists()
    assert registry.discovered()[cli.BOLT].observations and not registry.qualified()
    assert [json.loads(row)['event'] for row in (root / 'attempts.jsonl').read_text().splitlines()] == ['start', 'end']
    with pytest.raises(FileExistsError):
        cli.run_bolt(snapshot, root)
    assert len(calls) == 1


@pytest.mark.parametrize('fail_at', [None, 0, 2])
def test_scope_a_trial_is_fixed_bounded_and_never_replayed(authenticated_client, monkeypatch, tmp_path, fail_at):
    import httpx
    from app.providers import registry as registries

    root = tmp_path / 'owner'
    root.mkdir(mode=0o700)
    snapshot = root / 'authorized-catalogue-get' / 'nvidia.json'
    snapshot.parent.mkdir(mode=0o700)
    snapshot.write_text(json.dumps([CatalogueEntry(id=cli.BOLT, discovered_at=1).model_dump(mode='json')]))
    snapshot.chmod(0o600)
    digest = hashlib.sha256(snapshot.read_bytes()).hexdigest()
    monkeypatch.setattr(registries, 'provider_registry', ProviderRegistry())
    monkeypatch.setattr(settings, 'NVIDIA_API_KEY', 'fixture')
    monkeypatch.setattr(settings, 'BASE_URL', provider.DESTINATION.removesuffix('/chat/completions'))
    monkeypatch.setattr(settings, 'NVIDIA_DISCOVERY_ENABLED', False)
    monkeypatch.setattr(mission_store, 'root', tmp_path / 'unused')
    user_messages = ['Use BLUE as the color for this conversation. Reply only OK.',
                     'Which color did I give you? Reply with the color only.',
                     'Change the color to GREEN. Reply only with the new color.']
    answers = ['42', 'OK', 'BLUE', 'GREEN']
    sent = []

    def dispatch(request):
        index = len(sent)
        payload = json.loads(request.content)
        sent.append(payload)
        assert str(request.url) == provider.DESTINATION and request.method == 'POST'
        assert payload['model'] == cli.BOLT and payload['max_tokens'] == 128
        assert len(payload['messages']) == max(2, index * 2)
        if index:
            assert [msg['content'] for msg in payload['messages'] if msg['role'] == 'user'] == user_messages[:index]
            assert [msg['content'] for msg in payload['messages'] if msg['role'] == 'assistant'] == answers[1:index]
        if index == fail_at:
            return httpx.Response(402, json={'error': 'fixture billing denied'})
        result = reply(cli.BOLT).json()
        result['choices'][0]['message']['content'] = answers[index]
        return httpx.Response(200, json=result)

    use_mock(monkeypatch, dispatch)
    result = cli.run_bolt(snapshot, root, trial_sha256=digest)
    journal = (root / 'attempts.jsonl').read_text()
    assert 'fixture billing denied' not in journal and 'Which color' not in journal
    assert len(sent) == (4 if fail_at is None else fail_at + 1)
    if fail_at is None:
        assert result == 'scope_a_passed'
        record = json.loads((root / 'scope-a-bolt-v1' / 'acceptance.json').read_bytes())
        assert record['catalogue_sha256'] == digest and record['attempts'] == 4
        from app.providers.qualification_operator import read_scope_a_acceptance, read_reviewed_scope_a

        evidence = {'record': record, 'trial': [json.loads(row) for row in journal.splitlines()]}
        pin = hashlib.sha256(json.dumps(evidence, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        assert read_reviewed_scope_a(root, catalogue_sha256=digest, evidence_sha256=pin).model == cli.BOLT
        with pytest.raises(ValueError, match='reviewed Scope A evidence'):
            read_reviewed_scope_a(root, catalogue_sha256=digest, evidence_sha256='0' * 64)
        assert read_scope_a_acceptance(root, catalogue_sha256=digest).model == cli.BOLT
        with pytest.raises(ValueError):
            read_scope_a_acceptance(root, catalogue_sha256='0' * 64)
        from app.providers import hosted_evidence, qualification_operator
        from app.providers.models import ProviderCapability

        with pytest.raises(ValueError, match='reviewed trial'):
            hosted_evidence.read_desktop_bolt_evidence(root)  # Release pins reject synthetic evidence.
        monkeypatch.setattr(hosted_evidence, '_CATALOGUE_PIN', digest)
        monkeypatch.setattr(hosted_evidence, '_EVIDENCE_PIN', pin)
        entry = hosted_evidence.read_desktop_bolt_evidence(root)
        assert entry.id == cli.BOLT and entry.available
        assert entry.observations[0].verified_at == record['verified_at']
        assert entry.observations[0].capabilities == (ProviderCapability.CHAT,)
        with monkeypatch.context() as clock:
            clock.setattr(qualification_operator, 'time', lambda: record['verified_at'] + 7 * 86400 + 1)
            route = hosted_evidence.reviewed_bolt_route(root)
            assert route.id == cli.BOLT and not route.observations
            with pytest.raises(ValueError, match='reviewed trial'):
                hosted_evidence.read_desktop_bolt_evidence(root)
        original = snapshot.read_bytes()
        snapshot.write_bytes(original + b' ')
        with pytest.raises(ValueError, match='reviewed catalogue'):
            hosted_evidence.read_desktop_bolt_evidence(root)
        snapshot.write_bytes(original)
        snapshot.chmod(0o644)
        with pytest.raises(PermissionError, match='owner-private'):
            hosted_evidence.read_desktop_bolt_evidence(root)
        snapshot.chmod(0o600)

        ledger = root / 'attempts.jsonl'
        rows = ledger.read_text().splitlines(keepends=True)
        ledger.write_text(''.join(rows[:-1]))
        with pytest.raises(ValueError):
            read_scope_a_acceptance(root, catalogue_sha256=digest)
        # Change otherwise valid measured usage. Local validation still passes; the release pin must not.
        changed = json.loads(rows[-1])
        changed['input_tokens'] += 1
        changed['total_tokens'] += 1
        ledger.write_text(''.join(rows[:-1]) + json.dumps(changed) + '\n')
        assert read_scope_a_acceptance(root, catalogue_sha256=digest).model == cli.BOLT
        with pytest.raises(ValueError, match='reviewed Scope A evidence'):
            hosted_evidence.read_desktop_bolt_evidence(root)
        with pytest.raises(ValueError, match='reviewed Scope A evidence'):
            hosted_evidence.reviewed_bolt_route(root)
        ledger.write_text(''.join(rows))
        ledger.chmod(0o644)
        with pytest.raises(PermissionError):
            read_scope_a_acceptance(root, catalogue_sha256=digest)
    else:
        assert result != 'scope_a_passed'
        assert json.loads(journal.splitlines()[-1])['http_status'] == 402
        assert not (root / 'scope-a-bolt-v1' / 'acceptance.json').exists()
    with pytest.raises(FileExistsError):
        cli.run_bolt(snapshot, root, trial_sha256=digest)
    assert len(sent) == (4 if fail_at is None else fail_at + 1)


def test_operator_requires_explicit_confirmation(monkeypatch, capsys):
    monkeypatch.setattr('sys.argv', ['nvidia_operator.py', 'probe-bolt', '--catalogue', 'snapshot.json'])
    monkeypatch.setattr(cli, 'private_root', lambda: pytest.fail('must deny before touching private state'))
    with pytest.raises(SystemExit) as outcome:
        cli.main()
    assert outcome.value.code == 2
    assert '--confirm-free-and-authorize-one-request' in capsys.readouterr().err
