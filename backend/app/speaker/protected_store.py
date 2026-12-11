"""Local speaker templates; the desktop must supply an OS-protected key before use."""
import json
import os
import stat
import tempfile
from math import isfinite
from pathlib import Path
from threading import RLock

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import TypeAdapter

from app.speaker.models import SpeakerProfile, SpeakerRole

_FORMAT = b'JARVIS-SPEAKER\x01'
_MAX_BYTES = 256 * 1024
_PROFILES = TypeAdapter(list[SpeakerProfile])


class ProtectedProfileStore:
    """One app-owned writer. No default path, key file, legacy reads or migrations."""

    def __init__(self, path: Path, key: bytes):
        if type(key) is not bytes or len(key) != 32:
            raise PermissionError('Speaker storage key unavailable')
        self._path = path
        self._cipher = AESGCM(key)
        self._lock = RLock()
        self._load()

    def _require_private_directory(self) -> None:
        parent = self._path.parent
        info = parent.lstat()
        if (not self._path.is_absolute() or parent.resolve() != parent or not stat.S_ISDIR(info.st_mode)
                or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700):
            raise PermissionError('Speaker storage directory is not private')

    @staticmethod
    def _validate(profiles: list[SpeakerProfile]) -> None:
        if (len(profiles) > 16 or len({row.id for row in profiles}) != len(profiles)
                or sum(row.role is SpeakerRole.OWNER for row in profiles) > 1):
            raise ValueError('Invalid speaker profile inventory')
        for row in profiles:
            count = row.metadata.get('sample_count')
            if (row.role is SpeakerRole.UNKNOWN or not 0 < row.confidence_threshold <= 1
                    or not 0 < len(row.id) <= 64 or not row.name.strip() or len(row.name) > 80
                    or not 0 < len(row.embedding) <= 1024 or not all(map(isfinite, row.embedding))
                    or not any(row.embedding) or set(row.metadata) - {'sample_count'}
                    or ('sample_count' in row.metadata and (type(count) is not int or not 3 <= count <= 5))):
                raise ValueError('Invalid speaker template')

    def _load(self) -> list[SpeakerProfile]:
        self._require_private_directory()
        try:
            fd = os.open(self._path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return []
        except OSError:
            raise PermissionError('Speaker storage unavailable') from None
        with os.fdopen(fd, 'rb') as source:
            info = os.fstat(source.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
                    or stat.S_IMODE(info.st_mode) != 0o600 or info.st_size > _MAX_BYTES):
                raise PermissionError('Speaker storage is not private')
            raw = source.read(_MAX_BYTES + 1)
        try:
            if len(raw) > _MAX_BYTES or not raw.startswith(_FORMAT):
                raise ValueError
            encrypted = raw[len(_FORMAT):]
            profiles = _PROFILES.validate_json(self._cipher.decrypt(encrypted[:12], encrypted[12:], _FORMAT))
            self._validate(profiles)
            return profiles
        except (InvalidTag, ValueError):
            raise PermissionError('Speaker storage could not be verified') from None

    def _save(self, profiles: list[SpeakerProfile]) -> None:
        self._validate(profiles)
        nonce = os.urandom(12)
        data = _FORMAT + nonce + self._cipher.encrypt(nonce, _PROFILES.dump_json(profiles), _FORMAT)
        if len(data) > _MAX_BYTES:
            raise ValueError('Speaker storage exceeds limit')
        with tempfile.NamedTemporaryFile(dir=self._path.parent, prefix='.speaker-', delete=False) as target:
            temporary = Path(target.name)
            try:
                target.write(data)
                target.flush()
                os.fsync(target.fileno())
                os.replace(temporary, self._path)
            finally:
                temporary.unlink(missing_ok=True)

    @property
    def profiles(self) -> list[SpeakerProfile]:
        with self._lock:
            return self._load()

    def get_owner(self) -> SpeakerProfile | None:
        return next((row for row in self.profiles if row.role is SpeakerRole.OWNER), None)

    def add(self, profile: SpeakerProfile) -> None:
        with self._lock:
            self._save([*self._load(), profile])

    def remove(self, profile_id: str) -> bool:
        with self._lock:
            profiles = self._load()
            remaining = [row for row in profiles if row.id != profile_id]
            if len(remaining) == len(profiles):
                return False
            self._save(remaining)
            return True
