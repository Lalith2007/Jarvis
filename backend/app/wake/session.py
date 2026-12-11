import logging
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from threading import Lock

from app.config.settings import settings

logger = logging.getLogger(__name__)


@dataclass
class WakeSession:
    started_at: float = field(default_factory=time.time)
    last_greeting_at: float = 0.0
    greeting_count: int = 0
    last_activity_at: float = field(default_factory=time.time)


class WakeSessionManager:
    """
    Tracks wake session state and greeting cooldowns.

    A session begins on the first wake event and expires after
    SESSION_TIMEOUT_SECONDS of inactivity. Greeting cooldown
    information is provided to Athena as context — Athena alone
    decides whether to greet.
    """

    def __init__(self):
        self._session: WakeSession | None = None

    @property
    def active_session(self) -> WakeSession | None:
        if self._session is None:
            return None
        elapsed = time.time() - self._session.last_activity_at
        if elapsed > settings.SESSION_TIMEOUT_SECONDS:
            logger.info(
                "Wake session expired after %.0fs of inactivity", elapsed
            )
            self._session = None
            return None
        return self._session

    @property
    def session_active(self) -> bool:
        return self.active_session is not None

    @property
    def seconds_since_last_greeting(self) -> float | None:
        session = self.active_session
        if session is None or session.last_greeting_at == 0.0:
            return None
        return time.time() - session.last_greeting_at

    @property
    def is_first_interaction(self) -> bool:
        session = self.active_session
        return session is None or session.greeting_count == 0

    @property
    def within_cooldown(self) -> bool:
        elapsed = self.seconds_since_last_greeting
        if elapsed is None:
            return False
        return elapsed < settings.GREETING_COOLDOWN_SECONDS

    def begin_or_resume(self) -> WakeSession:
        session = self.active_session
        if session is None:
            session = WakeSession()
            self._session = session
            logger.info("New wake session started")
        else:
            session.last_activity_at = time.time()
            logger.info("Existing wake session resumed")
        return session

    def record_greeting(self) -> None:
        session = self.active_session
        if session is not None:
            session.last_greeting_at = time.time()
            session.greeting_count += 1
            session.last_activity_at = time.time()

    def touch(self) -> None:
        session = self.active_session
        if session is not None:
            session.last_activity_at = time.time()

    def reset(self) -> None:
        self._session = None


wake_session_manager = WakeSessionManager()


class WakeSessionRegistry:
    """Bounded wake context keyed by authenticated conversation and transport."""

    def __init__(self):
        self._managers: OrderedDict[tuple[str, str | None], WakeSessionManager] = OrderedDict()
        self._lock = Lock()

    def get_manager(self, client_type: str = "desktop", session_id: str | None = None) -> WakeSessionManager:
        key = (client_type, session_id)
        with self._lock:
            if key not in self._managers:
                if len(self._managers) >= 128:
                    self._managers.popitem(last=False)
                self._managers[key] = WakeSessionManager()
            self._managers.move_to_end(key)
            return self._managers[key]

    def reset_all(self) -> None:
        with self._lock:
            for mgr in self._managers.values():
                mgr.reset()
            self._managers.clear()


wake_session_registry = WakeSessionRegistry()
