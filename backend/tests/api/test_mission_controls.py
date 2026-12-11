from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from app.mission.models import MissionStatus
from app.mission.service import mission_service


def test_unwired_replace_does_not_report_success(authenticated_client):
    mission = mission_service.create("Synthetic control fixture")
    mission_service.update_status(mission, MissionStatus.EXECUTING)
    response = authenticated_client.post(f"/api/mission/{mission.id}/replace", json={"new_goal": "Fixture"})
    assert response.status_code == 501
    assert mission.status == MissionStatus.EXECUTING
    assert not mission.metadata.get("paused")


@pytest.fixture
def owned_mission():
    from app.mission.controller import mission_controller
    from app.security.conversation import new_session

    session_id, token = new_session()
    mission, execution = mission_controller.create('Say hello', session_id=session_id)
    headers = {'X-Jarvis-Session-Id': session_id, 'X-Jarvis-Session-Token': token}
    return mission, execution, headers


@pytest.mark.parametrize('action', ['pause', 'resume', 'cancel'])
def test_control_requires_conversation_ownership(authenticated_client, owned_mission, action):
    from app.security.conversation import new_session

    mission, _, _ = owned_mission
    other, token = new_session()
    foreign = {'X-Jarvis-Session-Id': other, 'X-Jarvis-Session-Token': token}
    path = f'/api/mission/{mission.id}/{action}'
    assert authenticated_client.post(path).status_code == 404
    assert authenticated_client.post(path, headers=foreign).status_code == 404
    assert mission.status == MissionStatus.CREATED


@pytest.mark.parametrize('action', ['pause', 'cancel'])
def test_control_before_worker_dispatch(authenticated_client, owned_mission, monkeypatch, action):
    from app.llm import orchestrator
    from app.mission.controller import mission_controller

    mission, execution, headers = owned_mission
    called = Event()

    def generate(**kwargs):
        called.set()
        return 'Fixture response'

    monkeypatch.setattr(orchestrator.llm_provider, 'chat', generate)
    path = f'/api/mission/{mission.id}'
    assert authenticated_client.post(f'{path}/{action}', headers=headers).status_code in (200, 202)
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(mission_controller.execute, mission, execution)
        if action == 'pause':
            assert not called.wait(0.15)
            assert authenticated_client.post(f'{path}/resume', headers=headers).status_code == 200
        result, _ = future.result(timeout=3)
    assert result.success == (action == 'pause')
    assert called.is_set() == (action == 'pause')
    assert mission.status.value == ('completed' if action == 'pause' else 'cancelled')
    assert execution.runtime_session is None


def test_blocked_provider_cancels_only_after_cleanup(authenticated_client, owned_mission, monkeypatch):
    from app.llm import orchestrator
    from app.mission.controller import mission_controller

    mission, execution, headers = owned_mission
    started, release = Event(), Event()

    def generate(**kwargs):
        started.set()
        assert release.wait(3)
        return 'Discard this late response'

    monkeypatch.setattr(orchestrator.llm_provider, 'chat', generate)
    path = f'/api/mission/{mission.id}'
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(mission_controller.execute, mission, execution)
        try:
            assert started.wait(2)
            for _ in range(2):
                response = authenticated_client.post(f'{path}/cancel', headers=headers)
                assert response.status_code == 202
                assert response.json()['status'] == 'cancelling'
                assert response.json()['in_flight'] == 1
            assert authenticated_client.post(f'{path}/resume', headers=headers).status_code == 409
            assert execution.runtime_session is not None
            assert not future.done()
            mission_controller.complete(mission, execution, 'Invalid late callback', mission.session_id)
            assert mission.status == MissionStatus.CANCELLING
            assert 'Invalid late callback' not in mission.result.response
        finally:
            release.set()
        result, _ = future.result(timeout=3)
    assert not result.success
    assert mission.status == MissionStatus.CANCELLED
    assert 'late response' not in mission.result.response
    assert execution.runtime_session is None
    assert authenticated_client.post(f'{path}/cancel', headers=headers).status_code == 200


def test_scheduled_cancel_does_not_wait_for_due_time_or_stop_other_work(authenticated_client, monkeypatch):
    from app.llm import orchestrator
    from app.mission.controller import mission_controller
    from app.platform.event_bus import event_bus
    from app.platform.subscriber import EventSubscriber
    from app.security.conversation import new_session

    session_id, token = new_session()
    mission, execution = mission_controller.create('Scheduled fixture', session_id=session_id,
                                                  metadata={'schedule_at': '2099-01-01T00:00:00+00:00'})
    cancelled = Event()
    async def on_cancel(_):
        cancelled.set()

    subscriber = EventSubscriber(on_cancel, ['mission'], ['MissionCancelled'],
                                 session_id=session_id, mission_id=mission.id)
    event_bus.subscribe(subscriber)
    try:
        monkeypatch.setattr(orchestrator.llm_provider, 'chat', lambda **kwargs: 'Independent fixture')
        assert mission_controller.execute(mission, execution)[0].success
        assert mission.status == MissionStatus.QUEUED
        response = authenticated_client.post(f'/api/mission/{mission.id}/cancel', headers={
            'X-Jarvis-Session-Id': session_id, 'X-Jarvis-Session-Token': token,
        })
        assert response.status_code in (200, 202)
        assert mission_controller.run('Independent hello')[0].output == 'Independent fixture'
        assert cancelled.wait(2)
        assert execution.runtime_session is None
        assert mission.status == MissionStatus.CANCELLED
    finally:
        event_bus.unsubscribe(subscriber)


@pytest.mark.parametrize('terminal', [MissionStatus.CANCELLED, MissionStatus.COMPLETED, MissionStatus.FAILED])
def test_late_workers_cannot_change_terminal_mission(terminal, monkeypatch):
    from app.mission.controller import mission_controller
    from app.platform.publisher import EventPublisher

    mission, execution = mission_controller.create('Terminal state fixture', session_id='fixture-owner')
    if terminal == MissionStatus.CANCELLED:
        mission_service.cancel(mission)
    elif terminal == MissionStatus.COMPLETED:
        mission_controller.complete(mission, execution, 'original result', mission.session_id)
    else:
        mission_controller.fail(mission, execution, 'original failure', mission.session_id)
    original = mission.model_dump()
    execution_status = execution.status
    events = []
    monkeypatch.setattr(EventPublisher, 'publish', lambda **event: events.append(event))

    mission_service.update_status(mission, MissionStatus.EXECUTING)
    mission_service.pause(mission)
    mission_service.resume(mission)
    mission_service.cancel(mission)
    mission_controller.complete(mission, execution, 'late success', mission.session_id)
    mission_controller.fail(mission, execution, 'late failure', mission.session_id)

    assert mission.model_dump() == original
    assert execution.status == execution_status
    assert events == []
