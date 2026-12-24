"""Only loaded by the release-pinned native executable after native consent."""
import ctypes
import os
import select
import socket
from secrets import token_hex
import sys
from pathlib import Path
from time import monotonic

import httpx

from app.capabilities.builtin import register_builtins
from app.llm.desktop_renewal import admit, renew
from app.llm.hosted_broker_ipc import _check_channel, serve_broker
from app.llm.hosted_conversation import BOLT_MODEL, HostedConversation
from app.providers.registry import ProviderRegistry


class BrokerItems:
    """Native symbols live in the broker executable, not a loadable plugin."""

    def __init__(self):
        native = ctypes.CDLL(None)
        self._read = native.broker_read
        self._insert = native.broker_insert
        for function in (self._read, self._insert):
            function.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_int]
            function.restype = ctypes.c_int

    def create(self, name: str, value: bytes) -> None:
        if self._insert({'reserved': 1, 'passed': 2}[name], value, len(value)) != 0:
            raise PermissionError('Protected record unavailable')

    def read(self, name: str) -> bytes:
        buffer = ctypes.create_string_buffer(1024)
        try:
            length = self._read({'credential': 0, 'reserved': 1, 'passed': 2}[name], buffer, len(buffer))
            if not 0 < length <= len(buffer):
                raise PermissionError('Protected item unavailable')
            return buffer[:length]
        finally:
            ctypes.memset(buffer, 0, len(buffer))

    def credential(self) -> str:
        return self.read('credential').decode('ascii')


def serve_native_chat(release: str, root: Path, channel: socket.socket) -> None:
    """Only after a separate native opt-in. Neither the key nor evidence crosses the socket."""
    if os.environ.get('JARVIS_DESKTOP_LOCAL_ONLY') != '1':
        raise PermissionError('Expected an isolated desktop broker')
    _check_channel(channel)
    items = BrokerItems()
    entry = admit(root, release, items.read)
    # Pinned Bolt-only release policy. This native decision is distinct from renewal.
    free_only_grant = ctypes.CDLL(None).broker_begin_chat() == 1
    if not free_only_grant:
        raise PermissionError('Separate native authorization required')
    registry = ProviderRegistry.for_hosted_observation(entry)
    owner = token_hex(32)

    def credential():
        if admit(root, release, items.read) != entry:
            raise PermissionError('Qualification changed')
        return items.credential()

    with HostedConversation(registry, upstream=httpx.HTTPTransport(retries=0, trust_env=False),
                            credential=credential, owner=owner, model=BOLT_MODEL, minutes=15, requests=10,
                            free_entitlement=free_only_grant, paid_overage_disabled=free_only_grant,
                            scope_a_passed=entry.id == BOLT_MODEL) as broker:
        serve_broker(channel, owner=owner, broker=broker, announce=True)


def check_native_runtime(root: Path) -> None:
    from app.llm.desktop_renewal import check_runtime
    from desktop_backend import prepare_local_state

    if os.environ.get('JARVIS_DESKTOP_LOCAL_ONLY') != '1' or select.select([sys.stdin], [], [], 0)[0]:
        raise PermissionError('No owner channel')
    prepare_local_state()
    register_builtins()
    check_runtime(root)


def run_native_renewal(release: str, root: Path, deadline: float) -> None:
    from desktop_backend import prepare_local_state

    def active():
        return monotonic() < deadline and not select.select([sys.stdin], [], [], 0)[0]

    if os.environ.get('JARVIS_DESKTOP_LOCAL_ONLY') != '1' or not active():
        raise PermissionError('No owner channel')
    items = BrokerItems()
    prepare_local_state()
    register_builtins()
    with httpx.HTTPTransport(retries=0, trust_env=False) as upstream:
        renew(root, release, items.create, items.credential, active, deadline, upstream)
