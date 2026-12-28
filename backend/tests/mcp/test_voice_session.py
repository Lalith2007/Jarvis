import base64
import io
import json
import wave
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from app.capabilities.registry import capability_registry
from app.mcp.capability import MCPToolCapability
from app.mcp.client import MCPClient
from app.mcp.manager import mcp_manager
from app.mcp.models import MCPConnectionStatus, MCPTool
from app.mcp.transport import MCPTransport, StdioMCPTransport
from app.mission.capabilities import capability_manager
from app.mission.controller import mission_controller
from app.mission.graph import MissionNode, NodeType
from app.mission.service import mission_service
from app.security.capability_policy import approve_voice_session, revoke_voice_session, voice_session_grant
from app.security.conversation import new_session, SESSION_TOKEN_HEADER
from app.voice.contracts import _CONTRACTS
from app.voice.provider import omnivoice_provider
from app.wake.session import wake_session_registry


def wav_data():
    out = io.BytesIO()
    with wave.open(out, 'wb') as wav:
        wav.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
        wav.writeframes(b'\x01\x00' * 100)
    return base64.b64encode(out.getvalue()).decode('ascii')


class VoiceTransport(MCPTransport):
    def __init__(self):
        super().__init__(endpoint='fixture')
        self.status = MCPConnectionStatus.READY
        self.calls = []
        self.block = None

    def send(self, data, **_):
        req = json.loads(data)
        call = req['params']
        self.calls.append(call)
        if self.block:
            self.block()
        results = {
            'check_health': {'status': 'ok', 'device': 'mps', 'secret': 'never serialize'},
            'list_voices': [{'id': 'test-profile', 'name': 'Fixture Voice', 'kind': 'design', 'ref_audio_path': 'private'}],
            'generate_speech': {'wav_base64': wav_data(), 'format': 'wav'},
            'generate_jarvis2_speech': {'wav_base64': wav_data(), 'format': 'wav',
                                        'binding': call['arguments'].get('binding')},
            'transcribe': {'text': 'Athena checked the mission.'},
        }
        return json.dumps({'id': req['id'], 'result': {'content': [
            {'type': 'text', 'text': json.dumps(results[call['name']])},
        ]}})


@pytest.fixture(params=['memory'])
def voice_adapter(monkeypatch, request):
    transport = VoiceTransport() if request.param == 'memory' else request.param
    client = MCPClient('omnivoice', 'fixture', transport=transport)
    monkeypatch.setitem(mcp_manager._clients, 'omnivoice', client)
    caps = []
    for op, (schema, _) in _CONTRACTS.items():
        if op == 'generate_jarvis2_speech' and request.node.callspec.params.get('leased'):
            from app.voice.contracts import _JARVIS2_LEASE_SCHEMA
            schema = _JARVIS2_LEASE_SCHEMA
        cap = MCPToolCapability('omnivoice', MCPTool(name=op, server='omnivoice', input_schema=schema), client=client)
        capability_registry.register(cap)
        caps.append(cap)
    try:
        yield client, transport
    finally:
        for cap in caps:
            capability_registry.unregister(cap.id)


def test_jarvis2_guarded_contract_does_not_grant_execution(voice_adapter):
    from pydantic import ValidationError

    from app.security.capability_policy import approve_read_only_mcp
    from app.voice.contracts import Jarvis2SynthesisInput, voice_contract

    cap = capability_registry.get('mcp.omnivoice.generate_jarvis2_speech')
    assert cap.argument_model is Jarvis2SynthesisInput
    schema = cap._tool.input_schema
    assert voice_contract('omnivoice', 'generate_jarvis2_speech', {**schema, 'required': ['text']}) is None
    args = {'text': 'Finished response.', 'profile_id': 'fixture-profile', 'binding': 'a' * 64}
    assert Jarvis2SynthesisInput(**args).language == 'en'
    for invalid in ({'binding': 'unbound'}, {'language': 'Auto'}, {'speed': 1.1}, {'instruct': 'change voice'}):
        with pytest.raises(ValidationError):
            Jarvis2SynthesisInput(**(args | invalid))
    owner, token = new_session()
    client, transport = voice_adapter
    mission, _ = mission_controller.create('Hello', session_id=owner)
    with pytest.raises(PermissionError):
        approve_read_only_mcp(cap, mission_id=mission.id, session_id=owner,
                              expected_schema=schema, inputs=args, seconds=60)
    approve_voice_session(session_id=owner, credential=token, client=client, profile_id='fixture-profile')
    try:
        with pytest.raises(PermissionError):
            capability_manager.execute(MissionNode(id='voice:jarvis2', type=NodeType.TOOL,
                capability=cap.id, arguments=args, metadata={'session_id': owner, 'mission_id': mission.id}),
                voice_grant=voice_session_grant(owner))
        assert not transport.calls
    finally:
        revoke_voice_session(owner, token)


