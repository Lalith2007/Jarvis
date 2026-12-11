import json
from threading import Barrier, Lock
from time import monotonic, time

import httpx
import pytest

from app.agents.hermes.models import PromptContext
from app.athena.engines import orchestrator, ranking
from app.capabilities.builtin import runtime_cap
from app.config.settings import settings
from app.llm import orchestrator as llm_orchestration, provider
from app.llm.nvidia_smoke import DESTINATION
from app.mission import capabilities
from app.providers.catalogue import CatalogueEntry
from app.providers.models import ProviderCapability as Cap
from app.providers.registry import ProviderRegistry
from app.security.conversation import SESSION_TOKEN_HEADER, new_session
from app.security.model_workflow import WorkflowAuthorization

MODELS = ('test/first', 'test/second', 'test/reviewer')
QUERY = ('Compare two approaches to dividing twelve counters between three groups for a classroom activity. '
         'Analyze which approach makes the resulting equality easier to understand, and explain the assumptions and tradeoffs without external information.')


@pytest.fixture
def workflow(monkeypatch):
    registry = ProviderRegistry()
    catalogue = {name: CatalogueEntry(id=name, discovered_at=1, context_window=8192) for name in MODELS}
    registry.record_catalogue(catalogue)
    for index, entry in enumerate(catalogue.values()):
        registry.qualify(entry, verified_capabilities=frozenset({Cap.CHAT, Cap.REASONING}),
                         latency_ms=20 + index, expires_at=time() + 120, request_budget=4, owner_authorized=True)
    approval = WorkflowAuthorization()
    session, token = new_session()
    approval.approve(session, frozenset(MODELS), expires_at=monotonic() + 120, requests=4, confirmed_free=True)
    for module in (orchestrator, ranking, capabilities):
        monkeypatch.setattr(module, 'provider_registry', registry)
    monkeypatch.setattr(orchestrator, 'workflow_authorization', approval)
    monkeypatch.setattr(capabilities, 'workflow_authorization', approval)
    monkeypatch.setattr(settings, 'MODEL_WORKFLOW_ENABLED', True)
    monkeypatch.setattr(settings, 'NVIDIA_DISCOVERY_ENABLED', True)
    return approval, session, token


def test_authenticated_parallel_proposals_feed_independent_review_and_synthesis(authenticated_client, monkeypatch, workflow):
    approval, session, token = workflow
    simple = orchestrator.athena.analyze(PromptContext(system_prompt='', user_query='Hello.', metadata={'session_id': session}))
    assert simple.model_workflow == []
    decision = orchestrator.athena.analyze(PromptContext(system_prompt='', user_query=QUERY, metadata={'session_id': session}))
    assert [step.stage for step in decision.model_workflow] == ['proposal', 'alternative', 'review', 'synthesis']
    start_together = Barrier(2, timeout=3)
    calls, lock = [], Lock()

    def fixture_http(request):
        body = json.loads(request.content)
        assert str(request.url) == DESTINATION and body['max_tokens'] == 128 and not body.get('stream')
        system, user = body['messages']
        stage = system['content'].split('Athena model step: ')[1].splitlines()[0]
        data = json.loads(user['content'])
        assert data['task'] == QUERY
        with lock:
            calls.append((stage, body['model']))
        if stage in ('proposal', 'alternative'):
            assert data['artifacts'] == []
            start_together.wait()
        else:
            expected = ['proposal', 'alternative'] if stage == 'review' else ['proposal', 'alternative', 'review']
            assert [(item['stage'], item['text']) for item in data['artifacts']] == [(s, f'{s} fixture') for s in expected]
        content = 'Four counters per group.' if stage == 'synthesis' else f'{stage} fixture'
        return httpx.Response(200, json={'object': 'chat.completion', 'model': body['model'],
                                         'choices': [{'message': {'content': content, 'role': 'assistant'}}]})

    monkeypatch.setattr(settings, 'BASE_URL', DESTINATION.rsplit('/chat/completions', 1)[0])
    monkeypatch.setattr(provider, 'provider_registry', capabilities.provider_registry)
    with httpx.Client(transport=httpx.MockTransport(fixture_http)) as http_client:
        monkeypatch.setattr(llm_orchestration, 'llm_provider', provider.LLMProvider(http_client=http_client))
        response = authenticated_client.post('/api/chat/stream', json={'message': QUERY, 'session_id': session},
                                             headers={SESSION_TOKEN_HEADER: token})
    assert response.status_code == 200 and 'Four counters per group.' in response.text
    assert set(calls[:2]) == {('proposal', MODELS[0]), ('alternative', MODELS[1])}
    assert calls[2:] == [('review', MODELS[2]), ('synthesis', MODELS[0])]
    assert not approval.eligible(session)


