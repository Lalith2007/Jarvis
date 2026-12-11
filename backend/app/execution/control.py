"""Process-local cooperative control; no forced interruption of adapter I/O."""

import time
from collections.abc import Iterator
from contextlib import contextmanager
from threading import Condition, Event


class ExecutionCancelled(Exception):
    pass


class ExecutionControl:
    def __init__(self) -> None:
        self.condition = Condition()
        self.cancel_requested = Event()
        self.disconnect: Event | None = None
        self.started = False
        self.paused = False
        self.in_flight = 0

    @property
    def cancelled(self) -> bool:
        return self.cancel_requested.is_set() or (self.disconnect is not None and self.disconnect.is_set())

    def request_cancel(self) -> None:
        with self.condition:
            self.cancel_requested.set()
            self.condition.notify_all()

    def checkpoint(self, deadline: float | None = None, *, wait_for_resume: bool = True) -> None:
        with self.condition:
            while True:
                if self.cancelled:
                    raise ExecutionCancelled
                remaining = None if deadline is None else deadline - time.monotonic()
                if remaining is not None and remaining <= 0:
                    raise TimeoutError
                if not self.paused or not wait_for_resume:
                    return
                # ASGI disconnect signals are also checked while paused.
                self.condition.wait(0.1 if remaining is None else min(remaining, 0.1))

    @contextmanager
    def operation(self, deadline: float | None = None, *, cleanup: bool = False) -> Iterator[None]:
        with self.condition:
            if not cleanup:
                self.checkpoint(deadline)
            self.in_flight += 1
        try:
            yield
        finally:
            with self.condition:
                self.in_flight -= 1