@pytest.mark.parametrize('voice_adapter', [StdioMCPTransport('fixture')], indirect=True)
def test_desktop_voice_command_requires_owner_and_reviewed_local_provider(voice_adapter, authenticated_client):
    from app.voice.operator import VoiceCommand, apply_voice_command

    client, transport = voice_adapter
    transport.status = MCPConnectionStatus.READY
    owner, token = new_session()
    _, foreign_token = new_session()
    command = VoiceCommand(action='approve-input', session_id=owner, credential=token)
    headers = {'X-Jarvis-Session-Id': owner, SESSION_TOKEN_HEADER: token}
    assert authenticated_client.get('/api/voice/status', headers=headers).json() == {'input_approved': False}
    assert authenticated_client.get('/api/voice/status', headers={**headers, SESSION_TOKEN_HEADER: foreign_token}).status_code == 404
    assert authenticated_client.post('/api/voice/status', headers=headers, json=command.model_dump()).status_code == 405
    with pytest.raises(PermissionError, match='not owned'):
        apply_voice_command(command.model_copy(update={'credential': foreign_token}))
    with pytest.raises(PermissionError, match='reviewed|Reviewed'):
        apply_voice_command(command)
    client.server_identity = ('OmniVoice Studio', '1.27.2')
    transport.env = {'OMNIVOICE_API_URL': 'http://localhost:13900'}
    with pytest.raises(PermissionError, match='loopback'):
        apply_voice_command(command)
    transport.env['OMNIVOICE_API_URL'] = 'http://127.0.0.1:13900'
    with pytest.raises(PermissionError, match='reference identity'):
        approve_voice_session(session_id=owner, credential=token, client=client, profile_id='test-profile')
    try:
        apply_voice_command(command)
        status = authenticated_client.get('/api/voice/status', headers=headers)
        assert status.headers['Cache-Control'] == 'no-store'
        assert status.json() == {'input_approved': True}
        with pytest.raises(PermissionError, match='Synthesis not approved'):
            omnivoice_provider.synthesize(owner, 'unused', 'Never synthesize')
    finally:
        apply_voice_command(command.model_copy(update={'action': 'revoke'}))
    assert authenticated_client.get('/api/voice/status', headers=headers).json() == {'input_approved': False}


