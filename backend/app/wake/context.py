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

    active_missions = _get_active_mission_count(session_id)
    system_health = _get_system_health()
    speaker = _get_speaker_identity(speaker_audio)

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
        "active_background_missions": active_missions,
        "system_health": system_health,
        "speaker_identity": speaker["identity"],
        "speaker_confidence": speaker["confidence"],
        "speaker_role": speaker["role"],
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


def _get_active_mission_count(session_id: str | None) -> int:
    if session_id is None:
        return 0
    from app.mission.service import mission_service

    return sum(m.metadata.get("is_background", False) and m.status.value in
               ("executing", "queued", "analyzing", "planning") for m in mission_service.for_session(session_id))


def _get_system_health() -> str:
    try:
        from app.system.service import system_telemetry
        snapshot = system_telemetry.snapshot()
        return getattr(snapshot, "status", "healthy")
    except Exception:
        return "healthy"


def _get_speaker_identity(audio: bytes | None) -> dict[str, Any]:
    if not audio:
        return {"identity": "unknown", "confidence": 0.0, "role": "unknown"}
    try:
        from app.speaker import voice_identity_manager
        if not voice_identity_manager.is_ready:
            return {"identity": "unknown", "confidence": 0.0, "role": "unknown"}
        result = voice_identity_manager.recognize(audio)
        name = result.speaker_name or result.speaker_id or "unknown"
        return {
            "identity": name,
            "confidence": round(result.confidence, 3),
            "role": result.role.value,
        }
    except Exception:
        return {"identity": "unknown", "confidence": 0.0, "role": "unknown"}
