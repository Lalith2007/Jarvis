import json
import logging
import threading
import time
from collections.abc import Callable

import httpx
from openai import APIStatusError, OpenAI

from app.config.settings import DESKTOP_LOCAL_ONLY, settings
from app.llm.nvidia_smoke import DESTINATION, MAX_OUTPUT_TOKENS, NvidiaSmokeTransport, message_digest
from app.providers.catalogue import MAX_BYTES, parse_models
from app.providers.qualification import QualificationEvidence, QualificationProbe
from app.providers.registry import provider_registry

logger = logging.getLogger(__name__)

_refresh_lock = threading.Lock()
_next_refresh = 0.0
_failures = 0


def refresh_nvidia_catalogue() -> str:
    """Single-flight GET; preserve the last good snapshot on any failure."""
    global _next_refresh, _failures
    base = DESTINATION.removesuffix("/chat/completions")
    if (not settings.NVIDIA_DISCOVERY_ENABLED or (settings.BASE_URL or "").rstrip("/") != base
            or not settings.NVIDIA_API_KEY):
        return "disabled"
    if not _refresh_lock.acquire(blocking=False):
        return "busy"
    try:
        if time.monotonic() < _next_refresh:
            return "rate_limited"
        try:
            body = bytearray()
            deadline = time.monotonic() + 10
            with httpx.Client(follow_redirects=False, trust_env=False, timeout=8) as client:
                with client.stream("GET", f"{base}/models", headers={"Authorization": f"Bearer {settings.NVIDIA_API_KEY}",
                                                                     "Accept-Encoding": "identity"}) as response:
                    response.raise_for_status()
                    for part in response.iter_bytes():
                        if len(body) + len(part) > MAX_BYTES or time.monotonic() > deadline:
                            raise ValueError("Catalogue response exceeded bounds")
                        body.extend(part)
            provider_registry.record_catalogue(parse_models(body, int(time.time())))
        except (httpx.HTTPError, OSError, KeyError, TypeError, ValueError) as exc:
            _failures = min(_failures + 1, 5)
            _next_refresh = time.monotonic() + settings.NVIDIA_REFRESH_MIN_SECONDS * 2 ** _failures
            logger.warning("NVIDIA catalogue unavailable (%s)", type(exc).__name__)
            return "unavailable"
        _failures = 0
        _next_refresh = time.monotonic() + settings.NVIDIA_REFRESH_MIN_SECONDS
        return "refreshed"
    finally:
        _refresh_lock.release()


class OfficialNvidiaTransport(httpx.BaseTransport):
    """Only Runtime's exact NVIDIA generation endpoint leaves this transport."""

    def __init__(self, upstream: httpx.BaseTransport):
        self._upstream = upstream

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        destination = httpx.URL(DESTINATION)
        if (request.method != 'POST' or request.url != destination
                or request.headers.get('host') != destination.host):
            raise ValueError('NVIDIA Runtime destination denied')
        response = self._upstream.handle_request(request)
        if response.is_redirect:
            response.close()
            raise ValueError('NVIDIA Runtime redirect denied')
        return response

    def close(self) -> None:
        self._upstream.close()