@pytest.mark.parametrize('voice_adapter', [StdioMCPTransport('/fixture/.venv/bin/python')], indirect=True)
@pytest.mark.parametrize('leased', [False, True])
def test_owner_pipe_guarded_voice_uses_final_runtime_text(voice_adapter, authenticated_client, monkeypatch, tmp_path, leased):
    import hashlib
    import os
    import stat
    from pathlib import Path
    from types import SimpleNamespace

    from app.llm import orchestrator
    from app.mcp.transport import stdio_config_digest
    from app.voice.operator import VoiceCommand, apply_voice_command

    root = tmp_path.resolve()
    root.chmod(0o700)
    socket = root / 'studio.sock'
    path = root / 'binding.json'
    checkpoint = root / 'c5fdb5ccb189668d56333f77ba2629f4cd7535f4'
    checkpoint.mkdir()
    manifest = json.dumps({'profile_id': 'fixture-profile', 'voice': 'Jarvis2', 'engine': 'omnivoice',
                           'reference_sha256': 'a' * 64, 'checkpoint': str(checkpoint), 'transcript': 'Fixture.'})
    path.write_text(manifest)
    path.chmod(0o400)
    lstat = Path.lstat
    socket_stat = SimpleNamespace(st_mode=stat.S_IFSOCK | 0o600, st_uid=os.geteuid(), st_dev=1, st_ino=2, st_ctime_ns=3)
    monkeypatch.setattr(Path, 'lstat', lambda p: socket_stat if p == socket else lstat(p))
    client, transport = voice_adapter
    client.server_identity = ('OmniVoice Studio', '1.27.2')
    transport.cwd = '/fixture'
    transport.env = {'OMNIVOICE_JARVIS_SOCKET': str(socket), 'OMNIVOICE_JARVIS_BINDING_FILE': str(path),
                     'OMNIVOICE_JARVIS_TOKEN': 'c' * 64, 'OMNIVOICE_MODEL': str(checkpoint)}
    transport.status = MCPConnectionStatus.READY
    wire = VoiceTransport()
    monkeypatch.setattr(transport, 'send', wire.send)
    pin = stdio_config_digest(transport.command, transport.args, transport.cwd, transport.env)
    monkeypatch.setenv('JARVIS2_MCP_SHA256', pin)
    digest = hashlib.sha256(manifest.encode()).hexdigest()
    monkeypatch.setenv('JARVIS2_MANIFEST_SHA256', digest)
    owner, token = new_session()
    command = VoiceCommand(action='approve-voice', session_id=owner, credential=token)
    with pytest.raises(PermissionError, match='provisioning unavailable'):
        apply_voice_command(command)  # Not the config that actually started the stdio child.
    transport.launch_digest = pin
    apply_voice_command(command)
    headers = {'X-Jarvis-Session-Id': owner, SESSION_TOKEN_HEADER: token}

    def stream(*, messages, **_):
        if messages[-1]['content'].startswith('# Wake Greeting\n'):
            yield '{"should_greet":true,"reason":"fixture","greeting_text":"Hello there.","priority":"normal"}'
        else:
            yield 'A finalized answer.'
    monkeypatch.setattr(orchestrator.llm_provider, 'stream', stream)
    try:
        wake = authenticated_client.post('/api/system/wake', headers=headers)
        greeting, spoken, done = [json.loads(line[6:]) for line in wake.text.splitlines() if line.startswith('data: ')]
        assert (greeting['content'], spoken['type'], done['type']) == ('Hello there.', 'voice', 'done')
        assert wire.calls[-1]['name'] == 'generate_jarvis2_speech'
        assert wire.calls[-1]['arguments']['text'] == greeting['content']
        ack_url = f"/api/mission/{spoken['mission_id']}/delivery/{spoken['delivery_id']}/ack"
        ack = authenticated_client.post(ack_url, headers=headers, json={'outcome': 'played'})
        assert ack.status_code == 200 and ack.json()['status'] == 'played'
        traces = authenticated_client.get('/api/diagnostics/voice_trace', headers=headers).json()['traces']
        stages = {(row['stage'], row['status']) for row in traces if row.get('mission_id') == spoken['mission_id']}
        assert {('Athena', 'success'), ('Runtime greeting', 'success'), ('Finalized response', 'success'),
                ('Protected Jarvis2', 'success'), ('Audio delivery', 'offered'),
                ('Playback acknowledgment', 'played')} <= stages
        response = authenticated_client.post('/api/chat/stream', headers=headers,
            json={'message': 'Hello', 'transport': 'voice', 'session_id': owner})
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
        assert [event['type'] for event in events] == ['chunk', 'voice', 'done']
        mission_id = events[1]['mission_id']
        assert wire.calls[-1]['name'] == 'generate_jarvis2_speech'
        args = {'text': 'A finalized answer.', 'profile_id': 'fixture-profile', 'binding': digest, 'language': 'en'}
        lease_id = wire.calls[-1]['arguments'].get('lease')
        if leased:
            from app.voice.lease import require_active_lease
            require_active_lease(root, lease_id, digest, (1, 2, 3))
            args['lease'] = lease_id
            assert lease_id not in response.text
            with pytest.raises(PermissionError):
                capability_manager.execute(MissionNode(id='voice:jarvis2', type=NodeType.TOOL,
                    capability='mcp.omnivoice.generate_jarvis2_speech', arguments=args | {'lease': '0' * 64},
                    metadata={'session_id': owner, 'mission_id': mission_id}), voice_grant=voice_session_grant(owner))
        assert wire.calls[-1]['arguments'] == args
        assert digest not in response.text
        count = len(wire.calls)
        with pytest.raises(PermissionError):
            omnivoice_provider.synthesize(owner, mission_id, 'Unapproved text.')
        socket_stat.st_ino = 3
        with pytest.raises(PermissionError, match='provisioning changed'):
            omnivoice_provider.synthesize(owner, mission_id, 'A finalized answer.')
        socket_stat.st_ino = 2
        path.chmod(0o600)
        with pytest.raises(PermissionError, match='provisioning changed'):
            omnivoice_provider.synthesize(owner, mission_id, 'A finalized answer.')
        path.chmod(0o400)
        assert len(wire.calls) == count
        wire.block = lambda: apply_voice_command(command.model_copy(update={'action': 'revoke'}))
        with pytest.raises(PermissionError):
            omnivoice_provider.synthesize(owner, mission_id, 'A finalized answer.')
        assert len(wire.calls) == count + 1
        if leased:
            with pytest.raises(PermissionError):
                require_active_lease(root, lease_id, digest, (1, 2, 3))
        with pytest.raises(PermissionError, match='not approved'):
            omnivoice_provider.synthesize(owner, mission_id, 'A finalized answer.')
    finally:
        revoke_voice_session(owner, token)


