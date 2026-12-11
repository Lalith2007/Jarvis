import asyncio
import re
from threading import BoundedSemaphore, Event, Lock

from anyio import CancelScope
from fastapi import APIRouter, Response, WebSocket, WebSocketDisconnect

from app.mission.events import MissionEventType
from app.mission.service import mission_service
from app.platform.event_bus import event_bus
from app.platform.models import PlatformEvent
from app.platform.subscriber import EventSubscriber
from app.security.api_auth import api_token_status
from app.security.conversation import SESSION_TOKEN_HEADER, new_session, owns_session

router = APIRouter(prefix="/sessions", tags=["platform_ws"])
_MAX_CONNECTIONS = 32
_MAX_PENDING = 32
_MISSION_EVENTS = [event.value for event in MissionEventType] + [
    "MissionCreated", "MissionStarted", "MissionCompleted", "MissionFailed",
    "MissionPaused", "MissionResumed", "MissionCancelling", "MissionCancelled",
]
_LOCAL_ORIGIN = re.compile(r"https?://(?:localhost|127\.0\.0\.1)(?::\d+)?")


class ScopedConnections:
    def __init__(self) -> None:
        self._count = 0
        self._lock = Lock()

    @property
    def count(self) -> int:
        with self._lock:
            return self._count

    def reserve(self) -> bool:
        with self._lock:
            if self._count >= _MAX_CONNECTIONS:
                return False
            self._count += 1
            return True

    def release(self) -> None:
        with self._lock:
            self._count -= 1


scoped_connections = ScopedConnections()


@router.post("", status_code=201)
def create_session(response: Response) -> dict[str, str]:
    session_id, credential = new_session()
    response.headers[SESSION_TOKEN_HEADER] = credential
    response.headers["Cache-Control"] = "no-store"
    return {"session_id": session_id}


@router.websocket("/{session_id}/events")
@router.websocket("/{session_id}/events/{mission_id}")
async def platform_websocket_endpoint(websocket: WebSocket, session_id: str, mission_id: str | None = None) -> None:
    origin = websocket.headers.get("origin")
    if (
        api_token_status(websocket.headers) != 200
        or not owns_session(session_id, websocket.headers.get(SESSION_TOKEN_HEADER, ""))
        or (origin is not None and origin != "null" and not _LOCAL_ORIGIN.fullmatch(origin))
        or (mission_id is not None and not mission_service.get_owned(mission_id, session_id))
    ):
        await websocket.close(code=1008)
        return
    if not scoped_connections.reserve():
        await websocket.close(code=1013)
        return

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[dict[str, str | None] | None] = asyncio.Queue(maxsize=_MAX_PENDING + 1)
    slots = BoundedSemaphore(_MAX_PENDING)
    stop = Event()

    async def on_event(event: PlatformEvent) -> None:
        if stop.is_set() or not event.mission_id or not mission_service.get_owned(event.mission_id, session_id):
            return
        # EventBus runs off-loop. Reserve a slot *before* scheduling to bound the handoff too.
        if not slots.acquire(blocking=False):
            stop.set()
            loop.call_soon_threadsafe(queue.put_nowait, None)
            return
        loop.call_soon_threadsafe(queue.put_nowait, {
            "id": event.id, "timestamp": event.timestamp, "subsystem": "mission", "event_type": event.event_type,
            "mission_id": event.mission_id, "session_id": session_id,
        })

    async def write_events() -> int:
        while True:
            event = await queue.get()
            if event is None:
                return 1013
            try:
                await asyncio.wait_for(websocket.send_json(event), timeout=5)
            except TimeoutError:
                return 1013
            slots.release()

    subscriber = EventSubscriber(on_event, ["mission"], _MISSION_EVENTS, session_id=session_id, mission_id=mission_id)
    event_bus.subscribe(subscriber)
    tasks: list[asyncio.Task] = []
    close_code = None
    try:
        await websocket.accept()
        sender = asyncio.create_task(write_events())
        receiver = asyncio.create_task(websocket.receive())
        tasks = [sender, receiver]
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        if receiver in done:
            if receiver.result()["type"] != "websocket.disconnect":
                close_code = 1008  # Subscription scope cannot change over the socket.
        else:
            close_code = sender.result()
    except (OSError, WebSocketDisconnect):
        pass
    finally:
        stop.set()
        event_bus.unsubscribe(subscriber)
        scoped_connections.release()
        for task in tasks:
            task.cancel()
        with CancelScope(shield=True):
            await asyncio.gather(*tasks, return_exceptions=True)
    if close_code is not None:
        try:
            await websocket.close(code=close_code)
        except (OSError, WebSocketDisconnect):
            pass
