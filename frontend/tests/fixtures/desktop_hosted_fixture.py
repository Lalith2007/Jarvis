"""Explicit packaged Test mode only. No provider, Keychain, or external connection."""
import json
import os
import socket
import sys
from time import sleep, time

import httpx

from app.llm.hosted_broker_ipc import serve_broker
from app.llm.hosted_conversation import BOLT_MODEL, HostedConversation
from app.providers.catalogue import CatalogueEntry
from app.providers.models import ProviderCapability
from app.providers.registry import ProviderRegistry


class Reply(httpx.SyncByteStream):
    def __init__(self, text: str, slow: bool, partial: bool):
        self.text, self.slow, self.partial = text, slow, partial

    def __iter__(self):
        for part in (self.text[:8], self.text[8:]):
            yield _packet(choices=[{'delta': {'content': part}, 'finish_reason': None}])
            if self.slow:
                sleep(5)
        yield _packet(choices=[{'delta': {}, 'finish_reason': 'stop'}])
        yield _packet(choices=[], usage=dict(prompt_tokens=12, completion_tokens=6, total_tokens=18))
        if not self.partial:
            yield b'data: [DONE]\n\n'


def _packet(**values):
    return f'data: {json.dumps(dict(model=BOLT_MODEL, **values))}\n\n'.encode()


def upstream(request):
    if (request.headers['Authorization'] != 'Bearer child-only-test-value'
            or 'NVIDIA_API_KEY' in os.environ or 'JARVIS_API_TOKEN' in os.environ):
        raise ValueError('Mock credential isolation failed')
    messages = json.loads(request.content)['messages']
    text = messages[-1]['content'].lower()
    if text == 'stop the test worker.':
        os._exit(17)
    if text == 'which color?':
        answer = 'The color was blue.' if any(item == {'role': 'user', 'content': 'Use blue as the color.'}
                                              for item in messages[:-1]) else 'No color was saved.'
    elif text == 'use blue as the color.':
        answer = 'Blue recorded.'
    else:
        answer = 'This is an offline test reply.'
    return httpx.Response(200, stream=Reply(answer, text == 'take your time.', text == 'send a partial reply.'),
                          headers={'Content-Type': 'text/event-stream'})


if __name__ == '__main__':
    owner_id, fd = sys.argv[1:]
    now = int(time())
    registry = ProviderRegistry()
    registry.record_catalogue({BOLT_MODEL: CatalogueEntry(id=BOLT_MODEL, context_window=8192, discovered_at=now)})
    registry.qualify(registry.discovered()[BOLT_MODEL], verified_capabilities=frozenset({ProviderCapability.CHAT}),
                     latency_ms=1, expires_at=time() + 60, request_budget=0, owner_authorized=True)
    with socket.socket(fileno=int(fd)) as channel, HostedConversation(
        registry, upstream=httpx.MockTransport(upstream), credential=lambda: 'child-only-test-value', owner=owner_id,
        model=BOLT_MODEL, minutes=1, requests=10, scope_a_passed=True,
        free_entitlement=True, paid_overage_disabled=True,
    ) as broker:
        serve_broker(channel, owner=owner_id, broker=broker, announce=True)
