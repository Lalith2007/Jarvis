from collections import OrderedDict, deque
from threading import Lock

from app.memory.conversation.models import Message


class ConversationService:
    def __init__(self):
        self._sessions: OrderedDict[str, deque[Message]] = OrderedDict()
        self._lock = Lock()

    def add_turn(self, session_id: str, user: str, assistant: str) -> None:
        with self._lock:
            messages = self._sessions.setdefault(session_id, deque(maxlen=40))
            messages.extend((Message(role="user", content=user), Message(role="assistant", content=assistant)))
            self._sessions.move_to_end(session_id)
            if len(self._sessions) > 128:
                self._sessions.popitem(last=False)

    def history(self, session_id: str | None = None) -> list[dict[str, str]]:
        if not session_id:
            return []
        with self._lock:
            messages = self._sessions.get(session_id, ())
            return [{"role": message.role, "content": message.content} for message in messages]

    def clear(self) -> None:
        with self._lock:
            self._sessions.clear()


conversation = ConversationService()