def test_voice_approval_is_scoped_reusable_and_checks_resource_per_call(voice_adapter, authenticated_client, monkeypatch):
    from app.config.settings import settings
    from app.llm import orchestrator

    monkeypatch.setattr(settings, 'VOICE_PROFILE', 'Fixture Voice')
    # Keep the provider fixture closeable, like the Runtime generator.
    def stream(**_):
        yield 'Fixture response.'
    monkeypatch.setattr(orchestrator.llm_provider, 'stream', stream)
    client, transport = voice_adapter
    owner, token = new_session()
    other, foreign_token = new_session()
    headers = {'X-Jarvis-Session-Id': owner, SESSION_TOKEN_HEADER: token}
    foreign = {'X-Jarvis-Session-Id': other, SESSION_TOKEN_HEADER: foreign_token}
    audio = {'audio_base64': wav_data()}
    assert authenticated_client.post('/api/voice/transcribe', headers=headers, json=audio).status_code == 503
    assert not transport.calls
    with pytest.raises(PermissionError):
        approve_voice_session(session_id=owner, credential=foreign_token, client=client)
    approve_voice_session(session_id=owner, credential=token, client=client, profile_id='test-profile')
    try:
        assert omnivoice_provider.health(owner) == {'status': 'ok', 'device': 'mps'}
        assert omnivoice_provider.resolve_profile(owner) == {'id': 'test-profile', 'name': 'Fixture Voice', 'kind': 'design'}
        assert 'test-profile' not in authenticated_client.get('/api/diagnostics/voice_profiles', headers=headers).text
        assert authenticated_client.post('/api/voice/transcribe', headers=foreign, json=audio).status_code == 503
        assert authenticated_client.post('/api/voice/transcribe', headers=headers, json={'audio_base64': 'AA=='}).status_code == 400
        for _ in range(2):
            assert authenticated_client.post('/api/voice/transcribe', headers=headers, json=audio).json()['text'] == 'Athena checked the mission.'
        oversized = b' ' * (3 * 1024 * 1024)
        assert authenticated_client.post('/api/voice/transcribe', headers=headers, content=oversized).status_code == 413
        assert [call['name'] for call in transport.calls].count('transcribe') == 2
        # A graph node cannot acquire the voice lease by copying a session ID.
        with pytest.raises(PermissionError):
            capability_manager.execute(MissionNode(id='planner', type=NodeType.TOOL,
                capability='mcp.omnivoice.transcribe', arguments=audio, metadata={'session_id': owner}))
        reply = authenticated_client.post('/api/chat/stream', headers=headers, json={
            'message': 'Hello', 'transport': 'voice', 'session_id': owner,
        })
        events = [json.loads(line[6:]) for line in reply.text.splitlines() if line.startswith('data: ')]
        assert [event['type'] for event in events] == ['chunk', 'voice', 'done'], events
        spoken = events[1]
        assert spoken['delivery_id'] and spoken['mission_id'] == events[0]['mission_id']
        assert transport.calls[-1]['arguments'] == {'text': 'Fixture response.', 'profile_id': 'test-profile', 'language': 'en'}
        with pytest.raises(PermissionError):
            omnivoice_provider.synthesize(owner, spoken['mission_id'], 'Different text')
        wrong_mission, _ = mission_controller.create('Foreign', session_id=other)
        mission_service.complete(wrong_mission, 'Fixture response.')
        with pytest.raises(PermissionError):
            omnivoice_provider.synthesize(owner, wrong_mission.id, 'Fixture response.')
        with monkeypatch.context() as patch:
            patch.setitem(mcp_manager._clients, 'omnivoice', object())
            assert authenticated_client.post('/api/voice/transcribe', headers=headers, json=audio).status_code == 503
    finally:
        assert revoke_voice_session(owner, token)


