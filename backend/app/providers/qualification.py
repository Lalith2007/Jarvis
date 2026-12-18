"""Finite zero-cost qualification scheduling; no network or provider client here."""
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from threading import Lock
from time import time

from app.providers.catalogue import CatalogueEntry
from app.providers.models import ProviderCapability
from app.providers.registry import ProviderRegistry

# Only ordinary text chat is verified by this test, never reasoning/tools/vision.
PROMPT = 'Return only the result of 21 plus 21 as digits.'
MAX_OUTPUT_TOKENS = 128
SYSTEM_PROMPT = 'Follow the synthetic test instruction. Do not explain your answer.'
CONVERSATION_V1 = (
    ('Use BLUE as the color for this conversation. Reply only OK.', 'OK'),
    ('Which color did I give you? Reply with the color only.', 'BLUE'),
    ('Change the color to GREEN. Reply only with the new color.', 'GREEN'),
)


@dataclass(frozen=True)
class QualificationEvidence:
    requested_model: str
    reported_model: str
    text: str
    total_latency_ms: float
    completion_tokens: int | None
    prompt_tokens: int | None = None
    total_tokens: int | None = None


@dataclass
class QualificationProbe:
    model_id: str
    authorized: Callable[[], bool]
    evidence: QualificationEvidence | None = None
    no_thinking: bool = False
    step: int = 0
    http_status: int | None = None
    broker_dispatch: Callable[[Callable[[], None]], QualificationEvidence] | None = None

    @property
    def prompt(self) -> str:
        if not 0 <= self.step <= len(CONVERSATION_V1):
            raise ValueError('Unknown qualification step')
        return CONVERSATION_V1[self.step - 1][0] if self.step else PROMPT

    def messages(self) -> list[dict]:
        result = [{'role': 'system', 'content': SYSTEM_PROMPT}]
        for user, assistant in CONVERSATION_V1[:max(0, self.step - 1)]:
            result.extend(({'role': 'user', 'content': user}, {'role': 'assistant', 'content': assistant}))
        result.append({'role': 'user', 'content': self.prompt})
        return result

    def passed_conversation(self, sample: QualificationEvidence) -> bool:
        return (1 <= self.step <= len(CONVERSATION_V1) and sample.requested_model == sample.reported_model == self.model_id
                and sample.text.strip() == CONVERSATION_V1[self.step - 1][1]
                and valid_measured_usage(sample))


def valid_measured_usage(sample: QualificationEvidence) -> bool:
    prompt, output, total = sample.prompt_tokens, sample.completion_tokens, sample.total_tokens
    return (all(type(n) is int for n in (prompt, output, total)) and 1 <= prompt <= 4096
            and 1 <= output <= MAX_OUTPUT_TOKENS and total == prompt + output)


class StandingQualification:
    """Trusted operator configuration. Each exact identity is attempted at most once per budget."""

    def __init__(self, *, expires_at: float, requests: int, generation_requests_per_pass: int,
                 confirm_current_free_quota: Callable[[str], bool]):
        if (not time() < expires_at <= time() + 3600
                or type(requests) is not int or not 1 <= requests <= 64
                or type(generation_requests_per_pass) is not int or not 0 <= generation_requests_per_pass <= 10):
            raise ValueError('Invalid standing qualification budget')
        self._expires = expires_at
        self._remaining = requests
        self._generation_grant = generation_requests_per_pass
        self._confirm_free = confirm_current_free_quota
        self._lock = Lock()
        self._attempted: set[str] = set()


    def evaluate(self, registry: ProviderRegistry, candidates: Iterable[CatalogueEntry], *,
                 run_runtime_mission: Callable[[str, str, int], QualificationEvidence]) -> dict[str, str]:
        """Only a trusted Runtime-backed mission dispatcher may be injected by the operator."""
        if not self._lock.acquire(blocking=False):
            return {}
        try:
            return self._evaluate(registry, candidates, run_runtime_mission)
        finally:
            self._lock.release()

    def _evaluate(self, registry: ProviderRegistry, candidates: Iterable[CatalogueEntry],
                  run_runtime_mission: Callable[[str, str, int], QualificationEvidence]) -> dict[str, str]:
        outcomes = {}
        for reviewed in candidates:
            if self._remaining == 0 or time() >= self._expires:
                break
            current = registry.discovered().get(reviewed.id)
            if (current is not reviewed or not reviewed.available or reviewed.id in self._attempted
                    or registry.legacy_exact_id(reviewed.id) != reviewed.id):
                continue
            try:
                free = self._confirm_free(reviewed.id)
            except Exception:
                free = False
            if (free is not True or time() >= self._expires
                    or registry.discovered().get(reviewed.id) is not reviewed):
                continue
            self._remaining -= 1
            self._attempted.add(reviewed.id)
            try:
                sample = run_runtime_mission(reviewed.id, PROMPT, MAX_OUTPUT_TOKENS)
                if (sample.requested_model != reviewed.id or sample.reported_model != reviewed.id
                        or sample.text.strip() != '42' or type(sample.completion_tokens) is not int
                        or not 1 <= sample.completion_tokens <= MAX_OUTPUT_TOKENS):
                    outcomes[reviewed.id] = 'failed_evidence'
                    continue
                # Do not mint a production grant if quota has changed since the probe.
                if self._confirm_free(reviewed.id) is not True:
                    outcomes[reviewed.id] = 'quota_unconfirmed'
                    continue
                registry.qualify(reviewed, verified_capabilities=frozenset({ProviderCapability.CHAT}),
                                 latency_ms=sample.total_latency_ms, expires_at=self._expires,
                                 request_budget=self._generation_grant, owner_authorized=True,
                                 require_current_snapshot=True)
                outcomes[reviewed.id] = 'qualified_chat' if self._generation_grant else 'observed_chat'
            except Exception:
                outcomes[reviewed.id] = 'failed'
        return outcomes
