import json
import time
from threading import Event

from anyio import create_task_group
from fastapi import APIRouter, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool

from app.api.session import ConversationScope
from app.capabilities.core.arguments import ArgumentError
from app.execution.control import ExecutionCancelled
from app.security.capability_policy import voice_input_ready, voice_session_grant
from app.voice.contracts import MAX_AUDIO_BASE64
from app.voice.provider import omnivoice_provider

router = APIRouter(prefix='/voice', tags=['voice'])


@router.get('/status')
def voice_status(response: Response, session_id: ConversationScope):
    if session_id is None:
        raise HTTPException(404, 'Conversation not found')
    response.headers['Cache-Control'] = 'no-store'
    return {'input_approved': voice_input_ready(session_id)}


@router.post('/transcribe')
async def transcribe_audio(request: Request, response: Response, session_id: ConversationScope):
    try:
        voice_session_grant(session_id)
    except PermissionError:
        raise HTTPException(503, 'Transcription session not approved') from None
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_AUDIO_BASE64 + 256:
            raise HTTPException(413, 'Audio request too large')
        body.extend(chunk)
    try:
        payload = json.loads(body)
        if not isinstance(payload, dict) or set(payload) != {'audio_base64'}:
            raise ValueError
    except (ValueError, RecursionError):
        raise HTTPException(400, 'Invalid audio request') from None

    disconnected = Event()

    async def watch_disconnect():
        while (await request.receive())['type'] != 'http.disconnect':
            pass
        disconnected.set()

    start = time.monotonic()
    async with create_task_group() as tasks:
        tasks.start_soon(watch_disconnect)
        try:
            text = await run_in_threadpool(omnivoice_provider.transcribe, session_id, payload['audio_base64'], disconnected)
            failure = None
        except Exception as exc:
            failure = exc
        finally:
            tasks.cancel_scope.cancel()
    if isinstance(failure, ArgumentError):
        raise HTTPException(400, 'Invalid or unsupported audio') from None
    if isinstance(failure, PermissionError):
        raise HTTPException(503, 'Transcription session not approved') from None
    if isinstance(failure, TimeoutError):
        raise HTTPException(503, 'Transcription provider busy or timed out') from None
    if disconnected.is_set() or isinstance(failure, ExecutionCancelled):
        raise HTTPException(409, 'Transcription interrupted') from None
    if failure is not None:
        raise HTTPException(502, 'Transcription failed') from None
    elapsed = (time.monotonic() - start) * 1000
    response.headers['Cache-Control'] = 'no-store'
    return {'text': text, 'diagnostics': {'stt_latency_ms': elapsed, 'total_latency_ms': elapsed}}
