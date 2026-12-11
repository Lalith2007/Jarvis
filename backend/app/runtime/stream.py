import uuid
from collections.abc import Callable, Generator
from contextlib import contextmanager
from threading import Lock
from typing import Literal

from pydantic import BaseModel

from app.execution.control import ExecutionCancelled, ExecutionControl


class StreamResult(BaseModel):
    """A serializable reference to a stream managed by Runtime."""

    stream_id: str
    is_stream: bool = True


StreamOutcome = Literal["completed", "failed", "cancelled"]
StreamFinalizer = Callable[[StreamOutcome, str], None]


class StreamRegistry:
    """Single-consumer Runtime streams. The delivery worker drives the provider."""

    def __init__(self):
        self._streams: dict[str, tuple[Generator[str, None, None], StreamFinalizer | None, ExecutionControl | None, float | None]] = {}
        self._lock = Lock()

    def create_stream(self, chunks: Generator[str, None, None], *, deadline: float | None = None) -> StreamResult:
        stream_id = str(uuid.uuid4())
        with self._lock:
            self._streams[stream_id] = (chunks, None, None, deadline)
        return StreamResult(stream_id=stream_id)

    def bind(self, stream_id: str, finalize: StreamFinalizer, *, control: ExecutionControl | None = None) -> None:
        with self._lock:
            chunks, _, _, deadline = self._streams[stream_id]
            self._streams[stream_id] = (chunks, finalize, control, deadline)

    def discard(self, stream_id: str) -> None:
        with self._lock:
            entry = self._streams.pop(stream_id, None)
        if entry is None:
            return
        chunks, finalize, _, _ = entry
        try:
            chunks.close()
        finally:
            if finalize:
                finalize("cancelled", "")

    @contextmanager
    def consume(self, stream_id: str):
        with self._lock:
            entry = self._streams.pop(stream_id, None)
        if entry is None:
            yield None
            return

        chunks, finalize, control, deadline = entry
        control = control or ExecutionControl()
        outcome: StreamOutcome = "cancelled"
        parts: list[str] = []

        def tracked_chunks():
            nonlocal outcome
            while True:
                with control.operation(deadline):
                    try:
                        chunk = next(chunks)
                    except StopIteration:
                        control.checkpoint(deadline, wait_for_resume=False)
                        outcome = "completed"
                        return
                    control.checkpoint(deadline)
                parts.append(chunk)
                yield chunk

        tracked = tracked_chunks()
        try:
            yield tracked
        except ExecutionCancelled:
            outcome = "cancelled"
            raise
        except Exception:
            outcome = "failed"
            raise
        finally:
            try:
                tracked.close()
                with control.operation(cleanup=True):
                    chunks.close()
            finally:
                if finalize:
                    finalize(outcome, "".join(parts) if outcome == "completed" else "")


stream_registry = StreamRegistry()