def test_reservation_rejects_cross_owner_and_replay(workflow):
    approval, session, _ = workflow
    decision = orchestrator.athena.analyze(PromptContext(system_prompt='', user_query=QUERY, metadata={'session_id': session}))
    steps = {step.stage: step for step in decision.model_workflow}
    assert not approval.eligible('owner-two')
    pins = {name: object() for name in MODELS}
    with pytest.raises(PermissionError):
        approval.reserve('owner-two', 'mission-one', steps, pins)
    reservation = approval.reserve(session, 'mission-one', steps, pins)
    with pytest.raises(PermissionError):
        reservation.claim('owner-two', 'mission-one', 'proposal', steps['proposal'])
    assert reservation.claim(session, 'mission-one', 'proposal', steps['proposal']) is pins[steps['proposal'].model_id]
    with pytest.raises(PermissionError):
        reservation.claim(session, 'mission-one', 'proposal', steps['proposal'])
    with pytest.raises(PermissionError):
        approval.reserve(session, 'mission-two', steps, pins)


def test_failed_review_never_delivers_candidates_or_runs_synthesis(authenticated_client, monkeypatch, workflow):
    _, session, token = workflow
    calls = []

    def runtime(context, *, route_decision, checkpoint):
        stage = route_decision.reason.split(': ')[1]
        calls.append(stage)
        if stage == 'review':
            raise ValueError('fixture refusal')
        return 'Internal draft, never deliver.'

    monkeypatch.setattr(runtime_cap.llm, 'chat', runtime)
    response = authenticated_client.post('/api/chat/stream', json={'message': QUERY, 'session_id': session},
                                         headers={SESSION_TOKEN_HEADER: token})
    assert 'Mission execution failed' in response.text and 'Internal draft' not in response.text
    assert sorted(calls) == ['alternative', 'proposal', 'review']


def test_active_workflow_cannot_use_a_replacement_grant(workflow):
    registry = capabilities.provider_registry
    first, second, reviewer = MODELS
    pins = registry.pin_workflow([first, second, reviewer, first])
    original = registry.discovered()
    registry.record_catalogue({name: original[name] for name in (first, second)})
    registry.record_catalogue(original)
    registry.qualify(original[reviewer], verified_capabilities=frozenset({Cap.CHAT}),
                     latency_ms=20, expires_at=time() + 120, request_budget=1, owner_authorized=True)
    assert registry.take_qualified_attempt(first, 1024, expected_grant=pins[first])
    assert registry.take_qualified_attempt(first, 1024, expected_grant=pins[first])
    with pytest.raises(ValueError, match='Qualified model request denied'):
        registry.take_qualified_attempt(reviewer, 1024, expected_grant=pins[reviewer])
    assert registry.take_qualified_attempt(reviewer, 1024)


def test_expired_workflow_cannot_dispatch(authenticated_client, monkeypatch, workflow):
    _, session, token = workflow
    # Model approval expires just after construction, before Runtime starts.
    monkeypatch.setattr(runtime_cap, 'monotonic', lambda: monotonic() + 121)
    calls = []
    monkeypatch.setattr(runtime_cap.llm, 'chat', lambda *args, **kwargs: calls.append(args))
    response = authenticated_client.post('/api/chat/stream', json={'message': QUERY, 'session_id': session},
                                         headers={SESSION_TOKEN_HEADER: token})
    assert 'Mission execution failed' in response.text
    assert calls == []
