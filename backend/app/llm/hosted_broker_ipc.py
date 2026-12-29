"""Per-grant Runtime transport. Trust comes from an inherited, unnamed socketpair.

The owner passes only the broker endpoint to a reviewed worker command. There is no
listener, renderer API, key transfer, or automatic restart.
"""
import json
import select
import socket
import struct
import subprocess
from collections.abc import Callable, Iterator, Sequence
from contextlib import closing, contextmanager
from dataclasses import asdict
from pathlib import Path
from threading import Lock
from time import monotonic

from pydantic import BaseModel, ConfigDict, Field

from app.llm.hosted_conversation import HostedConversation, HostedUsage, TextPair
from app.llm.nvidia_smoke import MAX_OUTPUT_TOKENS

_MAX_FRAME = 32 * 1024
_TURN_TIMEOUT = 35
_UNAVAILABLE = 'Hosted conversation unavailable'


class _Turn(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid')

    turn_id: str = Field(min_length=1, max_length=128)
    text: str = Field(min_length=1, max_length=4096)
    history: list[TextPair] = Field(max_length=3)


def _check_channel(channel: socket.socket) -> None:
    if (channel.family != socket.AF_UNIX or channel.type != socket.SOCK_STREAM
            or channel.getsockname() or channel.getpeername()):
        raise ValueError('Expected a connected unnamed Unix socketpair')
    channel.set_inheritable(False)
    channel.settimeout(_TURN_TIMEOUT)


def _send(channel: socket.socket, value: dict) -> None:
    data = json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode()
    if not 1 <= len(data) <= _MAX_FRAME:
        raise ValueError('Broker frame size denied')
    channel.sendall(struct.pack('!I', len(data)) + data)


def _receive(channel: socket.socket, deadline: float, checkpoint: Callable[[], None]) -> bytes:
    def read(count: int) -> bytes:
        data = bytearray()
        while len(data) < count:
            checkpoint()
            left = deadline - monotonic()
            if left <= 0:
                raise TimeoutError
            if not select.select([channel], [], [], min(left, 0.1))[0]:
                continue
            block = channel.recv(count - len(data))
            if not block:
                raise EOFError
            data.extend(block)
        return bytes(data)

    size, = struct.unpack('!I', read(4))
    if not 1 <= size <= _MAX_FRAME:
        raise ValueError('Broker frame size denied')
    return read(size)


class HostedBrokerClient:
    """Private Runtime side. Never reopen an ambiguous, cancelled or failed channel."""

    def __init__(self, channel: socket.socket, *, owner: str, model: str, minutes: int,
                 worker_alive: Callable[[], bool] | None = None) -> None:
        if not owner or not model or type(minutes) is not int or not 1 <= minutes <= 15:
            raise ValueError('Invalid private grant')
        _check_channel(channel)
        self._channel, self._owner, self._model = channel, owner, model
        self._expires = monotonic() + minutes * 60
        self._worker_alive = worker_alive
        self._flight = Lock()
        self._lifecycle = Lock()
        self._revoked = False
        self._measurement: tuple[str, HostedUsage] | None = None

    def take_usage(self, owner: str, mission: str) -> dict:
        self.require_live(owner)
        with self._lifecycle:
            if self._revoked or not self._measurement or self._measurement[0] != mission:
                raise PermissionError('No matching finalized usage')
            _, usage = self._measurement
            self._measurement = None
            return asdict(usage)

    def wait_ready(self, owner: str) -> None:
        if json.loads(_receive(self._channel, monotonic() + 5, lambda: self.require_live(owner))) != {'ready': True}:
            raise RuntimeError(_UNAVAILABLE)

    def require_live(self, owner: str) -> None:
        with self._lifecycle:
            dead = (self._revoked or monotonic() >= self._expires
                    or (self._worker_alive is not None and not self._worker_alive()))
        if dead:
            self.revoke()
        if dead or owner != self._owner:
            raise PermissionError('Hosted conversation scope denied')

    def revoke(self) -> None:
        with self._lifecycle:
            if self._revoked:
                return
            self._revoked = True
            self._measurement = None
            try:
                self._channel.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self._channel.close()

    def generate(self, *, owner: str, model: str, turn_id: str, text: str,
                 history: tuple[TextPair, ...], stream: bool,
                 checkpoint: Callable[[], None]) -> Iterator[str | HostedUsage]:
        def active() -> None:
            self.require_live(owner)
            checkpoint()

        active()
        if model != self._model or stream is not True:
            raise PermissionError('Hosted conversation scope denied')
        turn = _Turn(turn_id=turn_id, text=text, history=list(history))
        if not self._flight.acquire(blocking=False):
            raise PermissionError('Hosted broker is busy')
        settled = False
        try:
            active()
            deadline = min(self._expires, monotonic() + _TURN_TIMEOUT)
            with self._lifecycle:
                self._measurement = None
            _send(self._channel, turn.model_dump(mode='json'))
            delivered_bytes = 0
            seen_text = False
            while True:
                packet = json.loads(_receive(self._channel, deadline, active))
                active()
                if isinstance(packet, dict) and set(packet) == {'delta'} and type(packet['delta']) is str:
                    delta = packet['delta']
                    delivered_bytes += len(delta.encode())
                    if delivered_bytes > 128 * 1024:
                        raise ValueError
                    seen_text |= bool(delta.strip())
                    yield delta
                    continue
                if (not seen_text or not isinstance(packet, dict) or set(packet) != {'usage'}
                        or not isinstance(packet['usage'], dict)):
                    raise ValueError
                usage = HostedUsage(**packet['usage'])
                if (usage.model != model or type(usage.prompt_tokens) is not int or not 1 <= usage.prompt_tokens <= 4096
                        or type(usage.completion_tokens) is not int
                        or not 1 <= usage.completion_tokens <= MAX_OUTPUT_TOKENS
                        or type(usage.total_tokens) is not int
                        or usage.total_tokens != usage.prompt_tokens + usage.completion_tokens):
                    raise ValueError
                with self._lifecycle:
                    if self._revoked:
                        raise PermissionError('Hosted conversation revoked')
                    self._measurement = (turn_id, usage)
                settled = True
                yield usage
                return
        except PermissionError:
            raise
        except (OSError, EOFError, ValueError, TypeError):
            # No upstream error, raw payload or credential crosses the channel.
            raise RuntimeError(_UNAVAILABLE) from None
        finally:
            if not settled:
                self.revoke()
            self._flight.release()


@contextmanager
def spawn_hosted_broker(command: Sequence[str], *, owner: str, model: str, minutes: int,
                        state_dir: Path) -> Iterator[tuple[HostedBrokerClient, subprocess.Popen]]:
    """Own one private child. Accept argv only from trusted application code."""
    if not command or not Path(command[0]).is_absolute() or not state_dir.is_absolute():
        raise ValueError('Expected absolute broker executable and state directory')
    runtime, child = socket.socketpair()
    with runtime, child:
        process = None
        client = HostedBrokerClient(runtime, owner=owner, model=model, minutes=minutes,
                                    worker_alive=lambda: process is not None and process.poll() is None)
        env = {'PATH': '/usr/bin:/bin:/usr/sbin', 'HOME': str(state_dir), 'TMPDIR': str(state_dir),
               'JARVIS_DESKTOP_LOCAL_ONLY': '1', 'JARVIS_DESKTOP_STATE_DIR': str(state_dir),
               'PYTHONDONTWRITEBYTECODE': '1'}
        process = subprocess.Popen([*command, owner, str(child.fileno())], pass_fds=(child.fileno(),),
                                   cwd=Path(__file__).resolve().parents[2], env=env,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        child.close()
        try:
            yield client, process
        finally:
            client.revoke()
            try:
                process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=3)


def serve_broker(channel: socket.socket, *, owner: str, broker: HostedConversation, announce: bool = False) -> None:
    """Broker-process entry: a fully constructed grant is injected by trusted startup."""
    _check_channel(channel)

    def connected() -> None:
        # Runtime may not pipeline turns. Readability during a turn is EOF or a protocol violation.
        if select.select([channel], [], [], 0)[0]:
            raise EOFError

    try:
        if announce:
            _send(channel, {'ready': True})
        while True:
            turn = _Turn.model_validate_json(_receive(channel, broker.expires_at, lambda: None))
            with closing(broker.generate(
                owner=owner, model=broker.model_id, turn_id=turn.turn_id, text=turn.text,
                history=tuple(turn.history), stream=True, checkpoint=connected,
            )) as source:
                for part in source:
                    if isinstance(part, HostedUsage):
                        _send(channel, {'usage': asdict(part)})
                    else:
                        _send(channel, {'delta': part})
    except (EOFError, OSError, ValueError, RuntimeError):
        pass
    finally:
        broker.revoke()
        channel.close()