class LLMProvider:
    """
    Executes requests against a single LLM provider.

    This class knows nothing about:
        - Athena
        - Routing
        - Retries
        - Multi-model execution

    It only executes one model request.

    Legacy recommendation IDs have fixed compatibility mappings. Dynamically
    qualified recommendations arrive as exact IDs, never as upgrade aliases.
    """

    def __init__(self, *, smoke: NvidiaSmokeTransport | None = None, http_client: httpx.Client | None = None,
                 qualification: bool = False):
        if smoke is not None and http_client is not None:
            raise ValueError("Smoke policy must own its HTTP transport")
        if smoke is not None and ((not qualification and settings.LLM_MODEL_OVERRIDE != smoke.route_model)
                or settings.BASE_URL not in {
            DESTINATION.removesuffix("/chat/completions"), DESTINATION.removesuffix("chat/completions"),
        }):
            raise ValueError("NVIDIA smoke configuration denied")
        self.smoke = smoke
        self._official_runtime = smoke is None and http_client is None
        if DESKTOP_LOCAL_ONLY:
            if smoke is not None or http_client is not None:
                raise ValueError("Hosted Runtime is disabled for this launch")
            self.client = None
            return
        if self._official_runtime:
            http_client = httpx.Client(
                transport=OfficialNvidiaTransport(httpx.HTTPTransport(retries=0, trust_env=False)),
                follow_redirects=False, trust_env=False, timeout=settings.LLM_TIMEOUT,
            )
        self.client = OpenAI(
            base_url=settings.BASE_URL,
            api_key=settings.NVIDIA_API_KEY,
            # Bound every request so a slow/stuck provider can never hang the
            # pipeline (and the test suite) indefinitely.
            timeout=settings.LLM_TIMEOUT,
            max_retries=0 if smoke is not None or self._official_runtime else settings.LLM_MAX_RETRIES,
            http_client=http_client if http_client is not None else httpx.Client(
                transport=smoke, follow_redirects=False, trust_env=False, timeout=settings.LLM_TIMEOUT),
        )

    def chat(
        self,
        *,
        model: str,
        messages: list[dict],
        checkpoint: Callable[[], None] | None = None,
        expected_grant: object | None = None,
    ) -> str:

        resolved_model = self._resolve_model(model)
        client = self._client_for_attempt(checkpoint)
        bounded = self._reserve_attempt(model, messages, expected_grant=expected_grant)
        if bounded:
            client = client.with_options(max_retries=0)
        response = client.chat.completions.create(
            model=resolved_model,
            messages=messages,
            **self._request_limits(bounded=bounded),
        )
        self._verify_response_model(response.model, resolved_model, bounded=bounded)
        self._record_usage(response.usage)
        content = response.choices[0].message.content if response.choices else None
        if not content or not content.strip():
            raise ValueError("Provider returned no response text")
        return content

    def stream(
        self,
        *,
        model: str,
        messages: list[dict],
        checkpoint: Callable[[], None] | None = None,
    ):
        """
        Stream tokens from the LLM provider.

        Yields str chunks as they arrive.
        """
        resolved_model = self._resolve_model(model)
        client = self._client_for_attempt(checkpoint)
        bounded = self._reserve_attempt(model, messages)
        if bounded:
            client = client.with_options(max_retries=0)
        with client.chat.completions.create(
            model=resolved_model,
            messages=messages,
            stream=True,
            **self._request_limits(stream=True, bounded=bounded),
        ) as stream:
            emitted = False
            for index, chunk in enumerate(stream):
                self._verify_response_model(chunk.model, resolved_model, log_match=index == 0, bounded=bounded)
                self._record_usage(chunk.usage)
                delta = chunk.choices[0].delta.content if chunk.choices else None
                if delta:
                    emitted = emitted or bool(delta.strip())
                    yield delta
            if not emitted:
                raise ValueError("Provider returned no response text")

    def _resolve_model(self, model: str) -> str:
        if self.smoke is None:
            if not provider_registry.eligible_for_generation(model):
                raise ValueError("Model deployment or qualification is unavailable")
            return provider_registry.legacy_exact_id(model)
        if model != self.smoke.route_model:
            raise ValueError("NVIDIA smoke model denied")
        logger.info("NVIDIA smoke selected=%s pinned=%s", model, self.smoke.model)
        return self.smoke.model

    def _reserve_attempt(self, model: str, messages: list[dict], *, expected_grant: object | None = None) -> bool:
        if self.smoke is not None:
            return True  # The one-shot transport claims its own authorization.
        official = self.client is not None and str(self.client.base_url).rstrip('/') == DESTINATION.removesuffix('/chat/completions')
        if self._official_runtime and not official:
            raise ValueError('NVIDIA Runtime destination denied')
        estimated_input = 512 + len(json.dumps(messages, ensure_ascii=False).encode("utf-8"))
        bounded = provider_registry.take_qualified_attempt(model, estimated_input, expected_grant=expected_grant)
        if self._official_runtime and not bounded:
            raise PermissionError('NVIDIA Runtime generation grant required')
        if bounded and not official:
            raise ValueError("Qualified model destination denied")
        return bounded

    def _request_limits(self, *, stream: bool = False, bounded: bool = False) -> dict:
        if not bounded:
            return {}
        limits = {"max_tokens": MAX_OUTPUT_TOKENS}
        if stream and (self._official_runtime or (self.smoke is not None and self.smoke.request_usage)):
            limits['stream_options'] = {'include_usage': True}
        if self.smoke is not None:
            if self.smoke.no_thinking:
                limits["extra_body"] = {"chat_template_kwargs": {"enable_thinking": False}}
        return limits

    def _record_usage(self, usage) -> None:
        if usage is not None and (self.smoke is not None or self._official_runtime):
            counts = (usage.prompt_tokens, usage.completion_tokens, usage.total_tokens)
            if all(type(value) is int and value >= 0 for value in counts):
                lane = 'smoke' if self.smoke is not None else 'Runtime'
                logger.info('NVIDIA %s usage input=%s output=%s total=%s', lane, *counts)

    def _verify_response_model(self, reported: str, requested: str, *, log_match: bool = True,
                               bounded: bool = False) -> None:
        if bounded and reported != requested:
            raise ValueError("NVIDIA bounded response model mismatch")
        if log_match and (self.smoke is not None or (self._official_runtime and bounded)):
            lane = 'smoke' if self.smoke is not None else 'Runtime'
            logger.info('NVIDIA %s provider_reported=%s', lane, requested)

    def _client_for_attempt(self, checkpoint: Callable[[], None] | None) -> OpenAI:
        if self.client is None:
            raise RuntimeError("Hosted Runtime is disabled for this launch")
        if checkpoint is None:
            return self.client
        # A catalogue read may have blocked. Check again before starting inference.
        # The orchestrator owns managed retries so every attempt encounters a checkpoint.
        checkpoint()
        return self.client.with_options(max_retries=0)


