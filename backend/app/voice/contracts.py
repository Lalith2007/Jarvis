"""Reviewed OmniVoice Studio 0.3.9 MCP input contracts and local limits."""

import base64
import binascii
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

MAX_AUDIO_BYTES = 2 * 1024 * 1024
MAX_AUDIO_BASE64 = ((MAX_AUDIO_BYTES + 2) // 3) * 4
MAX_SPEECH_TEXT = 1800
ProfileId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,128}$")]


class VoiceInput(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class TranscribeInput(VoiceInput):
    audio_base64: str = Field(min_length=1, max_length=MAX_AUDIO_BASE64, repr=False)
    language: Literal["en"] | None = None

    @field_validator("audio_base64")
    @classmethod
    def validate_audio(cls, value: str) -> str:
        try:
            audio = base64.b64decode(value, validate=True)
        except (ValueError, binascii.Error):
            raise ValueError("Invalid audio encoding") from None
        wav = len(audio) >= 44 and audio.startswith(b"RIFF") and audio[8:12] == b"WAVE"
        webm = len(audio) >= 32 and audio.startswith(b"\x1a\x45\xdf\xa3")
        if len(audio) > MAX_AUDIO_BYTES or not (wav or webm):
            raise ValueError("Expected bounded WAV or WebM audio")
        return value


class SynthesisInput(VoiceInput):
    text: str = Field(min_length=1, max_length=MAX_SPEECH_TEXT, repr=False)
    profile_id: ProfileId
    language: Literal["en"] = "en"


BindingDigest = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class Jarvis2SynthesisInput(SynthesisInput):
    binding: BindingDigest = Field(repr=False)


class Jarvis2LeasedSynthesisInput(Jarvis2SynthesisInput):
    lease: BindingDigest = Field(repr=False)


_STRING = {"type": "string"}
_OPTIONAL_STRING = {"anyOf": [_STRING, {"type": "null"}], "default": None}
_STT_SCHEMA = {"type": "object", "required": ["audio_base64"], "properties": {
    "audio_base64": _STRING, "language": _OPTIONAL_STRING,
}}
_TTS_SCHEMA = {"type": "object", "required": ["text"], "properties": {
    "text": _STRING, "profile_id": _OPTIONAL_STRING, "instruct": _OPTIONAL_STRING,
    "language": {"type": "string", "default": "Auto"},
    "speed": {"type": "number", "default": 1.0}, "steps": {"type": "integer", "default": 16},
}}
_JARVIS2_SCHEMA = {"type": "object", "required": ["text", "profile_id", "binding"], "properties": {
    "text": _STRING, "profile_id": _STRING, "binding": _STRING,
    "language": {"type": "string", "default": "en"},
}}
_JARVIS2_LEASE_SCHEMA = {
    **_JARVIS2_SCHEMA, 'required': ['text', 'profile_id', 'binding', 'lease'],
    'properties': {**_JARVIS2_SCHEMA['properties'], 'lease': _STRING},
}
_CONTRACTS = {
    "check_health": ({"type": "object", "properties": {}}, VoiceInput),
    "list_voices": ({"type": "object", "properties": {}}, VoiceInput),
    "transcribe": (_STT_SCHEMA, TranscribeInput),
    "generate_speech": (_TTS_SCHEMA, SynthesisInput),
    "generate_jarvis2_speech": (_JARVIS2_SCHEMA, Jarvis2SynthesisInput),
}


def voice_contract(server: str, operation: str, schema: dict) -> type[VoiceInput] | None:
    # Ignore only display labels at the schema and field levels, never constraints.
    if server != "omnivoice" or operation not in _CONTRACTS:
        return None
    props = schema.get("properties")
    if not isinstance(props, dict) or not all(isinstance(spec, dict) for spec in props.values()):
        return None
    contract = {k: v for k, v in schema.items() if k not in ("title", "description", "properties")}
    contract["properties"] = {
        name: {k: v for k, v in spec.items() if k not in ("title", "description")}
        for name, spec in props.items()
    }
    if operation == 'generate_jarvis2_speech' and contract == _JARVIS2_LEASE_SCHEMA:
        return Jarvis2LeasedSynthesisInput
    expected, inputs = _CONTRACTS[operation]
    return inputs if contract == expected else None
