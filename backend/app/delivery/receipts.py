"""Process-local delivery outcomes. They never transition a mission or replay output."""

import time
from dataclasses import dataclass
from threading import Lock
from typing import Literal
from uuid import uuid4

Kind = Literal["text", "audio"]
Outcome = Literal["received", "played", "failed", "interrupted"]
_ACTIVE = {"streaming", "awaiting_ack"}
_FINAL_TTL = 300
_MAX_RECEIPTS = 512
_ALLOWED_OUTCOMES = {"text": {"received", "failed", "interrupted"}, "audio": {"played", "failed", "interrupted"}}


@dataclass
class Receipt:
    id: str
    mission_id: str
    session_id: str
    kind: Kind
    status: str
    expires: float

    def public(self) -> dict:
        return {"delivery_id": self.id, "mission_id": self.mission_id, "kind": self.kind, "status": self.status}


class DeliveryReceipts:
    def __init__(self):
        self._items: dict[str, Receipt] = {}
        self._lock = Lock()

    def _expire(self, now: float) -> None:
        for key, item in tuple(self._items.items()):
            if now < item.expires:
                continue
            if item.status in _ACTIVE and now < item.expires + _FINAL_TTL:
                item.status = "abandoned"
                item.expires += _FINAL_TTL
            else:
                del self._items[key]

    def open(self, mission_id: str, session_id: str, kind: Kind) -> Receipt | None:
        with self._lock:
            now = time.monotonic()
            self._expire(now)
            if len(self._items) >= _MAX_RECEIPTS:
                oldest_terminal = next((key for key, item in self._items.items() if item.status not in _ACTIVE), None)
                if oldest_terminal is None:
                    return None  # Never evict another live delivery.
                del self._items[oldest_terminal]
            item = Receipt(str(uuid4()), mission_id, session_id, kind, "streaming", now + 300)
            self._items[item.id] = item
            return item

    def offer(self, item: Receipt) -> bool:
        with self._lock:
            now = time.monotonic()
            self._expire(now)
            if self._items.get(item.id) is not item or item.status != "streaming":
                return False
            item.status = "awaiting_ack"
            item.expires = now + 120
            return True

    def settle_transport(self, item: Receipt, status: Literal["failed", "interrupted"]) -> None:
        with self._lock:
            now = time.monotonic()
            self._expire(now)
            if self._items.get(item.id) is item and item.status in _ACTIVE:
                item.status = status
                item.expires = now + _FINAL_TTL

    def final_outcomes(self, mission_id: str, session_id: str) -> list[dict]:
        with self._lock:
            self._expire(time.monotonic())
            return [item.public() for item in self._items.values()
                    if item.mission_id == mission_id and item.session_id == session_id
                    and item.status not in _ACTIVE]

    def read_or_ack(self, delivery_id: str, session_id: str, mission_id: str,
                    outcome: Outcome | None = None) -> tuple[dict, bool] | None:
        """Return state and whether this acknowledgment won, or reject a conflict."""
        with self._lock:
            now = time.monotonic()
            self._expire(now)
            item = self._items.get(delivery_id)
            if item is None or item.session_id != session_id or item.mission_id != mission_id:
                return None
            changed = False
            if outcome is not None:
                if outcome not in _ALLOWED_OUTCOMES[item.kind]:
                    raise ValueError("Outcome does not match delivery kind")
                if item.status == "awaiting_ack":
                    item.status = outcome
                    item.expires = now + _FINAL_TTL
                    changed = True
                elif item.status != outcome:
                    raise ValueError("Delivery is not awaiting this acknowledgment")
            return item.public(), changed


delivery_receipts = DeliveryReceipts()
