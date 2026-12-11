"""Private typed admission for hosted text. Not mounted on HTTP or desktop IPC."""
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from threading import Lock

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.llm.hosted_broker_ipc import HostedBrokerClient
from app.llm.hosted_conversation import BOLT_MODEL, HostedConversation, HostedUsage, TextPair
from app.memory.conversation.service import ConversationService
from app.security.conversation import owns_session


class DesktopTypedInput(BaseModel):
    """Private desktop submission shape. Trust still requires an authenticated native channel."""

    model_config = ConfigDict(strict=True, extra='forbid', frozen=True)
    text: str = Field(min_length=1, max_length=4096, repr=False)

    @field_validator('text')
    @classmethod
    def nonempty(cls, text: str) -> str:
        if not text.strip():
            raise ValueError('Empty typed submission')
        return text


@dataclass(frozen=True)
class HostedTextTurn:
    owner: str
    text: str = field(repr=False)
    _broker: HostedConversation | HostedBrokerClient = field(repr=False)
    _history: tuple[TextPair, ...] = field(repr=False)
    _spent: Lock = field(default_factory=Lock, init=False, repr=False, compare=False)

    def generate(self, mission_id: str, checkpoint) -> Iterator[str]:
        checkpoint()
        if not self._spent.acquire(blocking=False):
            raise PermissionError('Hosted text turn already used')
        usage = None
        with closing(self._broker.generate(owner=self.owner, model=BOLT_MODEL, turn_id=mission_id,
                                           text=self.text, history=self._history, stream=True,
                                           checkpoint=checkpoint)) as source:
            for item in source:
                checkpoint()
                if isinstance(item, HostedUsage):
                    usage = item
                else:
                    yield item
        self._broker.require_live(self.owner)
        if usage is None:
            raise RuntimeError('Hosted conversation did not finalize')


class HostedTextSession:
    """One trusted opt-in. Only completed turns from this grant can be reused."""

    def __init__(self, owner: str, broker: HostedConversation | HostedBrokerClient) -> None:
        self.owner = owner
        self._broker = broker
        self._memory = ConversationService()
        self._busy = Lock()
        self._memory_lock = Lock()

    @contextmanager
    def accept(self, credential: str, submission: DesktopTypedInput) -> Iterator[HostedTextTurn]:
        if not owns_session(self.owner, credential):
            raise PermissionError('Hosted text session denied')
        if type(submission) is not DesktopTypedInput:
            raise PermissionError('Hosted text requires a typed desktop submission')
        if not self._busy.acquire(blocking=False):
            raise PermissionError('Hosted text session busy')
        try:
            with self._memory_lock:
                self._broker.require_live(self.owner)
                history = self._memory.history(self.owner)[-6:]
            pairs = tuple(TextPair(user=user['content'], assistant=assistant['content'])
                          for user, assistant in zip(history[::2], history[1::2]))
            yield HostedTextTurn(self.owner, submission.text, self._broker, pairs)
        finally:
            self._busy.release()

    def remember(self, turn: HostedTextTurn, response: str) -> None:
        with self._memory_lock:
            try:
                self._broker.require_live(self.owner)
            except PermissionError:
                return
            if response.strip() and len(response) <= 4096:
                self._memory.add_turn(self.owner, turn.text, response)

    def revoke(self) -> None:
        with self._memory_lock:
            self._broker.revoke()
            self._memory.clear()
