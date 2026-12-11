"""Private lifecycle receipts, not executable checkpoints or conversation history."""

import logging
import os
import stat
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, UUID4

from app.config.settings import BASE_DIR, DESKTOP_STATE
from app.mission.models import Mission, MissionStatus

logger = logging.getLogger(__name__)
_SETTLED = {MissionStatus.COMPLETED, MissionStatus.FAILED, MissionStatus.CANCELLED, MissionStatus.INTERRUPTED}
_MAX_RECEIPT_BYTES = 2048
_SETTLED_RETENTION = timedelta(days=7)


class MissionReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal[1]
    id: UUID4
    session_id: UUID4
    status: MissionStatus
    updated_at: datetime


class MissionStore:
    def __init__(self, root: Path | None = None):
        self.root = root if root is not None else (DESKTOP_STATE or BASE_DIR / "data") / "mission-receipts-v1"

    def _private_root(self) -> bool:
        info = self.root.lstat()
        return stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and info.st_mode & 0o077 == 0

    def _write(self, receipt: MissionReceipt) -> None:
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not self._private_root():
            raise PermissionError("Mission receipt directory is not private")
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.root, delete=False) as file:
            temporary = Path(file.name)
            try:
                file.write(receipt.model_dump_json())
                file.close()
                temporary.replace(self.root / f"{receipt.id}.json")
            finally:
                temporary.unlink(missing_ok=True)

    def checkpoint(self, mission: Mission) -> None:
        if mission.session_id is None:
            return
        try:
            receipt = MissionReceipt(version=1, id=mission.id, session_id=mission.session_id,
                                     status=mission.status, updated_at=mission.updated_at)
        except ValueError:
            return  # No valid owner identity, so leave no durable record.
        try:
            self._write(receipt)
        except OSError as exc:
            logger.warning("Mission receipt write failed (%s)", type(exc).__name__)

    def load(self, mission_id: str) -> MissionReceipt | None:
        try:
            if str(UUID(mission_id)) != mission_id or not self._private_root():
                return None
            fd = os.open(self.root / f"{mission_id}.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as file:
                info = os.fstat(file.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                    return None
                data = file.read(_MAX_RECEIPT_BYTES + 1)
            if len(data) > _MAX_RECEIPT_BYTES:
                return None
            receipt = MissionReceipt.model_validate_json(data)
            return receipt if str(receipt.id) == mission_id else None
        except (OSError, ValueError):
            return None

    def record_interruptions(self) -> int:
        """At startup, age out settled v1 receipts and mark unsettled ones interrupted."""
        if not self.root.exists() or not self._private_root():
            return 0
        count = 0
        for path in self.root.glob("*.json"):
            receipt = self.load(path.stem)
            if receipt is None:
                continue  # Leave malformed, legacy, symlink and foreign files untouched.
            now = datetime.now(receipt.updated_at.tzinfo)
            if receipt.status not in _SETTLED:
                receipt.status = MissionStatus.INTERRUPTED
                receipt.updated_at = now
                self._write(receipt)
                count += 1
            elif now - receipt.updated_at >= _SETTLED_RETENTION:
                path.unlink(missing_ok=True)
        return count


mission_store = MissionStore()
