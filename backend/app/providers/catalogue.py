"""Validated NVIDIA catalogue facts; never a source of generation authority."""
import json
import os
import stat
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.providers.models import ProviderCapability

MAX_BYTES = 2_000_000
ModelID = Annotated[str, StringConstraints(pattern=r"^(?:[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}/)?[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$")]
Label = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$")]


class QualificationObservation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    verified_at: int = Field(strict=True, ge=1)
    capabilities: tuple[ProviderCapability, ...]
    latency_ms: float = Field(gt=0, le=300_000)


class CatalogueEntry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: ModelID
    provider: Literal["nvidia"] = "nvidia"
    family: Label | None = None
    version: Label | None = None
    declared_capabilities: tuple[ProviderCapability, ...] = ()
    context_window: int | None = Field(default=None, strict=True, ge=1, le=10_000_000)
    discovered_at: int = Field(strict=True, ge=1)
    available: bool = True
    observations: tuple[QualificationObservation, ...] = Field(default=(), max_length=4)


def parse_models(raw: bytes | bytearray, now: int) -> dict[str, CatalogueEntry]:
    if len(raw) > MAX_BYTES:
        raise ValueError("Catalogue exceeds limit")
    payload = json.loads(raw)
    if not isinstance(payload, dict) or payload.get("has_more", False) is not False:
        raise ValueError("Catalogue is not a complete snapshot")
    rows = payload["data"]
    if not isinstance(rows, list) or not rows or len(rows) > 4096:
        raise ValueError("Invalid catalogue list")
    out = {}
    known = {cap.value: cap for cap in ProviderCapability}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid catalogue row")
        caps = row.get("capabilities")
        declared = tuple(sorted({known[x] for x in caps if isinstance(x, str) and x in known})) if isinstance(caps, list) else ()
        entry = CatalogueEntry(id=row["id"], family=row.get("family"), version=row.get("version"),
                               context_window=row.get("context_window"), declared_capabilities=declared,
                               discovered_at=now)
        if entry.id in out:
            raise ValueError("Duplicate model ID")
        out[entry.id] = entry
    return out


def _private_directory(path: Path) -> None:
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PermissionError("Catalogue directory is not private")


def save_catalogue(path: Path, entries: dict[str, CatalogueEntry]) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    _private_directory(path.parent)
    data = json.dumps([entry.model_dump(mode="json") for entry in entries.values()]).encode()
    if len(data) > MAX_BYTES:
        raise ValueError("Catalogue exceeds limit")
    with NamedTemporaryFile(dir=path.parent, delete=False) as file:
        temp = Path(file.name)
        try:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
            file.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def load_catalogue(path: Path) -> dict[str, CatalogueEntry]:
    _private_directory(path.parent)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise PermissionError("Catalogue file is not private")
        raw = file.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Catalogue exceeds limit")
    entries = [CatalogueEntry.model_validate(row) for row in json.loads(raw)]
    out = {entry.id: entry for entry in entries}
    if len(entries) != len(out):
        raise ValueError("Duplicate cached model ID")
    return out
