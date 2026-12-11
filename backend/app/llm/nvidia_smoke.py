"""HTTP boundary for an isolated, operator-authorized NVIDIA smoke mission.

Not installed into desktop/API startup. Each invocation needs an explicitly
approved exact model, reviewed synthetic messages, and spending authorization.
The default estimate is deliberately conservative, not a hosted token count.
"""

import hashlib
import json
import threading
from collections.abc import Callable
from time import monotonic

import httpx

from app.athena.models import ModelType

DESTINATION = "https://integrate.api.nvidia.com/v1/chat/completions"
MODEL = ModelType.LLAMA33.value
MAX_INPUT_TOKENS = 1024  # Legacy exact-count fixture lane.
MAX_ESTIMATED_INPUT_TOKENS = 4096
MAX_OUTPUT_TOKENS = 128


def message_digest(messages: list[dict]) -> str:
    encoded = json.dumps(messages, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


class NvidiaSmokeTransport(httpx.BaseTransport):
    """Allow one dispatch only, including when the upstream request fails."""

    def __init__(
        self,
        upstream: httpx.BaseTransport,
        *,
        owner_authorized: Callable[[], bool],
        public_messages_digest: str,
        expires_at: float,
        model: str = MODEL,
        route_model: str | None = None,
        count_input_tokens: Callable[[list[dict]], int] | None = None,
        no_thinking: bool = False,
        message_roles: tuple[str, ...] = ('system', 'user'),
        bounded_json_response: bool = False,
    ):
        self._upstream = upstream
        self._authorized = owner_authorized
        self._digest = public_messages_digest
        self._roles = message_roles
        self._bounded_json_response = bounded_json_response
        self._count = count_input_tokens
        self.no_thinking = no_thinking
        self.model = model
        self.route_model = route_model if route_model is not None else model
        self.request_usage = count_input_tokens is None
        self._expires_at = expires_at
        self._used = False
        self._lock = threading.Lock()

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        destination = httpx.URL(DESTINATION)
        if request.method != "POST" or request.url != destination or request.headers.get('host') != destination.host:
            raise ValueError("NVIDIA smoke destination denied")
        body = request.read()
        if len(body) > 16_384:
            raise ValueError("NVIDIA smoke body exceeds limit")
        payload = json.loads(body)
        if not isinstance(payload, dict):
            raise ValueError("NVIDIA smoke request denied")
        template = payload.get("chat_template_kwargs")
        template_ok = (isinstance(template, dict) and set(template) == {"enable_thinking"}
                       and template["enable_thinking"] is False) if self.no_thinking else "chat_template_kwargs" not in payload
        if (not template_ok
                or set(payload) - {"model", "messages", "max_tokens", "stream", "stream_options", "chat_template_kwargs"}
                or payload.get("model") != self.model
                or ("stream_options" in payload and (not self.request_usage or payload.get("stream") is not True
                    or payload["stream_options"] != {"include_usage": True}))
                or type(payload.get("max_tokens")) is not int
                or not 1 <= payload["max_tokens"] <= MAX_OUTPUT_TOKENS
                or type(payload.get("stream", False)) is not bool
                or (self._bounded_json_response and payload.get('stream') is True)):
            raise ValueError("NVIDIA smoke request denied")
        messages = payload.get("messages")
        if (not isinstance(messages, list) or len(messages) != len(self._roles)
                or any(not isinstance(message, dict) or set(message) != {"role", "content"}
                       or message["role"] != role or not isinstance(message["content"], str)
                       for message, role in zip(messages, self._roles, strict=True))
                or message_digest(messages) != self._digest):
            raise ValueError("NVIDIA smoke prompt was not approved")
        if self._count is None:
            # One unit per UTF-8 byte plus a fixed envelope reserve, not output-token accounting.
            tokens = 512 + sum(len(message["content"].encode("utf-8")) for message in messages)
            limit = MAX_ESTIMATED_INPUT_TOKENS
        else:
            tokens = self._count(messages)
            limit = MAX_INPUT_TOKENS
        if type(tokens) is not int or not 1 <= tokens <= limit:
            raise ValueError("NVIDIA smoke token budget denied")
        with self._lock:
            if self._used or not monotonic() < self._expires_at or self._authorized() is not True:
                raise ValueError("NVIDIA smoke approval unavailable")
            self._used = True
        response = self._upstream.handle_request(request)
        if response.is_redirect:
            response.close()
            raise ValueError("NVIDIA smoke redirect denied")
        if not self._bounded_json_response:
            return response
        try:
            if response.status_code != 200:
                return httpx.Response(response.status_code)  # Keep only a safe status, never the provider's error body.
            if (response.headers.get('content-type', '').split(';', 1)[0] != 'application/json'
                    or response.headers.get('content-encoding', 'identity') != 'identity'):
                raise ValueError('Unexpected qualification response format')
            body = bytearray()
            for chunk in (iter((response.content,)) if response.is_stream_consumed else response.iter_raw()):
                if len(body) + len(chunk) > 64 * 1024 or monotonic() >= self._expires_at:
                    raise ValueError('Qualification response exceeded bounds')
                body.extend(chunk)
            return httpx.Response(200, content=bytes(body), headers={'content-type': 'application/json'})
        finally:
            response.close()

    def close(self) -> None:
        self._upstream.close()
