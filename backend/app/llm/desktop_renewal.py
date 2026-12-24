"""Fixed one-shot broker renewal. Neither the Test worker nor the HTTP API mounts this."""
import json
import re
from threading import Lock
from time import monotonic, time

import httpx
from pydantic import BaseModel, ConfigDict, Field

from app.llm.hosted_conversation import BOLT_MODEL
from app.llm.nvidia_smoke import DESTINATION, MAX_OUTPUT_TOKENS, NvidiaSmokeTransport, message_digest
from app.providers.catalogue import QualificationObservation
from app.providers.hosted_evidence import reviewed_bolt_route
from app.providers.models import ProviderCapability
from app.providers.qualification import PROMPT, QualificationEvidence, QualificationProbe, valid_measured_usage
from app.providers.qualification_operator import RECHECK_AFTER_SECONDS


class _Receipt(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, frozen=True)
    release: str = Field(pattern='^[a-f0-9]{40}$')
    model: str
    reserved: int
    verified: int
    latency_ms: float = Field(gt=0, le=30000)
    prompt: int = Field(ge=1, le=4096)
    output: int = Field(ge=1, le=MAX_OUTPUT_TOKENS)


def _reservation(release, started):
    return f'bolt-renewal-v1:{release}:{BOLT_MODEL}:{started}'.encode()


def admit(root, release, read):
    """Read both records from the broker's protected store; not a conversation grant."""
    entry = reviewed_bolt_route(root)
    receipt = _Receipt.model_validate_json(read('passed'))
    now = time()
    if (receipt.release != release or receipt.model != entry.id or entry.id != BOLT_MODEL
            or read('reserved') != _reservation(release, receipt.reserved)
            or not receipt.reserved <= receipt.verified <= receipt.reserved + 30
            or not receipt.verified <= now < receipt.verified + RECHECK_AFTER_SECONDS):
        raise ValueError('Renewal unavailable')
    observation = QualificationObservation(verified_at=receipt.verified, latency_ms=receipt.latency_ms,
                                           capabilities=(ProviderCapability.CHAT,))
    return entry.model_copy(update={'observations': (observation,)})


def check_runtime(root):
    """Local readiness only. Require the real qualification graph to stop at dispatch."""
    from app.mission.controller import mission_controller

    if reviewed_bolt_route(root).id != BOLT_MODEL:
        raise PermissionError('Route unavailable')
    reached = 0

    def deny(checkpoint):
        nonlocal reached
        checkpoint()
        reached += 1
        raise PermissionError('No live authorization')

    probe = QualificationProbe(BOLT_MODEL, lambda: True)
    probe.broker_dispatch = deny
    try:
        mission_controller.run_qualification(probe, PROMPT, MAX_OUTPUT_TOKENS)
    except RuntimeError:
        if reached == 1 and probe.evidence is None:
            return
        raise
    finally:
        probe.broker_dispatch = None
    raise RuntimeError('Expected a denied dispatch')


def renew(root, release, create, credential, active, deadline, upstream):
    """create must be durable, atomic and insert-only, including across restarts."""
    from app.mission.controller import mission_controller

    def authorized():
        return active() is True and monotonic() < deadline

    if (not re.fullmatch('[0-9a-f]{40}', release) or not monotonic() < deadline <= monotonic() + 30
            or not authorized() or reviewed_bolt_route(root).id != BOLT_MODEL):
        raise PermissionError('Renewal denied')
    probe = QualificationProbe(BOLT_MODEL, authorized)
    messages = probe.messages()
    started = int(time())
    create('reserved', _reservation(release, started))

    spent = Lock()

    def dispatch(checkpoint):
        if not spent.acquire(blocking=False):
            raise PermissionError('Renewal already attempted')

        def allowed():
            checkpoint()
            return authorized()

        if not allowed():
            raise PermissionError('Renewal revoked')
        key = credential()
        if not isinstance(key, str) or not re.fullmatch(r'[!-~]{1,1024}', key):
            raise PermissionError('Credential unavailable')
        before = monotonic()
        transport = NvidiaSmokeTransport(upstream, owner_authorized=allowed, expires_at=deadline,
                                          public_messages_digest=message_digest(messages), model=BOLT_MODEL,
                                          bounded_json_response=True)
        with httpx.Client(transport=transport, follow_redirects=False, trust_env=False, timeout=15) as client:
            response = client.post(DESTINATION, headers={'Authorization': f'Bearer {key}', 'Accept-Encoding': 'identity'},
                                   json={'messages': messages, 'model': BOLT_MODEL, 'max_tokens': MAX_OUTPUT_TOKENS})
            if response.status_code != 200 or not allowed():
                raise ValueError('Renewal unavailable')
            data = json.loads(response.content)
        choice, = data['choices']
        message = choice['message']
        usage = data['usage']
        if (data.get('error') is not None or data['model'] != BOLT_MODEL or choice['finish_reason'] != 'stop'
                or choice['index'] != 0 or message['role'] != 'assistant' or message['content'].strip() != '42'
                or any(message.get(k) for k in ('refusal', 'tool_calls', 'function_call'))):
            raise ValueError('Renewal response denied')
        sample = QualificationEvidence(BOLT_MODEL, data['model'], '42', (monotonic() - before) * 1000,
                                       usage['completion_tokens'], usage['prompt_tokens'], usage['total_tokens'])
        if not valid_measured_usage(sample):
            raise ValueError('Renewal usage denied')
        return sample

    probe.broker_dispatch = dispatch
    try:
        sample = mission_controller.run_qualification(probe, PROMPT, MAX_OUTPUT_TOKENS)
    finally:
        probe.broker_dispatch = None
    receipt = _Receipt(release=release, model=BOLT_MODEL, reserved=started, verified=int(time()),
                       latency_ms=sample.total_latency_ms, prompt=sample.prompt_tokens, output=sample.completion_tokens)
    if not authorized() or not started <= receipt.verified <= started + 30:
        raise PermissionError('Renewal expired')
    create('passed', receipt.model_dump_json().encode())