def test_wake_audio_receipt_precedes_governed_followup(voice_adapter, authenticated_client, monkeypatch):
    from app.llm import orchestrator

    generated = iter([
        '{"should_greet":true,"reason":"fixture","greeting_text":"Ready.","priority":"normal"}',
        'Athena is ready.',
        '{"should_greet":true,"reason":"fixture","greeting_text":"Ready again.","priority":"normal"}',
    ])

    def stream(**_):
        yield next(generated)

    monkeypatch.setattr(orchestrator.llm_provider, 'stream', stream)
    client, transport = voice_adapter
    owner, token = new_session()
    headers = {'X-Jarvis-Session-Id': owner, SESSION_TOKEN_HEADER: token}

    def events(path, **request):
        response = authenticated_client.post(path, headers=headers, **request)
        return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]

    approve_voice_session(session_id=owner, credential=token, client=client, profile_id='test-profile')
    try:
        wake = events('/api/system/wake')
        assert [event['type'] for event in wake] == ['chunk', 'voice', 'done']
        audio = wake[1]
        mission_id = audio['mission_id']
        manager = wake_session_registry.get_manager('desktop', owner)
        assert manager.active_session.greeting_count == 0
        receipt_url = f"/api/mission/{mission_id}/delivery/{audio['delivery_id']}/ack"
        ack = authenticated_client.post(receipt_url, headers=headers, json={'outcome': 'played'})
        assert ack.status_code == 200 and ack.json()['status'] == 'played'
        assert manager.active_session.greeting_count == 1
        transcript = authenticated_client.post('/api/voice/transcribe', headers=headers, json={'audio_base64': wav_data()}).json()['text']
        chat = events('/api/chat/stream', json={'message': transcript, 'transport': 'voice', 'session_id': owner})
        assert [event['type'] for event in chat] == ['chunk', 'voice', 'done']
        assert chat[1]['mission_id'] != mission_id
        assert [call['name'] for call in transport.calls] == ['generate_speech', 'transcribe', 'generate_speech']
    finally:
        assert revoke_voice_session(owner, token)

    failed = events('/api/system/wake')
    assert [event['type'] for event in failed] == ['chunk', 'audio_unavailable', 'done']
    assert failed[0]['content'] == 'Ready again.'
    fallback_id = failed[1]['mission_id']
    reflection = authenticated_client.get(f'/api/mission/{fallback_id}/reflection', headers=headers).json()
    assert any(item['status'] == 'failed' and item['kind'] == 'audio' for item in reflection['delivery_outcomes'])
    assert manager.active_session.greeting_count == 1
    assert len(transport.calls) == 3


def test_revocation_discards_in_flight_audio_result(voice_adapter):
    client, transport = voice_adapter
    owner, token = new_session()
    started, release = Event(), Event()

    def block():
        started.set()
        assert release.wait(4)
    transport.block = block
    approve_voice_session(session_id=owner, credential=token, client=client)
    with ThreadPoolExecutor(1) as pool:
        pending = pool.submit(omnivoice_provider.transcribe, owner, wav_data())
        try:
            assert started.wait(3)
            with pytest.raises(TimeoutError):
                omnivoice_provider.health(owner)
            assert revoke_voice_session(owner, token)
        finally:
            release.set()
        with pytest.raises(PermissionError):
            pending.result(4)
    assert len(transport.calls) == 1
