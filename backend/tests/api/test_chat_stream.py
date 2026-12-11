import asyncio
import json
import os
import socket
import threading
import time

import httpx
import uvicorn

import pytest

from app.agents.hermes.service import hermes
from app.llm import orchestrator
from app.memory.conversation.service import conversation
from app.mission.models import MissionStatus
from app.mission.service import mission_service
from app.runtime.manager import runtime_manager
from app.runtime.stream import stream_registry
from app.security.conversation import SESSION_TOKEN_HEADER, new_session


@pytest.mark.parametrize("provider_fails", [False, True])
def test_chat_stream_has_one_terminal_event(authenticated_client, monkeypatch, provider_fails):
    attempts = []
    statuses_during_generation = []
    goal = f"Hello operator {provider_fails}"

    def generate(*, model, messages, checkpoint=None):
        attempts.append(model)
        statuses_during_generation.append(next(m.status for m in mission_service.all() if m.goal == goal))
        yield "Fixture chunk"
        if provider_fails:
            raise RuntimeError("fixture-sensitive provider error")

    before_handles = set(stream_registry._streams)
    session_id, credential = new_session()
    conversation.clear()
    mission_service.clear()
    try:
        monkeypatch.setattr(orchestrator.llm_provider, "stream", generate)
        response = authenticated_client.post("/api/chat/stream", json={
            "message": goal, "session_id": session_id,
        }, headers={SESSION_TOKEN_HEADER: credential})
        assert response.status_code == 200
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
        assert [event["type"] for event in events] == ["chunk", "error" if provider_fails else "done"]
        assert events[0]["content"] == "Fixture chunk"
        assert "fixture-sensitive" not in response.text
        assert len(attempts) == 1
        assert statuses_during_generation == [MissionStatus.EXECUTING]
        mission = next(m for m in mission_service.all() if m.goal == goal)
        assert mission.status == (MissionStatus.FAILED if provider_fails else MissionStatus.COMPLETED)
        if not provider_fails:
            assert mission.result.response == "Fixture chunk"
        assert len(conversation.history(session_id)) == (0 if provider_fails else 2)
        assert set(stream_registry._streams) == before_handles
    finally:
        conversation.clear()


def test_closing_delivery_iterator_cancels_mission_and_provider(monkeypatch):
    goal = "Hello cancellation fixture"
    closed = []

    def generate(*, model, messages, checkpoint=None):
        try:
            yield "First chunk"
            pytest.fail("Cancelled stream must not request another chunk")
        finally:
            closed.append(True)

    monkeypatch.setattr(orchestrator.llm_provider, "stream", generate)
    session_id = "fixture-cancel"
    stream = hermes.chat_stream(goal, session_id=session_id)
    try:
        assert next(stream).content == "First chunk"
    finally:
        stream.close()
    mission = next(m for m in mission_service.all() if m.goal == goal)
    assert mission.status == MissionStatus.CANCELLED
    assert closed == [True]
    assert conversation.history(session_id) == []


