"""ProfileStore — JSON-backed speaker profile persistence."""
from __future__ import annotations

import json
import logging
from pathlib import Path

from app.speaker.models import SpeakerProfile, SpeakerRole

logger = logging.getLogger(__name__)

DEFAULT_PATH = Path.home() / ".jarvis" / "speaker_profiles.json"


class ProfileStore:
    def __init__(self, path: Path = DEFAULT_PATH):
        self._path = path
        self._profiles: list[SpeakerProfile] = []
        self._load()

    def _load(self):
        if self._path.exists():
            try:
                data = json.loads(self._path.read_text())
                self._profiles = [SpeakerProfile(**p) for p in data]
            except Exception as e:
                logger.error(f"Failed to load speaker profiles: {e}")
                self._profiles = []
        else:
            self._profiles = []

    def _save(self):
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(
            json.dumps([p.model_dump(mode="json") for p in self._profiles], indent=2)
        )

    @property
    def profiles(self) -> list[SpeakerProfile]:
        return list(self._profiles)

    def add(self, profile: SpeakerProfile):
        self._profiles.append(profile)
        self._save()

    def remove(self, profile_id: str) -> bool:
        before = len(self._profiles)
        self._profiles = [p for p in self._profiles if p.id != profile_id]
        if len(self._profiles) < before:
            self._save()
            return True
        return False

    def get_by_id(self, profile_id: str) -> SpeakerProfile | None:
        return next((p for p in self._profiles if p.id == profile_id), None)

    def get_owner(self) -> SpeakerProfile | None:
        return next((p for p in self._profiles if p.role == SpeakerRole.OWNER), None)

    def update(self, profile: SpeakerProfile):
        for i, p in enumerate(self._profiles):
            if p.id == profile.id:
                self._profiles[i] = profile
                self._save()
                return