def sample_qualification(probe: QualificationProbe, checkpoint: Callable[[], None], *,
                         upstream: httpx.BaseTransport | None = None) -> QualificationEvidence:
    """Runtime's isolated one-shot dispatcher; never install this client globally."""
    messages = probe.messages()

    def authorized() -> bool:
        checkpoint()
        return probe.authorized()

    smoke = NvidiaSmokeTransport(
        upstream if upstream is not None else httpx.HTTPTransport(retries=0, trust_env=False),
        owner_authorized=authorized, public_messages_digest=message_digest(messages),
        expires_at=time.monotonic() + 30, model=probe.model_id, no_thinking=probe.no_thinking,
        message_roles=tuple(message['role'] for message in messages), bounded_json_response=True,
    )
    with smoke:
        provider = LLMProvider(smoke=smoke, qualification=True)
        with provider.client.with_options(timeout=20) as client:
            started = time.monotonic()
            try:
                response = client.chat.completions.create(model=probe.model_id, messages=messages,
                                                          extra_headers={'Accept-Encoding': 'identity'},
                                                          **provider._request_limits(bounded=True))
            except APIStatusError as exc:
                probe.http_status = exc.status_code
                raise RuntimeError('Qualification provider rejected request') from None
            elapsed_ms = (time.monotonic() - started) * 1000
    provider._verify_response_model(response.model, probe.model_id, bounded=True)
    checkpoint()
    if (len(response.choices) != 1 or response.choices[0].finish_reason != 'stop'
            or response.choices[0].message.role != 'assistant' or response.choices[0].message.tool_calls
            or response.choices[0].message.function_call or response.choices[0].message.refusal):
        raise ValueError('Qualification response did not complete as plain assistant text')
    content = response.choices[0].message.content
    usage = response.usage
    return QualificationEvidence(probe.model_id, response.model, content or '', elapsed_ms,
                                 usage.completion_tokens if usage else None,
                                 usage.prompt_tokens if usage else None, usage.total_tokens if usage else None)


llm_provider = LLMProvider()
