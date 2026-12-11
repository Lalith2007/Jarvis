"""Process-local owner budget for explicitly authorized model workflows."""
from dataclasses import dataclass, field
from threading import Lock
from time import monotonic

from app.athena.workflow import WORKFLOW_MAX_REQUESTS, ModelStep


@dataclass
class WorkflowReservation:
    owner: str
    mission_id: str
    expires_at: float
    pending: dict[str, ModelStep]
    pins: dict[str, object]
    _lock: Lock = field(default_factory=Lock, repr=False)

    def claim(self, owner: str | None, mission_id: str, node_id: str, step: ModelStep) -> object:
        with self._lock:
            if (owner != self.owner or mission_id != self.mission_id or monotonic() >= self.expires_at
                    or self.pending.get(node_id) != step):
                raise PermissionError('Model workflow reservation denied')
            del self.pending[node_id]
            return self.pins[step.model_id]


class WorkflowAuthorization:
    """An operator may install one finite, zero-cost batch per process; never from a user request."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._expires_at = 0.0
        self._remaining = 0
        self._models: frozenset[str] = frozenset()
        self._owner: str | None = None
        self._claimed: set[str] = set()

    def approve(self, owner: str, model_ids: frozenset[str], *, expires_at: float,
                requests: int, confirmed_free: bool) -> None:
        with self._lock:
            if (not owner or self._expires_at or confirmed_free is not True or len(model_ids) < 3
                    or not monotonic() < expires_at <= monotonic() + 3600
                    or type(requests) is not int or not WORKFLOW_MAX_REQUESTS <= requests <= 32):
                raise PermissionError('Model workflow approval denied')
            self._owner, self._models = owner, frozenset(model_ids)
            self._remaining, self._expires_at = requests, expires_at

    def eligible(self, owner: str | None) -> frozenset[str]:
        with self._lock:
            if owner == self._owner and self._remaining >= WORKFLOW_MAX_REQUESTS and monotonic() < self._expires_at:
                return self._models
            return frozenset()

    def reserve(self, owner: str | None, mission_id: str, steps: dict[str, ModelStep],
                pins: dict[str, object]) -> WorkflowReservation:
        with self._lock:
            if (not owner or owner != self._owner or mission_id in self._claimed or len(steps) != WORKFLOW_MAX_REQUESTS
                    or self._remaining < len(steps) or monotonic() >= self._expires_at
                    or any(step.model_id not in self._models or step.model_id not in pins for step in steps.values())):
                raise PermissionError('Model workflow mission budget denied')
            self._remaining -= len(steps)
            self._claimed.add(mission_id)
            return WorkflowReservation(owner, mission_id, self._expires_at, steps.copy(), pins.copy())


workflow_authorization = WorkflowAuthorization()
