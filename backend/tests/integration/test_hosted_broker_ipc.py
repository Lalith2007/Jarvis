"""Exercise the private Runtime channel against a separate disposable mock worker."""
import json
import struct
import sys
from threading import Event

import pytest

from app.agents.hermes.service import hermes
from app.execution.control import ExecutionCancelled
from app.llm.hosted_broker_ipc import spawn_hosted_broker
from app.llm.hosted_conversation import BOLT_MODEL
from app.llm.hosted_text import DesktopTypedInput, HostedTextSession
from app.security.conversation import new_session

WORKER = r'''
import json, os, socket, sys
from time import monotonic, time
import httpx
from app.llm.hosted_broker_ipc import serve_broker
from app.llm.hosted_conversation import BOLT_MODEL, HostedConversation
from app.providers.catalogue import CatalogueEntry
from app.providers.models import ProviderCapability
from app.providers.registry import ProviderRegistry

mode, owner, fd = sys.argv[1:]
assert 'NVIDIA_API_KEY' not in os.environ and 'JARVIS_API_TOKEN' not in os.environ
fixture_key = 'fixture-child-only'
registry = ProviderRegistry()
registry.record_catalogue({BOLT_MODEL: CatalogueEntry(id=BOLT_MODEL, context_window=8192, discovered_at=int(time()))})
registry.qualify(registry.discovered()[BOLT_MODEL], verified_capabilities=frozenset({ProviderCapability.CHAT}),
                 latency_ms=10, expires_at=time() + 60, request_budget=0, owner_authorized=True)

def upstream(request):
    assert request.headers['Authorization'] == 'Bearer ' + fixture_key
    body = json.loads(request.content)
    assert body['max_tokens'] == 128 and body['model'] == BOLT_MODEL and body['stream'] is True
    assert len(body['messages']) in (1, 3) and 'Private local' not in str(body)
    answer = 'Blue' if len(body['messages']) == 1 else 'Still blue'
    frames = [dict(model=BOLT_MODEL, choices=[dict(delta=dict(content=answer), finish_reason='stop')]),
              dict(model=BOLT_MODEL, choices=[], usage=dict(prompt_tokens=4, completion_tokens=2, total_tokens=6))]
    data = ''.join('data: ' + json.dumps(packet) + '\n\n' for packet in frames)
    if mode != 'partial':
        data += 'data: [DONE]\n\n'
    return httpx.Response(200, text=data, headers={'Content-Type': 'text/event-stream'})

with socket.socket(fileno=int(fd)) as peer, HostedConversation(
    registry, upstream=httpx.MockTransport(upstream), credential=lambda: fixture_key,
    owner=owner, model=BOLT_MODEL, minutes=1, requests=2, free_entitlement=True,
    paid_overage_disabled=True, scope_a_passed=True,
) as broker:
    if mode == 'expiring':
        broker._expires = monotonic() + 0.1
    serve_broker(peer, owner=owner, broker=broker)
'''


@pytest.fixture
def worker(request, authenticated_client, tmp_path):
    owner, credential = new_session()
    command = [sys.executable, '-B', '-c', WORKER, getattr(request, 'param', 'ok')]
    with spawn_hosted_broker(command, owner=owner, model=BOLT_MODEL, minutes=1, state_dir=tmp_path) as (client, process):
        yield HostedTextSession(owner, client), credential, process, client._channel
    assert process.poll() is not None


def test_private_worker_process_supports_scoped_conversation(worker):
    session, credential, process, _ = worker
    from app.memory.conversation.service import conversation

    conversation.add_turn(session.owner, 'Private local fixture', 'Private local answer')
    with pytest.raises(PermissionError):
        list(hermes.hosted_text(session, new_session()[1], DesktopTypedInput(text='How are you?')))
    first = DesktopTypedInput(text='Name a color.')
    follow_up = DesktopTypedInput(text='Which color?')
    events = list(hermes.hosted_text(session, credential, first))
    assert [event.content for event in events] == ['Blue']
    broker = session._broker
    with pytest.raises(PermissionError):
        broker.take_usage(session.owner, 'unrelated')
    assert broker.take_usage(session.owner, events[0].mission_id) == dict(
        model=BOLT_MODEL, prompt_tokens=4, completion_tokens=2, total_tokens=6)
    with pytest.raises(PermissionError):
        broker.take_usage(session.owner, events[0].mission_id)
    assert [event.content for event in hermes.hosted_text(session, credential, follow_up)] == ['Still blue']
    session.revoke()
    assert process.wait(timeout=5) == 0
    with pytest.raises(PermissionError):
        list(hermes.hosted_text(session, credential, DesktopTypedInput(text='Say hello.')))


@pytest.mark.parametrize('worker', ['partial'], indirect=True)
def test_worker_partial_output_cannot_finish_or_reopen_transport(worker):
    session, credential, _, _ = worker
    stream = hermes.hosted_text(session, credential, DesktopTypedInput(text='Name a color.'))
    assert next(stream).content == 'Blue'
    with pytest.raises(RuntimeError, match='Hosted conversation unavailable'):
        next(stream)
    with pytest.raises(PermissionError):
        list(hermes.hosted_text(session, credential, DesktopTypedInput(text='Which color?')))


@pytest.mark.parametrize('extra', [{'model': 'other-model'}, {'file': '/private/example'}, {'owner': 'other'}])
def test_worker_rejects_injected_authority_or_attachments(worker, extra):
    _, _, process, channel = worker
    payload = json.dumps(dict(text='Name a color.', history=[], turn_id='fixed', **extra)).encode()
    channel.sendall(struct.pack('!I', len(payload)) + payload)
    assert channel.recv(1) == b''
    assert process.wait(timeout=5) == 0


@pytest.mark.parametrize('worker', ['expiring'], indirect=True)
def test_idle_worker_exits_at_grant_expiry(worker):
    session, credential, process, _ = worker
    assert process.wait(timeout=3) == 0
    with pytest.raises(PermissionError, match='scope denied'):
        list(hermes.hosted_text(session, credential, DesktopTypedInput(text='Which color?')))


def test_interruption_discards_reply_and_closes_the_owned_grant(worker):
    session, credential, process, _ = worker
    cancel = Event()
    stream = hermes.hosted_text(session, credential, DesktopTypedInput(text='Name a color.'), cancel_event=cancel)
    assert next(stream).content == 'Blue'
    cancel.set()
    with pytest.raises(ExecutionCancelled):
        next(stream)
    assert process.wait(timeout=3) == 0
    with pytest.raises(PermissionError, match='scope denied'):
        list(hermes.hosted_text(session, credential, DesktopTypedInput(text='Which color?')))


def test_owned_worker_exit_fails_closed(worker):
    session, credential, process, _ = worker
    process.kill()
    assert process.wait(timeout=5) < 0
    with pytest.raises(PermissionError, match='scope denied'):
        list(hermes.hosted_text(session, credential, DesktopTypedInput(text='Which color?')))


def test_worker_rejects_oversized_frame_without_waiting_for_body(worker):
    _, _, process, channel = worker
    channel.sendall(struct.pack('!I', 1024 * 1024))
    assert channel.recv(1) == b''
    assert process.wait(timeout=5) == 0
