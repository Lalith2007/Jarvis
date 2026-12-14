"""Internal scope-B broker core. Not mounted; native ownership and IPC are separate gates."""
import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from threading import Lock
from time import monotonic

import httpx
from pydantic import BaseModel, ConfigDict, Field

from app.llm.nvidia_smoke import DESTINATION, MAX_OUTPUT_TOKENS
from app.llm.provider import OfficialNvidiaTransport
from app.providers.catalogue import CatalogueEntry
from app.providers.models import ProviderCapability
from app.providers.registry import ProviderRegistry


class TextPair(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid', frozen=True)

    user: str = Field(min_length=1, max_length=4096)
    assistant: str = Field(min_length=1, max_length=4096)


@dataclass(frozen=True)
class HostedUsage:
    model: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int


BOLT_MODEL = 'nvidia/nemotron-3.5-bolt-e4b'
_MAX_RESPONSE_BYTES = 128 * 1024


class HostedConversation:
    """One opt-in session; no settings, discovery, qualification, retries or fallback."""

    def __init__(self, registry: ProviderRegistry, *, upstream: httpx.BaseTransport,
                 credential: Callable[[], str], owner: str, model: str, minutes: int, requests: int,
                 free_entitlement: bool, paid_overage_disabled: bool, scope_a_passed: bool) -> None:
        # Future trusted desktop control supplies the A verdict and separate B opt-in.
        # Neither is inferred from a catalogue entry, a chat request, or A's probe budget.
        if (type(owner) is not str or not owner or model != BOLT_MODEL or scope_a_passed is not True
                or free_entitlement is not True or paid_overage_disabled is not True
                or type(minutes) is not int or not 1 <= minutes <= 15
                or type(requests) is not int or not 1 <= requests <= 10):
            raise PermissionError('Hosted conversation approval denied')
        self._registry = registry
        entry = self._eligible_entry(model)
        self._declaration = entry.model_dump(exclude={'discovered_at', 'observations'})
        self._observation = entry.observations[-1]
        self._owner, self._model = owner, model
        self._expires = monotonic() + minutes * 60
        self._remaining = requests
        self._claimed: set[str] = set()
        self._revoked = False
        self._lock = Lock()
        self._credential = credential
        self._http = httpx.Client(transport=OfficialNvidiaTransport(upstream), trust_env=False,
                                  follow_redirects=False, timeout=15)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.revoke()
        self._http.close()

    @property
    def model_id(self) -> str:
        return self._model

    @property
    def expires_at(self) -> float:
        """Monotonic deadline shared with the owned broker's idle read."""
        return self._expires

    def revoke(self) -> None:
        with self._lock:
            self._revoked = True

    def _eligible_entry(self, model: str) -> CatalogueEntry:
        entry = self._registry.discovered().get(model)
        if (entry is None or not entry.available or not entry.observations
                or ProviderCapability.CHAT not in entry.observations[-1].capabilities):
            raise PermissionError('Hosted conversation model unavailable')
        return entry

    def _require_live(self, owner: str, model: str) -> None:
        if self._revoked or owner != self._owner or model != self._model or monotonic() >= self._expires:
            raise PermissionError('Hosted conversation scope denied')
        entry = self._eligible_entry(model)
        if (entry.model_dump(exclude={'discovered_at', 'observations'}) != self._declaration
                or self._observation not in entry.observations):
            raise PermissionError('Hosted conversation qualification changed')

    def _check_live(self, owner: str, model: str) -> None:
        with self._lock:
            self._require_live(owner, model)

    def require_live(self, owner: str) -> None:
        self._check_live(owner, self._model)

    @contextmanager
    def _open_turn(self, *, owner: str, model: str, turn_id: str, text: str,
                  history: tuple[TextPair, ...] = (), stream: bool = False,
                  checkpoint: Callable[[], None]) -> Iterator[httpx.Response]:
        # Runtime constructs this from accepted text and recent scoped, finalized pairs only.
        if (type(text) is not str or not 0 < len(text) <= 4096 or not text.strip()
                or type(stream) is not bool or type(history) is not tuple or len(history) > 3
                or any(type(pair) is not TextPair for pair in history)):
            raise ValueError('Unsupported hosted conversation input')
        messages = [msg for pair in history for msg in ({'role': 'user', 'content': pair.user},
                                                       {'role': 'assistant', 'content': pair.assistant})]
        messages.append({'role': 'user', 'content': text})
        # Conservative serialized UTF-8 budget, not a provider token count.
        estimated_input = 512 + len(json.dumps(messages, ensure_ascii=False).encode())
        if estimated_input > 4096:
            raise ValueError('Hosted conversation input exceeds budget')
        checkpoint()
        with self._lock:
            self._require_live(owner, model)
            if (not self._remaining or type(turn_id) is not str or not 0 < len(turn_id) <= 128
                    or turn_id in self._claimed):
                raise PermissionError('Hosted conversation turn denied')
            context_window = self._eligible_entry(model).context_window
            if estimated_input > min(4096, (context_window or 4096) - MAX_OUTPUT_TOKENS):
                raise ValueError('Hosted conversation input exceeds model budget')
            self._remaining -= 1
            self._claimed.add(turn_id)  # No retry after reservation, including HTTP failure.

        body = dict(model=model, messages=messages, max_tokens=MAX_OUTPUT_TOKENS, stream=stream)
        if stream:
            body['stream_options'] = {'include_usage': True}
        try:
            key = self._credential()
            if type(key) is not str or not key or len(key) > 1024 or not key.isascii() or any(c.isspace() for c in key):
                raise ValueError
            request = self._http.build_request('POST', DESTINATION, json=body, headers={
                'Authorization': f'Bearer {key}', 'Accept-Encoding': 'identity'})
        except Exception:
            raise RuntimeError('Hosted conversation unavailable') from None
        checkpoint()
        self._check_live(owner, model)
        try:
            response = self._http.send(request, stream=True)
        except (httpx.HTTPError, ValueError, OSError):
            raise RuntimeError('Hosted conversation unavailable') from None
        try:
            self._check_live(owner, model)
            expected = 'text/event-stream' if stream else 'application/json'
            if (response.status_code != 200 or response.headers.get('content-encoding', 'identity') != 'identity'
                    or response.headers.get('content-type', '').split(';', 1)[0] != expected):
                raise RuntimeError('Hosted conversation unavailable')
            yield response
        finally:
            response.close()

    def generate(self, *, owner: str, model: str, turn_id: str, text: str,
                 history: tuple[TextPair, ...] = (), stream: bool = False,
                 checkpoint: Callable[[], None] | None = None) -> Iterator[str | HostedUsage]:
        """Only bounded text deltas and verified terminal usage leave the broker core."""
        def require_active() -> None:
            if checkpoint is not None:
                checkpoint()
            self._check_live(owner, model)

        with self._open_turn(owner=owner, model=model, turn_id=turn_id, text=text, history=history,
                             stream=stream, checkpoint=require_active) as response:
            seen_text = False
            ended = False
            usage = None
            try:
                for data in _frames(response, stream, require_active):
                    if data == b'[DONE]' and stream:
                        break
                    packet = json.loads(data)
                    if packet['model'] != model or usage is not None:
                        raise ValueError
                    choices = packet['choices']
                    measured = packet.get('usage')
                    if measured is not None:
                        values = [measured[key] for key in ('prompt_tokens', 'completion_tokens', 'total_tokens')]
                        prompt, output, total = values
                        if (any(type(value) is not int or value <= 0 for value in values)
                                or prompt > 4096 or output > MAX_OUTPUT_TOKENS or total != prompt + output):
                            raise ValueError
                        usage = HostedUsage(model, prompt, output, total)
                    if stream and choices == [] and usage is not None:
                        continue
                    if type(choices) is not list or len(choices) != 1 or ended:
                        raise ValueError
                    choice = choices[0]
                    message = choice['delta' if stream else 'message']
                    content = message.get('content')
                    finish = choice.get('finish_reason')
                    if (message.get('role', 'assistant') != 'assistant' or message.get('tool_calls')
                            or message.get('function_call') or message.get('refusal')
                            or finish not in (None, 'stop')
                            or (content is not None and type(content) is not str)):
                        raise ValueError
                    ended = finish is not None
                    if not stream and (not ended or usage is None or not content or not content.strip()):
                        raise ValueError
                    if content:
                        require_active()
                        seen_text |= bool(content.strip())
                        yield content
                else:
                    if stream:
                        raise ValueError  # Unclean disconnect, even with some content.
                if not ended or not seen_text or usage is None:
                    raise ValueError
                require_active()
                yield usage
            except PermissionError:
                raise
            except (httpx.HTTPError, OSError, TypeError, AttributeError, KeyError, ValueError):
                raise RuntimeError('Hosted conversation unavailable') from None


def _frames(response: httpx.Response, stream: bool, checkpoint: Callable[[], None]) -> Iterator[bytes]:
    """Bound upstream bytes and time; accept NVIDIA's JSON or one data line per SSE event."""
    pending = bytearray()
    total = 0
    deadline = monotonic() + 15
    for chunk in response.iter_bytes():
        checkpoint()
        total += len(chunk)
        if total > _MAX_RESPONSE_BYTES or monotonic() >= deadline:
            raise ValueError
        pending.extend(chunk)
        if stream:
            while (end := pending.find(b'\n')) >= 0:
                line = bytes(pending[:end]).rstrip(b'\r')
                del pending[:end + 1]
                if line.startswith(b'data:'):
                    yield line[5:].strip()
                elif line and not line.startswith(b':'):
                    raise ValueError
    if not stream:
        yield bytes(pending)
