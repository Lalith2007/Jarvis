from datetime import datetime
from threading import RLock
from uuid import uuid4

from app.mission.models import Mission, MissionPriority, MissionStatus

_TERMINAL = frozenset({MissionStatus.COMPLETED, MissionStatus.FAILED, MissionStatus.CANCELLED, MissionStatus.INTERRUPTED})


class MissionService:
    """Own mission records and guard their terminal transitions."""

    def __init__(self):
        self._missions: dict[str, Mission] = {}
        self._lock = RLock()

    def create(
        self, goal: str, priority: MissionPriority = MissionPriority.NORMAL, *, session_id: str | None = None,
    ) -> Mission:
        mission = Mission(id=str(uuid4()), goal=goal, priority=priority, session_id=session_id)
        with self._lock:
            self._missions[mission.id] = mission
            self._checkpoint(mission)
        return mission

    def get(self, mission_id: str) -> Mission | None:
        with self._lock:
            return self._missions.get(mission_id)

    def all(self) -> list[Mission]:
        with self._lock:
            return list(self._missions.values())

    def for_session(self, session_id: str | None) -> list[Mission]:
        if session_id is None:
            return []
        return [mission for mission in self.all() if mission.session_id == session_id]

    def get_owned(self, mission_id: str, session_id: str | None) -> Mission | None:
        mission = self.get(mission_id)
        return mission if session_id is not None and mission and mission.session_id == session_id else None

    @staticmethod
    def _checkpoint(mission: Mission) -> None:
        from app.mission.store import mission_store
        mission_store.checkpoint(mission)

    def update_status(self, mission: Mission, status: MissionStatus) -> bool:
        with self._lock:
            if mission.status in _TERMINAL or (
                mission.status == MissionStatus.CANCELLING and status != MissionStatus.CANCELLED
            ):
                return False
            mission.status = status
            mission.updated_at = datetime.now()
            self._checkpoint(mission)
            return True

    def pause(self, mission: Mission) -> bool:
        # Legacy record mutation only; not exposed as a worker control.
        with self._lock:
            if mission.status in _TERMINAL:
                return False
            mission.metadata["paused"] = True
            return self.update_status(mission, MissionStatus.WAITING)

    def resume(self, mission: Mission) -> bool:
        with self._lock:
            if mission.status in _TERMINAL:
                return False
            mission.metadata.pop("paused", None)
            return self.update_status(mission, MissionStatus.EXECUTING)

    def cancel(self, mission: Mission) -> bool:
        return self.update_status(mission, MissionStatus.CANCELLED)

    def add_execution(self, mission: Mission, execution_id: str) -> None:
        mission.execution_ids.append(execution_id)
        mission.updated_at = datetime.now()

    def _finish(self, mission: Mission, response: str, success: bool) -> bool:
        with self._lock:
            if mission.status in _TERMINAL or mission.status == MissionStatus.CANCELLING:
                return False
            mission.result.success = success
            mission.result.response = response
            return self.update_status(mission, MissionStatus.COMPLETED if success else MissionStatus.FAILED)

    def complete(self, mission: Mission, response: str, success: bool = True) -> bool:
        return self._finish(mission, response, success)

    def fail(self, mission: Mission, response: str) -> bool:
        return self._finish(mission, response, False)

    def replace(self, mission: Mission, new_goal: str) -> Mission:
        if not self.cancel(mission):
            raise ValueError("Terminal mission cannot be replaced")
        return self.create(new_goal, priority=mission.priority, session_id=mission.session_id)

    def foreground(self) -> Mission | None:
        """Return the most recently updated foreground mission."""
        executing = (
            mission for mission in self.all()
            if mission.status == MissionStatus.EXECUTING and not mission.metadata.get("is_background")
        )
        return max(executing, key=lambda mission: mission.updated_at, default=None)

    def remove(self, mission_id: str) -> None:
        with self._lock:
            self._missions.pop(mission_id, None)

    def clear(self) -> None:
        with self._lock:
            self._missions.clear()


mission_service = MissionService()
