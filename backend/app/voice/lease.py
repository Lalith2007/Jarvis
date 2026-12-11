"""Small local lease protocol shared with the private Studio process.

Only metadata is written. An exclusive kernel lock keeps the lease live and
is released on owner EOF or process death, even if the marker survives.
"""

import fcntl
import json
import os
import re
import secrets
import stat
from pathlib import Path
from time import monotonic

_MAX_BYTES = 512
_FLAGS = os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


def _directory(directory: Path) -> None:
    info = directory.lstat()
    if (not directory.is_absolute() or directory.resolve() != directory
            or not stat.S_ISDIR(info.st_mode) or info.st_mode & 0o077 or info.st_uid != os.geteuid()):
        raise ValueError


def _check_file(fd: int) -> None:
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o600:
        raise ValueError


class Lease:
    def __init__(self, directory: Path, binding: str, socket: tuple[int, int, int], expires: float):
        self.id = secrets.token_hex(32)
        self.path = directory / f'{self.id}.lease'
        self.fd = None
        try:
            _directory(directory)
            self.fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _FLAGS, 0o600)
            _check_file(self.fd)
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            raw = json.dumps([binding, list(socket), expires], separators=(',', ':')).encode()
            if len(raw) > _MAX_BYTES or os.write(self.fd, raw) != len(raw):
                raise ValueError
        except (OSError, ValueError):
            self.close()
            raise PermissionError('Could not provision conditioning lease') from None

    def close(self) -> None:
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None
            try:
                self.path.unlink(missing_ok=True)
            except OSError:
                pass  # The released lock invalidates the marker even if unlink fails.

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def require_active_lease(directory: Path, id: str, binding: str, socket: tuple[int, int, int]) -> float:
    try:
        _directory(directory)
        if not re.fullmatch(r'[0-9a-f]{64}', id):
            raise ValueError
        with os.fdopen(os.open(directory / f'{id}.lease', os.O_RDONLY | _FLAGS), 'rb') as file:
            _check_file(file.fileno())
            raw = file.read(_MAX_BYTES + 1)
            if len(raw) > _MAX_BYTES:
                raise ValueError
            approved, instance, expires = json.loads(raw)
            if approved != binding or instance != list(socket) or not 0 < expires - monotonic() <= 900:
                raise ValueError
            try:
                fcntl.flock(file.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                return expires
            raise ValueError  # A file without a live writer lock is not a grant.
    except (OSError, ValueError, TypeError):
        raise PermissionError('Conditioning lease unavailable') from None
