from typing import Literal

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.api.session import ConversationScope
from app.api.streaming import delivery_stream
from app.config.settings import settings
from app.security.conversation import new_session

router = APIRouter(prefix="/system", tags=["system", "wake"])


@router.post("/wake")
async def wake_greeting(session_id: ConversationScope, client_type: Literal["desktop"] = "desktop"):
    """Stream a wake mission using the same owned session boundary as text chat."""
    if not settings.GREETING_ENABLED:
        return JSONResponse({"status": "disabled", "reason": "GREETING_ENABLED=false"})

    from app.agents.hermes.service import hermes

    credential = None
    if session_id is None:
        session_id, credential = new_session()
    # No microphone audio is parsed here while speaker identity is disabled.
    return delivery_stream(
        lambda cancel_event: hermes.handle_wake(
            session_id=session_id, client_type=client_type, cancel_event=cancel_event,
        ),
        session_id=session_id, credential=credential, worker_name="jarvis-wake-stream",
    )


@router.get("/wake/status")
def wake_status():
    """Installation settings only; another conversation's wake activity is private."""
    return {
        "greeting_enabled": settings.GREETING_ENABLED,
        "cooldown_seconds": settings.GREETING_COOLDOWN_SECONDS,
        "session_timeout_seconds": settings.SESSION_TIMEOUT_SECONDS,
        "client_type": "desktop",
    }
