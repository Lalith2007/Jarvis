import base64
import io
import json
import wave

import pytest

from app.voice.provider import parse_synthesis, parse_transcript


def mcp_result(text, *, is_error=False):
    return {"output": {"content": [{"type": "text", "text": text}], "isError": is_error}}


@pytest.mark.parametrize("wire", [
    '{"text":"Open Athena and OmniVoice.","language":"en"}',
    "{'text': 'Open Athena and OmniVoice.', 'language': 'en', 'refined_text': None}",
])
def test_transcript_preserves_provider_text(wire):
    assert parse_transcript(mcp_result(wire)) == "Open Athena and OmniVoice."


@pytest.mark.parametrize("result", [
    mcp_result('{"text":"not success"}', is_error=True),
    mcp_result('{"error":"provider detail"}'),
    mcp_result("{'text': object()}"),
    mcp_result('{"text": 4}'),
    mcp_result("[]"),
    mcp_result(" " * 64001),
    {"output": {"content": []}},
])
def test_invalid_transcript_is_not_returned_as_speech(result):
    with pytest.raises(ValueError, match="^Invalid transcription provider response$"):
        parse_transcript(result)


@pytest.fixture
def bound_wav_payload():
    buffer = io.BytesIO()
    with wave.open(buffer, 'wb') as wav:
        wav.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
        wav.writeframes(b'\x01\x00' * 160)
    return {'format': 'wav', 'wav_base64': base64.b64encode(buffer.getvalue()).decode(), 'binding': 'a' * 64}


def test_bound_synthesis_strips_digest_from_delivery(bound_wav_payload):
    result = parse_synthesis(mcp_result(json.dumps(bound_wav_payload)), expected_binding='a' * 64)
    assert result == {'wav_base64': bound_wav_payload['wav_base64'], 'duration_s': 0.01}


@pytest.mark.parametrize('override,expected', [
    ({}, 'b' * 64), ({'binding': None}, 'a' * 64), ({'binding': 'z' * 64}, 'z' * 64),
    ({'binding': 'é' * 64}, 'a' * 64), ({'profile': 'unverified'}, 'a' * 64),
])
def test_bound_synthesis_rejects_invalid_provider_envelope(bound_wav_payload, override, expected):
    payload = bound_wav_payload | override
    if payload['binding'] is None:
        del payload['binding']
    with pytest.raises(ValueError, match='^Invalid synthesis provider response$'):
        parse_synthesis(mcp_result(json.dumps(payload)), expected_binding=expected)
