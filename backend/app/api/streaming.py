"""Bounded SSE handoff shared by text chat and wake transports."""

import asyncio
import logging
import threading
from collections.abc import Callable, Generator
from concurrent.futures import TimeoutError as FutureTimeout
from contextlib import closing

from fastapi.responses import StreamingResponse
from starlette.types import Send

from app.delivery.models import DeliveryPayload
from app.delivery.receipts import delivery_receipts
from app.execution.control import ExecutionCancelled
from app.utils.voice_trace import VoiceTrace

logger = logging.getLogger(__name__)
_QUEUE_SIZE = 16


class DeliveryStreamingResponse(StreamingResponse):
    async def stream_response(self, send: Send) -> None:
        try:
            await super().stream_response(send)
        finally:
            # ASGI can interrupt send while the generator is suspended at yield.
            await self.body_iterator.aclose()


def delivery_stream(
    produce: Callable[[threading.Event], Generator[DeliveryPayload, None, None]], *,
    session_id: str,
    credential: str | None,
    worker_name: str,
) -> StreamingResponse:
    cancel_event = threading.Event()

    async def generate():
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[DeliveryPayload] = asyncio.Queue(maxsize=_QUEUE_SIZE)

        def enqueue(payload: DeliveryPayload) -> bool:
            if cancel_event.is_set():
                return False
            put = queue.put(payload)
            try:
                future = asyncio.run_coroutine_threadsafe(put, loop)
            except RuntimeError:
                put.close()
                return False
            try:
                while not cancel_event.is_set():
                    try:
                        future.result(timeout=0.1)
                        return True
                    except FutureTimeout:
                        continue
                return False
            finally:
                future.cancel()

        def run() -> None:
            try:
                with closing(produce(cancel_event)) as stream:
                    while not cancel_event.is_set():
                        payload = next(stream, None)
                        if payload is None:
                            break
                        if payload.type in ("done", "skip", "error"):
                            payload.session_id = session_id
                        if not enqueue(payload) or payload.type in ("error", "done", "skip"):
                            return
                enqueue(DeliveryPayload(type="done", session_id=session_id))
            except ExecutionCancelled:
                enqueue(DeliveryPayload(type="error", content="Mission cancelled", interrupted=True))
            except Exception as exc:
                logger.warning("Delivery stream failed (%s)", type(exc).__name__)
                enqueue(DeliveryPayload(type="error", content="Generation failed"))

        text_receipt = None
        sending_receipt = None
        terminal = False
        mission_id = ''
        threading.Thread(target=run, name=worker_name, daemon=True).start()
        try:
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=1)
                except TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                mission_id = item.mission_id or mission_id
                if item.type == "chunk" and item.mission_id and text_receipt is None:
                    text_receipt = delivery_receipts.open(item.mission_id, session_id, "text")
                    if text_receipt is not None:
                        item.delivery_id = text_receipt.id
                elif item.type == "audio_unavailable" and item.mission_id:
                    receipt = delivery_receipts.open(item.mission_id, session_id, "audio")
                    if receipt is not None:
                        delivery_receipts.settle_transport(receipt, "failed")
                        item.delivery_id = receipt.id
                    item.session_id = session_id
                elif item.type == "voice" and item.mission_id:
                    sending_receipt = delivery_receipts.open(item.mission_id, session_id, "audio")
                    if sending_receipt is not None and delivery_receipts.offer(sending_receipt):
                        item.delivery_id = sending_receipt.id
                        item.session_id = session_id
                        VoiceTrace.log('Audio delivery', 'offered', session_id=session_id,
                                       mission_id=item.mission_id, delivery_id=sending_receipt.id)
                    else:
                        # Never play audio that cannot be tracked and acknowledged.
                        VoiceTrace.log('Audio delivery', 'rejected', session_id=session_id, mission_id=item.mission_id)
                        item = DeliveryPayload(type="audio_unavailable", mission_id=item.mission_id, session_id=session_id)
                elif item.type == "done" and text_receipt is not None:
                    if delivery_receipts.offer(text_receipt):
                        item.delivery_id = text_receipt.id
                        item.mission_id = text_receipt.mission_id
                        sending_receipt = text_receipt
                elif item.type == "error" and text_receipt is not None:
                    delivery_receipts.settle_transport(text_receipt, "interrupted" if item.interrupted else "failed")
                    item.delivery_id = text_receipt.id
                    item.mission_id = text_receipt.mission_id
                yield f"data: {item.model_dump_json(exclude_none=True)}\n\n"
                sending_receipt = None
                if item.type in ("error", "done", "skip"):
                    terminal = True
                    if item.type != "done" and text_receipt is not None:
                        delivery_receipts.settle_transport(text_receipt, "interrupted")
                    return
        finally:
            cancel_event.set()
            if not terminal and (mission_id or worker_name == 'jarvis-wake-stream'):
                VoiceTrace.log('Audio stream', 'cancelled', session_id=session_id, mission_id=mission_id)
            if sending_receipt is not None:
                delivery_receipts.settle_transport(sending_receipt, "interrupted")
            if text_receipt is not None and text_receipt.status == "streaming":
                delivery_receipts.settle_transport(text_receipt, "interrupted")

    from app.security.conversation import SESSION_TOKEN_HEADER

    return DeliveryStreamingResponse(generate(), media_type="text/event-stream", headers={
        "Cache-Control": "no-store", "X-Accel-Buffering": "no",
        **({SESSION_TOKEN_HEADER: credential} if credential is not None else {}),
    })
