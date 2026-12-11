from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field


class SpeakerRole(str, Enum):
    OWNER = "owner"
    GUEST = "guest"
    UNKNOWN = "unknown"


class SpeakerProfile(BaseModel):
    id: str
    name: str
    role: SpeakerRole
    embedding: list[float] = Field(default_factory=list)
    enrolled_at: datetime
    confidence_threshold: float = 0.75
    metadata: dict = Field(default_factory=dict)


class RecognitionResult(BaseModel):
    speaker_id: Optional[str] = None
    speaker_name: Optional[str] = None
    role: SpeakerRole = SpeakerRole.UNKNOWN
    confidence: float = 0.0
    enrollment_status: str = "not_enrolled"
    embedding_id: Optional[str] = None
    latency_ms: float = 0.0
    timestamp: datetime = Field(default_factory=datetime.now)
    provider_metadata: dict = Field(default_factory=dict)


class EnrollmentRequest(BaseModel):
    name: str
    role: SpeakerRole = SpeakerRole.GUEST
    audio_base64: str
    confidence_threshold: float = 0.75
