from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.mcp.models import MCPServerConfig
from app.mission.capabilities import capability_manager
from app.mission.graph import MissionNode, NodeType
from main import app


AUTH = {"Authorization": "Bearer fixture-token"}


def test_private_api_requires_configured_token(monkeypatch):
    client = TestClient(app)
    monkeypatch.delenv("JARVIS_API_TOKEN", raising=False)
    assert client.get("/api/mcp/servers", headers=AUTH).status_code == 503
    assert client.get("/api/system/health").json() == {
        "status": "ok", "service": "jarvis-backend", "protocol": 1,
    }
    monkeypatch.setenv("JARVIS_API_TOKEN", "fixture-token")
    assert client.get("/api/mcp/servers").status_code == 401
    assert client.get("/api/mcp/servers", headers=AUTH).status_code == 200


def test_global_event_stream_unavailable_even_with_token(monkeypatch):
    monkeypatch.setenv("JARVIS_API_TOKEN", "fixture-token")
    client = TestClient(app)
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws/platform", headers=AUTH):
            pytest.fail("Global events must not be subscribed without session isolation")


def test_speaker_routes_do_not_touch_profiles(monkeypatch):
    from app.speaker.identity import voice_identity_manager

    monkeypatch.setenv("JARVIS_API_TOKEN", "fixture-token")
    assert voice_identity_manager.is_ready is False
    assert voice_identity_manager._store is None
    client = TestClient(app, headers=AUTH)
    assert client.post("/api/speaker/enroll", json={
        "name": "Synthetic", "role": "owner", "audio_base64": "AA==",
    }).status_code == 503
    assert client.post("/api/speaker/recognize", json={"audio_base64": "AA=="}).status_code == 503
    assert client.get("/api/speaker/profiles").status_code == 503
    assert client.delete("/api/speaker/profiles/fixture").status_code == 503
    assert client.get("/api/diagnostics/speaker").json() == {"status": "disabled"}
    assert voice_identity_manager._store is None


def test_legacy_speaker_routes_stay_disabled_when_internal_manager_is_ready(monkeypatch):
    from app.speaker.identity import voice_identity_manager

    monkeypatch.setenv('JARVIS_API_TOKEN', 'fixture-token')
    monkeypatch.setattr(voice_identity_manager, '_store', object())
    client = TestClient(app, headers=AUTH)
    assert client.get('/api/speaker/profiles').status_code == 503
    assert client.post('/api/speaker/enroll', json={
        'name': 'Synthetic', 'role': 'owner', 'audio_base64': 'AA==',
    }).status_code == 503


def test_mcp_diagnostics_omit_config_and_raw_error(monkeypatch):
    from app.api.endpoints import diagnostics

    secret = "fixture-sensitive-value"
    config = MCPServerConfig(name="fixture-server", endpoint=f"https://example.invalid/{secret}",
                             command=secret, args=[secret], cwd=secret, env={"KEY": secret},
                             auth_token=secret, headers={"X-Key": secret})
    monkeypatch.setenv("JARVIS_API_TOKEN", "fixture-token")
    monkeypatch.setattr(diagnostics, "load_configs", lambda: [config])
    monkeypatch.setattr(diagnostics.system_telemetry, "snapshot", lambda **_: SimpleNamespace(model_dump=dict))
    client = TestClient(app, headers=AUTH)
    for stats in ({}, {config.name: {"config": config.model_dump(), "last_error": secret, "status": "error"}}):
        monkeypatch.setattr(diagnostics.mcp_manager, "list_all_stats", lambda: stats)
        response = client.get("/api/diagnostics/system")
        assert response.status_code == 200
        server, = response.json()["mcp_servers"]
        assert server["name"] == config.name
        assert {"config", "command", "endpoint"}.isdisjoint(server)
        assert secret not in response.text


def test_diagnostic_routes_do_not_collect_private_host_details(authenticated_client, monkeypatch):
    from app.system.service import system_telemetry

    def unexpected(*args):
        pytest.fail('Private host inventory must not be collected for HTTP diagnostics')

    for name in ('_disks', '_top_processes', '_docker_containers', '_services'):
        monkeypatch.setattr(system_telemetry, name, unexpected)
    for path in ('/api/system/snapshot', '/api/dashboard', '/api/diagnostics/system'):
        reply = authenticated_client.get(path)
        assert reply.status_code == 200
        body = reply.json()
        snapshot = body.get('system', body)
        assert snapshot['hostname'] == 'Local host'
        assert snapshot['storage']['path'] == 'local'
        assert snapshot['disks'] == snapshot['top_processes'] == snapshot['docker_containers'] == snapshot['services'] == []


