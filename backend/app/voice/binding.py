"""Opt-in startup pins for the reviewed, privately provisioned Studio overlay."""

import hashlib
import hmac
import os
import stat
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from pydantic import ConfigDict, Field

from app.mcp.transport import StdioMCPTransport, stdio_config_digest
from app.voice.contracts import BindingDigest, ProfileId, VoiceInput


class Manifest(VoiceInput):
    model_config = ConfigDict(strict=True, extra='forbid', frozen=True)

    profile_id: ProfileId
    voice: Literal['Jarvis2']
    engine: Literal['omnivoice']
    reference_sha256: BindingDigest = Field(repr=False)
    checkpoint: str
    transcript: str = Field(min_length=1, max_length=8000, repr=False)


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _require_private_directory(path: Path) -> None:
    if not path.is_absolute() or path.parent.resolve() != path.parent:
        raise ValueError
    directory = path.parent.lstat()
    if not stat.S_ISDIR(directory.st_mode) or directory.st_mode & 0o077 or directory.st_uid != os.geteuid():
        raise ValueError


def _socket_identity(path: Path) -> tuple[int, int, int]:
    _require_private_directory(path)
    info = path.lstat()
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.geteuid():
        raise ValueError
    return info.st_dev, info.st_ino, info.st_ctime_ns


def _transport_digest(transport: StdioMCPTransport) -> str:
    return stdio_config_digest(transport.command, transport.args, transport.cwd, transport.env)


def _read_manifest(path: Path) -> bytes:
    _require_private_directory(path)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as file:
        info = os.fstat(file.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o400 or not 0 < info.st_size <= 32_768):
            raise ValueError
        data = file.read(32_769)
        if len(data) != info.st_size:
            raise ValueError
        return data


@dataclass(frozen=True)
class Jarvis2Binding:
    profile_id: str
    digest: str = field(repr=False)
    _manifest: Path = field(repr=False)
    _socket: Path = field(repr=False)
    _socket_id: tuple[int, int, int]
    _transport_pin: str = field(repr=False)

    @classmethod
    def from_provision(cls, client) -> 'Jarvis2Binding | None':
        # These pins are passed at backend startup by the trusted local launcher,
        # not read from the MCP catalogue, renderer, HTTP, or an owner message.
        digest = os.environ.get('JARVIS2_MANIFEST_SHA256')
        pin = os.environ.get('JARVIS2_MCP_SHA256')
        if digest is None and pin is None:
            return None
        transport = client.transport
        try:
            if (client.server_identity != ('OmniVoice Studio', '1.27.2')
                    or type(transport) is not StdioMCPTransport or not transport.env or not digest or not pin
                    or transport.launch_digest != pin or not hmac.compare_digest(_transport_digest(transport), pin)
                    or not Path(transport.command).is_absolute() or not Path(transport.cwd or '').is_absolute()):
                raise ValueError
            env = transport.env
            socket = Path(env['OMNIVOICE_JARVIS_SOCKET'])
            manifest = Path(env['OMNIVOICE_JARVIS_BINDING_FILE'])
            if ('OMNIVOICE_API_URL' in env
                    or not env['OMNIVOICE_JARVIS_TOKEN'].isascii() or len(env['OMNIVOICE_JARVIS_TOKEN']) != 64):
                raise ValueError
            socket_id = _socket_identity(socket)
            data = _read_manifest(manifest)
            if not hmac.compare_digest(_digest(data), digest or ''):
                raise ValueError
            reviewed = Manifest.model_validate_json(data)
            checkpoint = Path(reviewed.checkpoint)
            if (not reviewed.transcript.strip()
                    or checkpoint.name != 'c5fdb5ccb189668d56333f77ba2629f4cd7535f4'
                    or not checkpoint.is_absolute() or not checkpoint.is_dir()
                    or env.get('OMNIVOICE_MODEL') != reviewed.checkpoint):
                raise ValueError
            return cls(reviewed.profile_id, digest, manifest, socket, socket_id, pin)
        except (KeyError, OSError, RuntimeError, ValueError, TypeError):
            raise PermissionError('Guarded Jarvis2 provisioning unavailable') from None

    def open_lease(self, expires: float):
        from app.voice.lease import Lease

        return Lease(self._manifest.parent, self.digest, self._socket_id, expires)

    def require_current(self, client) -> None:
        try:
            if (client.server_identity != ('OmniVoice Studio', '1.27.2')
                    or type(client.transport) is not StdioMCPTransport
                    or client.transport.launch_digest != self._transport_pin
                    or not hmac.compare_digest(_transport_digest(client.transport), self._transport_pin)
                    or os.environ.get('JARVIS2_MCP_SHA256') != self._transport_pin
                    or os.environ.get('JARVIS2_MANIFEST_SHA256') != self.digest
                    or _socket_identity(self._socket) != self._socket_id
                    or not hmac.compare_digest(_digest(_read_manifest(self._manifest)), self.digest)):
                raise ValueError
        except (OSError, RuntimeError, ValueError, TypeError):
            raise PermissionError('Guarded Jarvis2 provisioning changed') from None