def test_cancel_owned_stream_while_provider_read_is_blocked(authenticated_client, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from app.execution.control import ExecutionCancelled

    goal = 'Hello stream control fixture'
    session_id, credential = new_session()
    blocked, release, closed = threading.Event(), threading.Event(), threading.Event()
    output = []

    def generate(**kwargs):
        try:
            yield 'First chunk'
            blocked.set()
            assert release.wait(3)
            yield 'Late chunk'
        finally:
            closed.set()

    def consume():
        with pytest.raises(ExecutionCancelled):
            for payload in hermes.chat_stream(goal, session_id=session_id):
                output.append(payload.content)

    monkeypatch.setattr(orchestrator.llm_provider, 'stream', generate)
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(consume)
        try:
            assert blocked.wait(2)
            mission = mission_service.for_session(session_id)[0]
            response = authenticated_client.post(f'/api/mission/{mission.id}/cancel', headers={
                'X-Jarvis-Session-Id': session_id, SESSION_TOKEN_HEADER: credential,
            })
            assert response.status_code == 202
            assert response.json()['in_flight'] == 1
            assert mission.status == MissionStatus.CANCELLING
            assert not closed.is_set()
        finally:
            release.set()
        future.result(timeout=3)
    assert closed.is_set()
    assert output == ['First chunk']
    assert mission.status == MissionStatus.CANCELLED
    assert conversation.history(session_id) == []


def test_cancel_unclaimed_runtime_stream_releases_handle(authenticated_client, monkeypatch):
    from app.mission.controller import mission_controller

    def generate(**kwargs):
        pytest.fail('Unclaimed stream must not initialize the provider')
        yield ''

    monkeypatch.setattr(orchestrator.llm_provider, 'stream', generate)
    session_id, token = new_session()
    result, execution = mission_controller.run('Hello unclaimed stream', session_id=session_id, stream=True)
    mission = mission_service.for_session(session_id)[0]
    handle = result.metadata['stream_id']
    assert handle in stream_registry._streams
    response = authenticated_client.post(f'/api/mission/{mission.id}/cancel', headers={
        'X-Jarvis-Session-Id': session_id, SESSION_TOKEN_HEADER: token,
    })
    assert response.status_code == 200
    assert response.json()['status'] == 'cancelled'
    assert execution.runtime_session is None
    assert handle not in stream_registry._streams


def test_slow_sse_consumer_bounds_provider_read_ahead(monkeypatch):
    from app.api.routes import chat_stream
    from app.models.chat import ChatRequest

    too_far_ahead = threading.Event()
    closed = threading.Event()

    def generate(*, model, messages, checkpoint=None):
        try:
            for index in range(100):
                if index == 18:
                    too_far_ahead.set()
                yield f'chunk {index}'
        finally:
            closed.set()

    async def check():
        response = await chat_stream(ChatRequest(message='Hello backpressure fixture'))
        body = response.body_iterator
        try:
            assert 'chunk 0' in await anext(body)
            assert not await asyncio.to_thread(too_far_ahead.wait, 0.25)
        finally:
            await body.aclose()
        assert await asyncio.to_thread(closed.wait, 2)

    monkeypatch.setattr(orchestrator.llm_provider, 'stream', generate)
    asyncio.run(check())


@pytest.mark.parametrize('provider_fails', [False, True])
def test_reflection_only_sees_finalized_runtime_and_own_session(authenticated_client, monkeypatch, provider_fails):
    from app.mission.builder import athena
    from app.reflection.orchestrator import reflection_orchestrator

    goal = f'Hello reflection fixture {provider_fails}'
    session_id, credential = new_session()
    order = []
    analyze = athena.analyze
    reflect = reflection_orchestrator.reflect

    def force_reflection(context):
        decision = analyze(context)
        decision.requires_reflection = True
        return decision

    def generate(*, model, messages, checkpoint=None):
        yield 'First '
        if provider_fails:
            raise RuntimeError('fixture error')
        yield 'second'
        order.append('provider exhausted')

    def observe_reflection(mission_id, session_id, mission_dict, graph):
        mission = mission_service.get(mission_id)
        assert mission.status == MissionStatus.REFLECTING
        runtime = next(node for node in graph.nodes.values() if node.capability == 'runtime.generate')
        order.append((session_id, mission.goal, runtime.status.value, runtime.result))
        return reflect(mission_id, session_id, mission_dict, graph)

    monkeypatch.setattr(orchestrator.llm_provider, 'stream', generate)
    monkeypatch.setattr(athena, 'analyze', force_reflection)
    monkeypatch.setattr(reflection_orchestrator, 'reflect', observe_reflection)
    response = authenticated_client.post('/api/chat/stream', json={'message': goal, 'session_id': session_id},
                                         headers={SESSION_TOKEN_HEADER: credential})
    if provider_fails:
        assert order == []
        assert '"type":"error"' in response.text
    else:
        assert order == ['provider exhausted', (session_id, goal, 'completed', 'First second')]
        assert '"type":"done"' in response.text


def test_http_disconnect_releases_runtime_and_stream(monkeypatch):
    from main import app

    port = os.getenv('JARVIS_TEST_LOOPBACK_PORT')
    if port is None:
        pytest.skip('Set JARVIS_TEST_LOOPBACK_PORT to a free, allowed loopback port')
    goal = 'Hello HTTP disconnect fixture'
    session_id, credential = new_session()
    existing_workers = set(threading.enumerate())
    finished = threading.Event()
    release_read = threading.Event()

    def generate(*, model, messages, checkpoint=None):
        try:
            yield 'First chunk'
            release_read.wait(4)
            yield 'Must not become a completed turn'
        finally:
            finished.set()

    monkeypatch.setenv('JARVIS_API_TOKEN', 'fixture-token')
    monkeypatch.setattr(orchestrator.llm_provider, 'stream', generate)
    initial_sessions = runtime_manager.get_statistics()['active_sessions_count']
    initial_handles = set(stream_registry._streams)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(('127.0.0.1', int(port)))
        server = uvicorn.Server(uvicorn.Config(
            app, lifespan='off', ws='none', log_level='warning', timeout_graceful_shutdown=3,
        ))
        worker = threading.Thread(target=server.run, kwargs={'sockets': [listener]}, daemon=True)
        worker.start()
        try:
            deadline = time.monotonic() + 3
            while not server.started and worker.is_alive() and time.monotonic() < deadline:
                time.sleep(0.01)
            assert server.started, 'Fixture Uvicorn did not start'
            with httpx.Client(trust_env=False, timeout=5) as client:
                with client.stream('POST', f'http://127.0.0.1:{port}/api/chat/stream',
                                   headers={'Authorization': 'Bearer fixture-token', SESSION_TOKEN_HEADER: credential},
                                   json={'message': goal, 'session_id': session_id}) as response:
                    assert response.status_code == 200
                    assert json.loads(next(response.iter_lines())[6:])['content'] == 'First chunk'
            # Allow the socket close to reach ASGI before simulating a provider read returning.
            time.sleep(0.1)
            release_read.set()
            assert finished.wait(3)
            mission = next(m for m in mission_service.all() if m.goal == goal)
            deadline = time.monotonic() + 3
            # Terminal status deliberately follows cleanup. Wait for the terminal transition,
            # then independently assert resource counts returned to baseline.
            while mission.status != MissionStatus.CANCELLED and time.monotonic() < deadline:
                time.sleep(0.01)
            assert mission.status == MissionStatus.CANCELLED
            assert runtime_manager.get_statistics()['active_sessions_count'] == initial_sessions
            assert set(stream_registry._streams) == initial_handles
            assert conversation.history(session_id) == []
            for thread in set(threading.enumerate()) - existing_workers:
                if thread.name == 'jarvis-chat-stream':
                    thread.join(timeout=2)
                    assert not thread.is_alive()
        finally:
            release_read.set()
            server.should_exit = True
            worker.join(timeout=5)
        assert not worker.is_alive()