def test_wake_stream_owns_session_and_never_reads_speaker_audio(authenticated_client, monkeypatch):
    import json
    from app.config.settings import settings
    from app.delivery.models import DeliveryPayload
    from app.security.conversation import SESSION_TOKEN_HEADER, owns_session
    from app.wake.controller import wake_controller

    calls = []

    def execute(**kwargs):
        calls.append(kwargs)
        yield DeliveryPayload(type='chunk', content='Wake fixture')
        yield DeliveryPayload(type='done')
        pytest.fail('Wake transport must stop after one terminal event')

    monkeypatch.setattr(settings, 'GREETING_ENABLED', True)
    monkeypatch.setattr(wake_controller, 'execute_wake', execute)
    path = '/api/system/wake'
    response = authenticated_client.post(path, json={'audio_base64': 'ignored fixture'})
    events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
    assert [event['type'] for event in events] == ['chunk', 'done']
    owner = events[-1]['session_id']
    assert calls[0]['session_id'] == owner
    assert 'speaker_audio' not in calls[0]
    assert owns_session(owner, response.headers[SESSION_TOKEN_HEADER])
    assert authenticated_client.post(path, headers={'X-Jarvis-Session-Id': owner}).status_code == 404
    assert len(calls) == 1


def test_voice_traces_are_owned_and_do_not_record_provider_content(authenticated_client):
    from app.security.conversation import new_session
    from app.utils.voice_trace import VoiceTrace

    owner, owner_token = new_session()
    other, other_token = new_session()
    owned = {'X-Jarvis-Session-Id': owner, 'X-Jarvis-Session-Token': owner_token}
    foreign = {'X-Jarvis-Session-Id': other, 'X-Jarvis-Session-Token': other_token}
    path = '/api/diagnostics/voice_trace'
    VoiceTrace.log('Transcription', status='failed', session_id=owner,
                   details={'raw': 'fixture-sensitive'}, error=ValueError('fixture-sensitive'))
    assert authenticated_client.get(path).json() == {'traces': []}
    assert authenticated_client.get(path, headers=foreign).json() == {'traces': []}
    trace, = authenticated_client.get(path, headers=owned).json()['traces']
    assert trace['stage'] == 'Transcription'
    assert 'fixture-sensitive' not in str(trace)
    assert authenticated_client.post(path, json={'stage': 'Audio Playback'}).status_code == 404
    assert authenticated_client.post(path, headers=owned, json={'stage': 'fixture-sensitive'}).status_code == 422
    assert authenticated_client.post(path, headers=owned, json={'stage': 'Audio Playback', 'status': 'started'}).status_code == 200
    assert len(authenticated_client.get(path, headers=owned).json()['traces']) == 2


@pytest.mark.parametrize("capability", ["computer.terminal", "mcp.fixture.tool", "executor.execute", "speaker.enroll"])
def test_mission_rejects_unapproved_tools_before_registry_lookup(monkeypatch, capability):
    from app.mission.capabilities import capability_registry

    def unexpected_lookup(_):
        pytest.fail("Permission check must precede lookup and initialization")

    monkeypatch.setattr(capability_registry, "get", unexpected_lookup)
    with pytest.raises(PermissionError):
        capability_manager.execute(MissionNode(id="fixture", type=NodeType.TOOL, capability=capability))


@pytest.mark.parametrize('capability_id', ['computer.terminal', 'registry.models'])
def test_lifecycle_denies_unapproved_or_substituted_implementation(monkeypatch, capability_id):
    from types import SimpleNamespace
    from app.capabilities.core.models import CapabilityContext
    from app.capabilities.executor import capability_lifecycle
    from app.platform.publisher import EventPublisher

    def unexpected(*args, **kwargs):
        pytest.fail('Denied lifecycle must not touch adapter hooks')

    impostor = SimpleNamespace(id=capability_id, enabled=True, initialize=unexpected,
                               cleanup=unexpected, validate=unexpected, execute=unexpected, health_check=unexpected,
                               manifest=SimpleNamespace(permissions=['read:models']))
    captured = []
    monkeypatch.setattr(EventPublisher, 'publish', lambda **event: captured.append(event))
    context = CapabilityContext(mission_id='fixture', graph_id='fixture', execution_id='fixture', node_id='fixture',
                                approved_resources=['*'], runtime_state={'approved': True, 'risk': 'read_only'})
    with pytest.raises(PermissionError):
        capability_lifecycle.execute(impostor, context)
    assert [event['event_type'] for event in captured] == ['CapabilityDenied']


def test_lifecycle_respects_revoked_registration(monkeypatch):
    from app.capabilities.core.models import CapabilityContext
    from app.capabilities.executor import capability_lifecycle
    from app.capabilities.registry import capability_registry

    cap = capability_registry.get('registry.models')
    monkeypatch.setattr(cap, 'enabled', False)
    monkeypatch.setattr(cap, 'initialize', lambda _: pytest.fail('Disabled capability initialized'))
    context = CapabilityContext(mission_id='fixture', graph_id='fixture', execution_id='fixture', node_id='fixture')
    with pytest.raises(PermissionError):
        capability_lifecycle.execute(cap, context)


def test_stt_cannot_bypass_capability_policy(authenticated_client, monkeypatch):
    from app.capabilities.registry import capability_registry

    calls = []

    def unexpected(*args, **kwargs):
        calls.append('execute')
        raise RuntimeError('Unapproved STT adapter was called')

    monkeypatch.setitem(capability_registry._capabilities, 'mcp.omnivoice.transcribe',
                        SimpleNamespace(execute=unexpected))
    response = authenticated_client.post('/api/voice/transcribe', json={'audio_base64': 'AA=='})
    assert calls == []
    assert response.status_code == 503
    assert 'AA==' not in response.text
