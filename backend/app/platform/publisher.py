from typing import Any, Dict, Optional
from app.platform.models import PlatformEvent
from app.platform.event_bus import event_bus
from app.utils.voice_trace import desktop_voice_trace

_VOICE_LIFECYCLE = {
    'MissionCreated': 'started', 'MissionStarted': 'started', 'MissionCompleted': 'completed',
    'MissionFailed': 'failed', 'MissionCancelled': 'cancelled',
}

class EventPublisher:
    """
    Helper interface for subsystems to easily construct and publish events.
    """
    @staticmethod
    def publish(
        subsystem: str,
        event_type: str,
        mission_id: Optional[str] = None,
        session_id: Optional[str] = None,
        execution_id: Optional[str] = None,
        status: str = "success",
        severity: str = "info",
        duration_ms: int = 0,
        payload: Optional[Dict[str, Any]] = None,
        metadata: Optional[Dict[str, Any]] = None
    ) -> None:
        event = PlatformEvent(
            subsystem=subsystem,
            event_type=event_type,
            mission_id=mission_id,
            session_id=session_id,
            execution_id=execution_id,
            status=status,
            severity=severity,
            duration_ms=duration_ms,
            payload=payload or {},
            metadata=metadata or {}
        )
        event_bus.publish(event)
        if session_id and event_type in _VOICE_LIFECYCLE:
            desktop_voice_trace({'session_id': session_id, 'mission_id': mission_id, 'stage': event_type,
                                 'status': _VOICE_LIFECYCLE[event_type], 'latency_ms': duration_ms})
