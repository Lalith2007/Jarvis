import pytest
from starlette.websockets import WebSocketDisconnect

from app.mission.controller import mission_controller
from app.platform.publisher import EventPublisher
from app.security.conversation import SESSION_TOKEN_HEADER, new_session


def test_scoped_events_require_credentials_and_mission_ownership(authenticated_client):
    owner, secret = new_session()
    other, other_secret = new_session()
    mission, _ = mission_controller.create('Private synthetic mission', session_id=owner)
    path = f'/api/sessions/{owner}/events'
    foreign_path = f'/api/sessions/{other}/events/{mission.id}'
    for url, headers in [(path, {}), (path, {SESSION_TOKEN_HEADER: other_secret}),
                         (foreign_path, {SESSION_TOKEN_HEADER: other_secret})]:
        with pytest.raises(WebSocketDisconnect) as rejection, authenticated_client.websocket_connect(url, headers=headers):
            pytest.fail('Unauthorized subscription succeeded')
        assert rejection.value.code == 1008

    with pytest.raises(WebSocketDisconnect), authenticated_client.websocket_connect(path, headers={
        'Authorization': 'Bearer wrong', SESSION_TOKEN_HEADER: secret,
    }):
        pytest.fail('Missing API authentication')


def test_only_redacted_owner_and_mission_events_are_delivered(authenticated_client):
    owner, secret = new_session()
    other, _ = new_session()
    selected, _ = mission_controller.create('Private synthetic mission', session_id=owner)
    sibling, _ = mission_controller.create('Same conversation, other mission', session_id=owner)
    foreign, _ = mission_controller.create('Other conversation', session_id=other)
    headers = {SESSION_TOKEN_HEADER: secret}
    with authenticated_client.websocket_connect(f'/api/sessions/{owner}/events', headers=headers) as session, \
         authenticated_client.websocket_connect(f'/api/sessions/{owner}/events/{selected.id}', headers=headers) as single:
        for mission, session_id in [(foreign, other), (sibling, owner), (selected, owner)]:
            EventPublisher.publish(
                subsystem='mission', event_type='MissionCompleted', session_id=session_id, mission_id=mission.id,
                payload={'response': 'private synthetic content'}, metadata={'extra': 'private synthetic metadata'},
            )
        broad = session.receive_json()
        narrow = single.receive_json()
        assert broad['mission_id'] == sibling.id
        assert narrow['mission_id'] == selected.id
        assert narrow['session_id'] == owner
        assert narrow['event_type'] == 'MissionCompleted'
        for event in (broad, narrow):
            assert 'payload' not in event
            assert 'metadata' not in event
            assert 'private' not in str(event)
    assert authenticated_client.get('/api/diagnostics/system').json()['subsystems']['websockets']['connected_clients'] == 0


@pytest.mark.timeout(10)
def test_scoped_phase_events_follow_real_mission_work(authenticated_client, monkeypatch):
    from app.llm.orchestrator import llm_provider

    monkeypatch.setattr(llm_provider, 'chat', lambda **kwargs: 'Synthetic response')
    owner, secret = new_session()
    headers = {SESSION_TOKEN_HEADER: secret}
    with authenticated_client.websocket_connect(f'/api/sessions/{owner}/events', headers=headers) as socket:
        response = authenticated_client.post('/api/chat', json={
            'message': 'Hello', 'session_id': owner,
        }, headers=headers)
        assert response.status_code == 200
        assert response.json()['response'] == 'Synthetic response'
        events = []
        while not events or events[-1] != 'MissionCompleted':
            event = socket.receive_json()
            assert event['session_id'] == owner
            assert 'payload' not in event
            events.append(event['event_type'])
        assert events.index('MissionStarted') < events.index('planning') < events.index('executing') < events.index('node_started')


def test_mission_reads_and_default_diagnostics_hide_foreign_content(authenticated_client):
    owner, secret = new_session()
    other, other_secret = new_session()
    mission, _ = mission_controller.create('Private synthetic mission', session_id=owner)
    owner_headers = {'X-Jarvis-Session-Id': owner, SESSION_TOKEN_HEADER: secret}
    foreign_headers = {'X-Jarvis-Session-Id': other, SESSION_TOKEN_HEADER: other_secret}
    url = f'/api/mission/{mission.id}'
    assert authenticated_client.get(url).status_code == 404
    assert authenticated_client.get(url, headers=foreign_headers).status_code == 404
    assert authenticated_client.get(url, headers=owner_headers).json()['goal'] == mission.goal
    for route in ['/api/mission', '/api/dashboard', '/api/diagnostics/system']:
        assert mission.goal not in authenticated_client.get(route).text
