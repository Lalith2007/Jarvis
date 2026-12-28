from datetime import datetime
from typing import Any

from app.config.settings import settings
from app.wake.session import wake_session_manager, WakeSessionManager


def build_wake_context(
    session_manager: WakeSessionManager | None = None,
    speaker_audio: bytes | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """
    Gathers system context for Athena to decide whether and how to greet.

    This context is injected into the wake greeting prompt so the LLM
    can make an informed, contextual decision. No greeting logic lives
    here — only data collection.
    """
    mgr = session_manager or wake_session_manager
    now = datetime.now()
    session = mgr.active_session

    elapsed_since_greeting = mgr.seconds_since_last_greeting
    within_cooldown = mgr.within_cooldown
    first_interaction = mgr.is_first_interaction

    # A sample alone is not a verified, live, same-utterance wake. Never
    # carry a profile name, biometric score or owner's workload into generation.
    role = _guest_role(speaker_audio)
    system_health = _get_system_health()

    return {
        "current_time": now.strftime("%Y-%m-%d %H:%M:%S"),
        "time_of_day": _classify_time_of_day(now.hour),
        "hour": now.hour,
        "day_of_week": now.strftime("%A"),
        "first_interaction_of_day": first_interaction,
        "seconds_since_last_greeting": (
            round(elapsed_since_greeting) if elapsed_since_greeting is not None else None
        ),
        "within_cooldown_window": within_cooldown,
        "cooldown_seconds": settings.GREETING_COOLDOWN_SECONDS,
        "session_active": session is not None,
        "session_greeting_count": session.greeting_count if session else 0,
        "active_background_missions": 0,
        "system_health": system_health,
        "speaker_role": role,
    }


def _classify_time_of_day(hour: int) -> str:
    if hour < 6:
        return "late_night"
    if hour < 12:
        return "morning"
    if hour < 17:
        return "afternoon"
    if hour < 21:
        return "evening"
    return "night"


def _get_system_health() -> str:
    try:
        from app.system.service import system_telemetry
        snapshot = system_telemetry.snapshot()
        return getattr(snapshot, "status", "healthy")
    except Exception:
        return "healthy"


def _guest_role(audio: bytes | None) -> str:
    if not audio:
        return 'unknown'
    try:
        from app.speaker import voice_identity_manager
        from app.speaker.models import SpeakerRole
        if voice_identity_manager.is_ready and voice_identity_manager.recognize(audio).role is SpeakerRole.GUEST:
            return 'guest'
    except Exception:
        return 'unknown'
    return 'unknown'
