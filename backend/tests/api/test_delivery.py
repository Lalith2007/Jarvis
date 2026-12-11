import asyncio
import json

import pytest

from app.delivery.models import DeliveryPayload
from app.delivery.receipts import delivery_receipts
from app.llm import orchestrator
from app.mission.controller import mission_controller
from app.mission.models import MissionStatus
from app.mission.service import mission_service
from app.security.conversation import SESSION_TOKEN_HEADER, new_session
from app.wake.session import wake_session_registry


def scope():
    session, token = new_session()
    return session, {'X-Jarvis-Session-Id': session, SESSION_TOKEN_HEADER: token}


def test_stream_ack_is_scoped_idempotent_and_does_not_update_mission(authenticated_client, monkeypatch):
    def generate(**_):
        yield 'Fixture text'

    monkeypatch.setattr(orchestrator.llm_provider, 'stream', generate)
    session, headers = scope()
    _, foreign = scope()
    reply = authenticated_client.post('/api/chat/stream', headers=headers, json={'message': 'Hello', 'session_id': session})
    events = [json.loads(line[6:]) for line in reply.text.splitlines() if line.startswith('data: ')]
    assert [event['type'] for event in events] == ['chunk', 'done']
    done = events[-1]
    mission = mission_service.get_owned(done['mission_id'], session)
    assert mission.status == MissionStatus.COMPLETED
    before = mission.model_dump()
    reflection = f'/api/mission/{mission.id}/reflection'
    assert authenticated_client.get(reflection, headers=foreign).status_code == 404
    assert authenticated_client.get(reflection, headers=headers).json()['delivery_outcomes'] == []
    base = f"/api/mission/{mission.id}/delivery/{done['delivery_id']}"
    assert authenticated_client.get(base, headers=headers).json()['status'] == 'awaiting_ack'
    for denied_headers in ({}, foreign, {'X-Jarvis-Session-Id': session}):
        assert authenticated_client.post(f'{base}/ack', headers=denied_headers, json={'outcome': 'received'}).status_code == 404
    wrong_mission, _ = mission_controller.create('Unrelated', session_id=session)
    assert authenticated_client.post(f"/api/mission/{wrong_mission.id}/delivery/{done['delivery_id']}/ack",
                                     headers=headers, json={'outcome': 'received'}).status_code == 404
    for _ in range(2):
        ack = authenticated_client.post(f'{base}/ack', headers=headers, json={'outcome': 'received'})
        assert ack.status_code == 200 and ack.json()['status'] == 'received'
    assert authenticated_client.post(f'{base}/ack', headers=headers, json={'outcome': 'failed'}).status_code == 409
    assert mission.model_dump() == before
    report = authenticated_client.get(reflection, headers=headers).json()
    assert report['mission_id'] == mission.id
    assert report['delivery_outcomes'] == [{
        'delivery_id': done['delivery_id'], 'mission_id': mission.id, 'kind': 'text', 'status': 'received',
    }]
    assert 'Fixture text' not in str(report)


def test_audio_receipts_require_played_and_only_winning_ack_updates_wake(authenticated_client):
    session, headers = scope()
    other, _ = scope()
    manager = wake_session_registry.get_manager('desktop', session)
    wake = manager.begin_or_resume()
    mission, _ = mission_controller.create('Fixture wake', session_id=session, metadata={'mission_type': 'wake_greeting'})
    mission_service.complete(mission, 'Fixture greeting')
    path = f'/api/mission/{mission.id}/delivery'
    for outcome in ('failed', 'interrupted', 'played'):
        audio = delivery_receipts.open(mission.id, session, 'audio')
        assert audio is not None
        url = f'{path}/{audio.id}/ack'
        assert authenticated_client.post(url, headers=headers, json={'outcome': outcome}).status_code == 409
        assert delivery_receipts.offer(audio)
        assert authenticated_client.post(url, headers=headers, json={'outcome': 'received'}).status_code == 409
        for _ in range(2):
            response = authenticated_client.post(url, headers=headers, json={'outcome': outcome})
            assert response.status_code == 200 and response.json()['status'] == outcome
        assert wake.greeting_count == int(outcome == 'played')
    assert wake_session_registry.get_manager('desktop', other).is_first_interaction
    assert mission.status == MissionStatus.COMPLETED


def test_expired_delivery_is_abandoned_and_late_ack_rejected(authenticated_client, monkeypatch):
    from app.delivery import receipts

    session, headers = scope()
    mission, _ = mission_controller.create('Fixture reminder', session_id=session)
    item = delivery_receipts.open(mission.id, session, 'text')
    assert item is not None and delivery_receipts.offer(item)
    now = item.expires
    monkeypatch.setattr(receipts, 'time', type('Clock', (), {'monotonic': lambda: now}))
    url = f'/api/mission/{mission.id}/delivery/{item.id}'
    assert authenticated_client.get(url, headers=headers).json()['status'] == 'abandoned'
    assert authenticated_client.post(f'{url}/ack', headers=headers, json={'outcome': 'received'}).status_code == 409
    assert mission.status == MissionStatus.CREATED
    delivery_receipts.settle_transport(item, 'failed')
    assert authenticated_client.get(url, headers=headers).json()['status'] == 'abandoned'
    now += 300
    assert authenticated_client.get(url, headers=headers).status_code == 404


def test_terminal_receipt_expires_without_extending_on_repeat(monkeypatch):
    from app.delivery import receipts

    now = 0
    monkeypatch.setattr(receipts, 'time', type('Clock', (), {'monotonic': lambda: now}))
    store = receipts.DeliveryReceipts()
    item = store.open('mission', 'owner', 'audio')
    assert store.offer(item)
    now = 1
    assert store.read_or_ack(item.id, 'owner', 'mission', 'played')[1]
    now = 300
    assert not store.read_or_ack(item.id, 'owner', 'mission', 'played')[1]
    now = 301
    assert store.read_or_ack(item.id, 'owner', 'mission') is None


@pytest.mark.parametrize('cancel_mission', [False, True])
def test_aborted_sse_delivery_is_interrupted(cancel_mission):
    asyncio.run(check_aborted_sse_delivery(cancel_mission))


async def check_aborted_sse_delivery(cancel_mission):
    from app.api.streaming import delivery_stream

    session, _ = scope()
    mission, _ = mission_controller.create('Fixture disconnect', session_id=session)

    def produce(_cancel):
        yield DeliveryPayload(type='chunk', content='Partial', mission_id=mission.id)
        if cancel_mission:
            from app.execution.control import ExecutionCancelled

            raise ExecutionCancelled
        yield DeliveryPayload(type='done')

    response = delivery_stream(produce, session_id=session, credential=None, worker_name='fixture-delivery')
    first = json.loads((await anext(response.body_iterator))[6:])
    if cancel_mission:
        terminal = json.loads((await anext(response.body_iterator))[6:])
        assert terminal['type'] == 'error'
        assert terminal['delivery_id'] == first['delivery_id']
    await response.body_iterator.aclose()
    receipt, _ = delivery_receipts.read_or_ack(first['delivery_id'], session, mission.id)
    assert receipt['status'] == 'interrupted'
