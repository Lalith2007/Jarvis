"""Bounded, process-local voice observations. No audio, transcript or raw error logging."""

import json
import logging
import math
import os
import time
from collections import deque
from threading import Lock
from typing import Any

_logger = logging.getLogger("voice_trace")
_recent_traces: deque[dict[str, Any]] = deque(maxlen=100)
_lock = Lock()


def desktop_voice_trace(record: dict[str, Any]) -> None:
    # The owned desktop parent accepts only bounded, allowlisted fields and the admitted session.
    if os.getenv('JARVIS_DESKTOP_LOCAL_ONLY') == '1' and record.get('session_id'):
        wire = 'JARVIS_VOICE_TRACE ' + json.dumps(record, separators=(',', ':')) + '\n'
        try:
            if len(wire.encode()) <= 1024:
                os.write(1, wire.encode())
        except OSError:
            pass


class VoiceTrace:
    @staticmethod
    def log(
        stage: str,
        status: str = "success",
        latency_ms: float | None = None,
        mission_id: str = "",
        session_id: str = "",
        capability_id: str = "",
        next_stage: str = "",
        details: dict[str, Any] | None = None,
        error: Exception | None = None,
        delivery_id: str = "",
    ) -> None:
        # Legacy callers still pass details; neither details nor provider messages are retained.
        data = {"timestamp": time.time(), "stage": stage, "status": status}
        if latency_ms is not None and math.isfinite(latency_ms) and latency_ms >= 0:
            data["latency_ms"] = round(latency_ms, 2)
        if mission_id:
            data["mission_id"] = mission_id
        if delivery_id:
            data["delivery_id"] = delivery_id
        if next_stage:
            data["next_stage"] = next_stage
        if error is not None:
            data["error_type"] = type(error).__name__
        _logger.info("Voice stage=%s status=%s", stage, status)
        if session_id:
            record = {**data, "session_id": session_id}
            with _lock:
                _recent_traces.append(record)
            desktop_voice_trace(record)

    @staticmethod
    def for_session(session_id: str | None) -> list[dict[str, Any]]:
        if session_id is None:
            return []
        with _lock:
            return [trace.copy() for trace in _recent_traces if trace["session_id"] == session_id]
