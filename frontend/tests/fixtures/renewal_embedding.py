"""Synthetic signed-parent harness only. Never stage in a J.A.R.V.I.S. package."""
import ctypes
import json
import os
import socket
import subprocess
import sys
import threading
import uuid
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
    from app.llm.real_adapter import serve_native_chat

    def stream(request):
        assert str(request.url) == DESTINATION and request.headers['authorization'] == 'Bearer synthetic'
        body = json.loads(request.content)
        assert body['stream'] is True and body['max_tokens'] == 128 and body['model'] == renewal.BOLT_MODEL
        assert body['messages'] == [{'role': 'user', 'content': 'Give one synthetic word.'}]
        calls.append(True)
        packets = [{'choices': [{'delta': {'content': 'Delta'}, 'finish_reason': 'stop'}]},
                   {'choices': [], 'usage': {'prompt_tokens': 14, 'completion_tokens': 2, 'total_tokens': 16}}]
        wire = ''.join('data: ' + json.dumps(dict(packet, model=renewal.BOLT_MODEL)) + '\n\n' for packet in packets)
        return httpx.Response(200, text=wire + 'data: [DONE]\n\n', headers={'Content-Type': 'text/event-stream'})

    httpx.HTTPTransport = lambda **kwargs: httpx.MockTransport(stream)
    denied, other = socket.socketpair()
    with denied, other:
        try:
            serve_native_chat(release, root, denied)
        except PermissionError as exc:
            assert 'Separate native authorization' in str(exc)
        else:
            raise AssertionError('Renewal must not grant chat')
    ctypes.CDLL(None).mock_allow_chat()
    channel, peer = socket.socketpair()
    with channel, peer:
        command = ['python/bin/python3.11', '-E', '-s', '-B', '-m', 'app.llm.desktop_hosted', str(peer.fileno())]
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, pass_fds=(peer.fileno(),)) as child:
            peer.close()
            thread = threading.Thread(target=serve_native_chat, args=(release, root, channel))
            thread.start()
            try:
                assert json.loads(child.stdout.readline()) == {'type': 'ready'}
                child.stdin.write(b'{"text":"Give one synthetic word."}\n')
                child.stdin.flush()
                assert json.loads(child.stdout.readline()) == {'type': 'chunk', 'content': 'Delta'}
                final = json.loads(child.stdout.readline())
                assert final['type'] == 'done' and uuid.UUID(final['mission']).version == 4
                print('Synthetic native transport mission:', final['mission'], file=sys.stderr)
            finally:
                child.stdin.close()
                thread.join(5)
                assert not thread.is_alive() and child.wait(timeout=5) == 0
    assert calls == [True, True]
    (root / 'verified').touch(exist_ok=False)
