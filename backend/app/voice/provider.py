"""OmniVoice transport adapter. All provider operations use CapabilityManager."""

import ast
import base64
import hmac
import io
import json
import re
from threading import Lock
import time
import wave

from app.config.settings import settings
from app.execution.control import ExecutionControl
from app.mission.capabilities import capability_manager
from app.mission.graph import MissionNode, NodeType
from app.security.capability_policy import voice_session_grant
from app.utils.voice_trace import VoiceTrace


def _mcp_text(result: dict, limit: int) -> str:
    output = result['output']
    blocks = output['content']
    if output.get('isError') or len(blocks) != 1 or blocks[0].get('type') != 'text':
        raise ValueError
    text = blocks[0]['text']
    if not isinstance(text, str) or len(text) > limit:
        raise ValueError
    return text


def _studio_data(result: dict, limit: int):
    raw = _mcp_text(result, limit)
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        # Studio 0.3.9 returns str(r.json()) for discovery, health, and STT.
        return ast.literal_eval(raw)


def parse_transcript(result: dict) -> str:
    try:
        payload = _studio_data(result, 64_000)
        if not isinstance(payload, dict) or 'error' in payload:
            raise ValueError
        text = payload.get('text')
        if not isinstance(text, str) or len(text) > 12_000:
            raise ValueError
        return text
    except (KeyError, TypeError, AttributeError, ValueError, SyntaxError, RecursionError):
        raise ValueError('Invalid transcription provider response') from None


def parse_synthesis(result: dict, *, expected_binding: str | None = None) -> dict:
    try:
        payload = json.loads(_mcp_text(result, 12_000_000))
        if payload.get('format') != 'wav':
            raise ValueError
        if expected_binding is not None:
            actual = payload.get('binding')
            if (set(payload) != {'format', 'binding', 'wav_base64'} or not isinstance(actual, str)
                    or not re.fullmatch(r'[0-9a-f]{64}', actual) or not hmac.compare_digest(actual, expected_binding)):
                raise ValueError
        encoded = payload['wav_base64']
        audio = base64.b64decode(encoded, validate=True)
        with wave.open(io.BytesIO(audio), 'rb') as wav:
            frames = wav.getnframes()
            rate = wav.getframerate()
            if not 8000 <= rate <= 96000 or not 0 < frames / rate <= 120 or wav.getnchannels() not in (1, 2):
                raise ValueError
            pcm = wav.readframes(frames)
            silence = 128 if wav.getsampwidth() == 1 else 0
            if len(pcm) != frames * wav.getnchannels() * wav.getsampwidth() or all(value == silence for value in pcm):
                raise ValueError
            return {'wav_base64': encoded, 'duration_s': frames / rate}
    except (KeyError, TypeError, AttributeError, ValueError, EOFError, wave.Error, RecursionError):
        raise ValueError('Invalid synthesis provider response') from None


class OmniVoiceProvider:
    def __init__(self):
        # One active request for the local shared accelerator, fail fast if busy.
        self._worker = Lock()

    def _run(self, operation, session_id, args, *, mission_id=None, cancel_event=None,
             parse=lambda value: value, grant=None):
        if grant is None:
            grant = voice_session_grant(session_id)
        if not self._worker.acquire(blocking=False):
            raise TimeoutError('Voice provider busy')
        start = time.monotonic()
        capability = f'mcp.omnivoice.{operation}'
        try:
            control = ExecutionControl()
            control.disconnect = cancel_event
            if operation == 'generate_jarvis2_speech':
                VoiceTrace.log('CapabilityManager', 'started', session_id=session_id, mission_id=mission_id or '')
            result = capability_manager.execute(MissionNode(
                id=f'voice:{operation}', type=NodeType.TOOL, capability=capability,
                arguments=args, metadata={'session_id': session_id, 'mission_id': mission_id},
            ), control=control, deadline=start + 45, voice_grant=grant)
            if operation == 'generate_jarvis2_speech':
                VoiceTrace.log('CapabilityManager', 'success', session_id=session_id, mission_id=mission_id or '',
                               latency_ms=(time.monotonic() - start) * 1000)
            parsed = parse(result)
            control.checkpoint(start + 45)
            if voice_session_grant(session_id) is not grant:
                raise PermissionError('Voice session changed')
            self._trace(operation, 'success', session_id, mission_id, capability, start)
            return parsed
        except Exception as exc:
            self._trace(operation, 'failed', session_id, mission_id, capability, start, exc)
            raise
        finally:
            self._worker.release()

    @staticmethod
    def _trace(operation, status, session_id, mission_id, capability, start, error=None):
        stage = {'transcribe': 'Transcription', 'generate_speech': 'Synthesis',
                 'generate_jarvis2_speech': 'Synthesis'}.get(operation, 'Voice Readiness')
        VoiceTrace.log(stage, status=status, session_id=session_id, mission_id=mission_id or '',
                       capability_id=capability, latency_ms=(time.monotonic() - start) * 1000, error=error)

    def health(self, session_id):
        def parse(result):
            payload = _studio_data(result, 32_000)
            if not isinstance(payload, dict) or payload.get('status') != 'ok':
                raise ValueError('Voice provider is not healthy')
            return {'status': 'ok', 'device': payload.get('device') if payload.get('device') in ('mps', 'cpu', 'cuda') else None}
        return self._run('check_health', session_id, {}, parse=parse)

    def resolve_profile(self, session_id):
        label = settings.VOICE_PROFILE

        def parse(result):
            profiles = _studio_data(result, 128_000)
            if not isinstance(profiles, list) or len(profiles) > 256:
                raise ValueError('Invalid voice catalogue')
            matches = [p for p in profiles if isinstance(p, dict) and (p.get('name') == label or p.get('id') == label)]
            if len(matches) != 1 or not isinstance(matches[0].get('id'), str):
                raise ValueError('Configured voice unavailable')
            return {'id': matches[0]['id'], 'name': matches[0].get('name'), 'kind': matches[0].get('kind')}
        return self._run('list_voices', session_id, {}, parse=parse)

    def transcribe(self, session_id, audio, cancel_event=None):
        # The Studio fast route auto-detects; don't invent an inference hint.
        return self._run('transcribe', session_id, {'audio_base64': audio},
                         cancel_event=cancel_event, parse=parse_transcript)

    def synthesize(self, session_id, mission_id, text, cancel_event=None):
        grant = voice_session_grant(session_id)
        if grant.profile_id is None:
            raise PermissionError('Synthesis not approved')
        args = {'text': text, 'profile_id': grant.profile_id}
        if grant.binding is not None:
            args['binding'] = grant.binding.digest
            if grant.lease is not None:
                args['lease'] = grant.lease.id
            return self._run('generate_jarvis2_speech', session_id, args, mission_id=mission_id,
                             cancel_event=cancel_event, grant=grant,
                             parse=lambda result: parse_synthesis(result, expected_binding=grant.binding.digest))
        return self._run('generate_speech', session_id, args, mission_id=mission_id,
                         cancel_event=cancel_event, grant=grant, parse=parse_synthesis)


omnivoice_provider = OmniVoiceProvider()
