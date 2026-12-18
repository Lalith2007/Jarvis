"""Synthetic signed-parent harness only. Never stage in a J.A.R.V.I.S. package."""
import json
import os
from pathlib import Path

import httpx

from app.llm import desktop_renewal as renewal
from app.llm.real_adapter import BrokerItems, run_native_renewal as run
from app.llm.nvidia_smoke import DESTINATION
from app.providers.catalogue import CatalogueEntry


def run_native_renewal(release: str, root: Path, deadline: float):
    assert 'NVIDIA_API_KEY' not in os.environ and 'PYTHONPATH' not in os.environ
    calls = []

    def reply(request):
        assert request.headers['authorization'] == 'Bearer synthetic'
        assert str(request.url) == DESTINATION and request.method == 'POST'
        assert json.loads(request.content)['model'] == renewal.BOLT_MODEL
        assert BrokerItems().read('reserved')
        calls.append(True)
        return httpx.Response(200, json={
            'model': renewal.BOLT_MODEL, 'usage': {'prompt_tokens': 41, 'completion_tokens': 3, 'total_tokens': 44},
            'choices': [{'index': 0, 'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': '42'}}],
        })

    renewal.reviewed_bolt_route = lambda _: CatalogueEntry(id=renewal.BOLT_MODEL, discovered_at=1)
    httpx.HTTPTransport = lambda **kwargs: httpx.MockTransport(reply)
    run(release, root, deadline)
    assert renewal.admit(root, release, BrokerItems().read).observations
    assert calls == [True]
    (root / 'verified').touch(exist_ok=False)
