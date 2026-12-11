from fastapi import APIRouter, Response

from app.agents.hermes.service import hermes
from app.api.streaming import delivery_stream
from app.models.chat import ChatRequest, ChatResponse
from app.security.conversation import SESSION_TOKEN_HEADER
from app.api.session import SessionCredential, open_or_resume_session
from app.system.routes import router as system_router
from app.api.endpoints.missions import router as missions_router
from app.api.endpoints.runtime import router as runtime_router
from app.api.endpoints.capabilities import router as capabilities_router
from app.api.endpoints.mcp import router as mcp_router
from app.api.endpoints.intelligence import router as intelligence_router
from app.api.endpoints.dashboard import router as dashboard_router
from app.api.endpoints.delivery import router as delivery_router
from app.api.endpoints.diagnostics import router as diagnostics_router
from app.api.endpoints.voice import router as voice_router
from app.api.endpoints.wake import router as wake_router
from app.api.endpoints.speaker import router as speaker_router
from app.api.endpoints.platform_ws import router as platform_ws_router

router = APIRouter()
api_router = APIRouter(prefix="/api")

api_router.include_router(system_router)
api_router.include_router(missions_router)
api_router.include_router(runtime_router)
api_router.include_router(capabilities_router)
api_router.include_router(mcp_router)
api_router.include_router(intelligence_router)
api_router.include_router(dashboard_router)
api_router.include_router(delivery_router)
api_router.include_router(diagnostics_router)
api_router.include_router(voice_router)
api_router.include_router(wake_router)
api_router.include_router(speaker_router)
api_router.include_router(platform_ws_router)


@api_router.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest, response: Response, session_credential: SessionCredential = ""):
    """
    Blocking chat endpoint — preserved for backward compatibility.

    Returns the full response after the mission pipeline completes.
    Returns the public session ID and a separate credential header for continuation.
    """
    session_id, credential = open_or_resume_session(request.session_id, session_credential)
    text, _ = hermes.chat(request.message, session_id=session_id)
    response.headers[SESSION_TOKEN_HEADER] = credential
    response.headers["Cache-Control"] = "no-store"
    return ChatResponse(response=text, session_id=session_id)


@api_router.post("/chat/stream")
async def chat_stream(body: ChatRequest, session_credential: SessionCredential = ""):
    """
    Streaming chat endpoint.

    Returns text/event-stream (Server-Sent Events).
    Each event carries a JSON payload:

        data: {"type": "chunk", "content": "<token>"}
        data: {"type": "done", "session_id": "<id>"}
        data: {"type": "error", "content": "<message>"}

    The frontend should use EventSource or fetch with a ReadableStream.
    """
    session_id, credential = open_or_resume_session(body.session_id, session_credential)
    return delivery_stream(
        lambda cancel_event: hermes.chat_stream(
            body.message, session_id=session_id, cancel_event=cancel_event,
            transport=body.transport, interrupted_context=body.interrupted_context,
        ),
        session_id=session_id, credential=credential, worker_name="jarvis-chat-stream",
    )


router.include_router(api_router)
# The old global event feed remains unmounted; use the scoped session route.
