"""Speaker Recognition subsystem — provider-abstracted voice identity."""

from app.speaker.identity import voice_identity_manager
from app.speaker.models import (
    EnrollmentRequest,
    RecognitionResult,
    SpeakerProfile,
    SpeakerRole,
)

__all__ = [
    "voice_identity_manager",
    "EnrollmentRequest",
    "RecognitionResult",
    "SpeakerProfile",
    "SpeakerRole",
]
