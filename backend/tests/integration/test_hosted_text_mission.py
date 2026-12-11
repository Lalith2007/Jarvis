import json
from time import time

import httpx
import pytest

from app.agents.hermes.service import hermes
from app.llm.hosted_conversation import HostedConversation
from app.llm.hosted_text import DesktopTypedInput, HostedTextSession
from app.memory.conversation.service import conversation
from app.mission.models import MissionStatus
from app.mission.service import mission_service
from app.providers.catalogue import CatalogueEntry
from app.providers.models import ProviderCapability
from app.providers.registry import ProviderRegistry
from app.security.conversation import new_session

BOLT = 'nvidia/nemotron-3.5-bolt-e4b'


@pytest.fixture
def lane(authenticated_client, monkeypatch):
    from app.llm import orchestrator

    monkeypatch.setattr(orchestrator.llm_provider, 'stream', lambda *a, **kw: pytest.fail('legacy dispatch'))
    registry = ProviderRegistry()
    registry.record_catalogue({BOLT: CatalogueEntry(id=BOLT, context_window=8192, discovered_at=int(time()))})
    registry.qualify(registry.discovered()[BOLT], verified_capabilities=frozenset({ProviderCapability.CHAT}),
                     latency_ms=10, expires_at=time() + 60, request_budget=0, owner_authorized=True)
    owner, credential = new_session()
    sent = []
    mode = {'done': True}

    def upstream(request):
        sent.append(json.loads(request.content))
        packets = [dict(model=BOLT, choices=[{'delta': {'content': 'Blue'}, 'finish_reason': None}]),
                   dict(model=BOLT, choices=[{'delta': {}, 'finish_reason': 'stop'}]),
                   dict(model=BOLT, choices=[], usage=dict(prompt_tokens=12, completion_tokens=1, total_tokens=13))]
        data = ''.join(f'data: {json.dumps(packet)}\n\n' for packet in packets)
        return httpx.Response(200, text=data + ('data: [DONE]\n\n' if mode['done'] else ''),
                              headers={'Content-Type': 'text/event-stream'})

    with HostedConversation(registry, upstream=httpx.MockTransport(upstream), credential=lambda: 'fixture-key',
                            owner=owner, model=BOLT, minutes=5, requests=3, free_entitlement=True,
                            paid_overage_disabled=True, scope_a_passed=True) as broker:
        yield HostedTextSession(owner, broker), owner, credential, sent, mode, broker


def test_raw_text_and_transport_metadata_are_not_typed_submissions(lane):
    from pydantic import ValidationError

    from app.models.chat import ChatRequest

    session, _, credential, sent, _, _ = lane
    for raw in ('hello', ChatRequest(message='hello', transport='text')):
        with pytest.raises(PermissionError, match='typed desktop submission'):
            list(hermes.hosted_text(session, credential, raw))
    for invalid in ({'text': 'hello', 'source': 'transcript'}, {'text': 'hello', 'history': []}, {'text': '  '}):
        with pytest.raises(ValidationError):
            DesktopTypedInput.model_validate(invalid)
    assert not sent


def test_finalized_history_stays_inside_the_hosted_grant(lane):
    session, owner, credential, sent, _, _ = lane
    conversation.add_turn(owner, 'Private local text', 'Private local answer')
    first = list(hermes.hosted_text(session, credential, DesktopTypedInput(text='Name a color.')))
    second = list(hermes.hosted_text(session, credential, DesktopTypedInput(text='Which color?')))
    assert [event.content for event in first] == ['Blue']
    assert [event.content for event in second] == ['Blue']
    assert sent[1]['messages'] == [{'role': 'user', 'content': 'Name a color.'},
                                   {'role': 'assistant', 'content': 'Blue'},
                                   {'role': 'user', 'content': 'Which color?'}]
    mission = mission_service.get(first[-1].mission_id)
    assert mission.status == MissionStatus.COMPLETED
    assert mission._reflection_summary is not None
    assert 'Private local text' in str(conversation.history(owner))
    assert 'Name a color.' not in str(conversation.history(owner))


def test_foreign_credential_and_grounded_request_do_not_dispatch(lane):
    session, _, credential, sent, _, _ = lane
    with pytest.raises(PermissionError):
        list(hermes.hosted_text(session, new_session()[1], DesktopTypedInput(text='Name a color.')))
    denied = list(hermes.hosted_text(session, credential, DesktopTypedInput(text='Summarize the LICENSE')))
    assert denied[-1].type == 'error'
    assert sent == []


def test_partial_and_revoked_turns_never_become_history(lane):
    session, _, credential, sent, mode, broker = lane
    mode['done'] = False
    stream = hermes.hosted_text(session, credential, DesktopTypedInput(text='Name a color.'))
    partial = next(stream)
    assert partial.content == 'Blue'
    with pytest.raises(RuntimeError):
        next(stream)
    assert mission_service.get(partial.mission_id).status == MissionStatus.FAILED
    mode['done'] = True
    list(hermes.hosted_text(session, credential, DesktopTypedInput(text='Which color?')))
    assert sent[1]['messages'] == [{'role': 'user', 'content': 'Which color?'}]
    broker.revoke()
    with pytest.raises(PermissionError):
        list(hermes.hosted_text(session, credential, DesktopTypedInput(text='How are you?')))
    assert len(sent) == 2


def test_hosted_delivery_and_cancellation(lane):
    from threading import Event

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api.streaming import delivery_stream
    from app.execution.control import ExecutionCancelled

    session, owner, credential, sent, mode, _ = lane
    cancel = Event()
    stream = hermes.hosted_text(session, credential, DesktopTypedInput(text='Name a color.'), cancel_event=cancel)
    partial = next(stream)
    cancel.set()
    with pytest.raises(ExecutionCancelled):
        next(stream)
    assert mission_service.get(partial.mission_id).status == MissionStatus.CANCELLED

    fixture = FastAPI()

    @fixture.get('/')
    def delivery():
        submission = DesktopTypedInput(text='Which color?')
        return delivery_stream(lambda signal: hermes.hosted_text(session, credential, submission, signal),
                               session_id=owner, credential=None, worker_name='hosted-text-fixture')

    with TestClient(fixture) as client:
        response = client.get('/')
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
        assert [event['type'] for event in events] == ['chunk', 'done']
        assert events[0]['delivery_id'] == events[1]['delivery_id']
        assert events[1]['session_id'] == owner
        assert sent[1]['messages'] == [{'role': 'user', 'content': 'Which color?'}]

        mode['done'] = False
        response = client.get('/')
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
        assert [event['type'] for event in events] == ['chunk', 'error']
        assert len(sent) == 3
