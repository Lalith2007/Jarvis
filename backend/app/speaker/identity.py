"""VoiceIdentityManager — recognize, enroll, update, remove speaker profiles."""
from __future__ import annotations

import base64
import logging
import time
import uuid
from datetime import datetime

import numpy as np

from app.speaker.models import (
    EnrollmentRequest,
    RecognitionResult,
    SpeakerProfile,
    SpeakerRole,
)
from app.speaker.protected_store import ProtectedProfileStore
from app.speaker.provider import SpeakerEmbeddingProvider, ResemblyzerProvider, cosine_similarity
from app.speaker.store import ProfileStore

logger = logging.getLogger(__name__)

# Initial ambiguity guard for the disabled foundation, not a calibrated deployment threshold.
_MIN_SCORE_GAP = 0.05


class VoiceIdentityManager:
    def __init__(
        self,
        provider: SpeakerEmbeddingProvider | None = None,
        store: ProfileStore | ProtectedProfileStore | None = None,
    ):
        self._provider: SpeakerEmbeddingProvider = provider or ResemblyzerProvider()
        # No default store: the runtime must not open legacy biometric records.
        self._store = store

    @property
    def is_ready(self) -> bool:
        return self._store is not None

    def _require_store(self) -> ProfileStore | ProtectedProfileStore:
        if self._store is None:
            raise RuntimeError("Speaker identity is disabled")
        return self._store

    @property
    def provider_name(self) -> str:
        return self._provider.provider_name

    def recognize(self, audio_bytes: bytes) -> RecognitionResult:
        store = self._require_store()
        start = time.monotonic()

        def result(**values) -> RecognitionResult:
            return RecognitionResult(latency_ms=(time.monotonic() - start) * 1000, **values)

        try:
            profiles = store.profiles
            if not profiles or sum(p.role == SpeakerRole.OWNER for p in profiles) > 1:
                return result()
            embedding = self._checked_vector(self._provider.extract_embedding(audio_bytes))
            ranked = []
            for profile in profiles:
                if profile.role == SpeakerRole.UNKNOWN or not 0 < profile.confidence_threshold <= 1:
                    return result()
                score = cosine_similarity(embedding, self._checked_vector(profile.embedding))
                ranked.append((score, profile))
            if isinstance(store, ProtectedProfileStore) and store.profiles != profiles:
                return result()  # An enrollment or revocation overlapped extraction.
        except Exception:
            logger.warning('Speaker verification could not evaluate the sample')
            return result()

        ranked.sort(key=lambda match: match[0], reverse=True)
        score, best = ranked[0]
        if score < best.confidence_threshold or (len(ranked) > 1 and score - ranked[1][0] < _MIN_SCORE_GAP):
            return result(confidence=max(0., min(1., score)))
        return result(speaker_id=best.id, speaker_name=best.name, role=best.role,
                      confidence=min(1., score), enrollment_status='enrolled', embedding_id=best.id,
                      provider_metadata={'provider': self._provider.provider_name})

    def _checked_vector(self, values) -> np.ndarray:
        vector = np.asarray(values, dtype=np.float32)
        norm = np.linalg.norm(vector.astype(np.float64))
        if vector.shape != (self._provider.embedding_dim,) or not np.isfinite(norm) or norm <= 0:
            raise ValueError('Invalid speaker embedding')
        return vector

    def enroll_samples(self, *, name: str, role: SpeakerRole, samples: tuple[bytes, ...],
                       threshold: float) -> SpeakerProfile:
        """Internal enrollment primitive; the caller must enforce local capture and consent."""
        store = self._require_store()
        if not isinstance(store, ProtectedProfileStore):
            raise PermissionError('Protected speaker storage required')
        if (type(name) is not str or not name.strip() or len(name) > 80
                or role is not SpeakerRole.OWNER and role is not SpeakerRole.GUEST
                or type(threshold) not in (int, float) or not 0 < threshold <= 1
                or type(samples) is not tuple or not 3 <= len(samples) <= 5
                or any(type(sample) is not bytes or not 0 < len(sample) <= 2 * 1024 * 1024 for sample in samples)
                or len(set(samples)) != len(samples)):
            raise ValueError('Invalid speaker enrollment samples')
        try:
            vectors = [self._checked_vector(self._provider.extract_embedding(sample)).astype(np.float64)
                       for sample in samples]
        except Exception:
            raise ValueError('Speaker enrollment could not evaluate samples') from None
        if any(cosine_similarity(a, b) < threshold for i, a in enumerate(vectors) for b in vectors[:i]):
            raise ValueError('Speaker enrollment samples do not agree')
        unit = [vector / np.linalg.norm(vector) for vector in vectors]
        profile = SpeakerProfile(id=str(uuid.uuid4()), name=name.strip(), role=role,
                                 embedding=np.mean(unit, axis=0).tolist(), enrolled_at=datetime.now(),
                                 confidence_threshold=threshold, metadata={'sample_count': len(samples)})
        store.add(profile)
        return profile

    def enroll(self, request: EnrollmentRequest) -> SpeakerProfile:
        store = self._require_store()
        if isinstance(store, ProtectedProfileStore):
            raise PermissionError('Single-sample enrollment is disabled')
        audio_bytes = base64.b64decode(request.audio_base64)
        embedding = self._provider.extract_embedding(audio_bytes)

        profile = SpeakerProfile(
            id=str(uuid.uuid4()),
            name=request.name,
            role=request.role,
            embedding=embedding.tolist(),
            enrolled_at=datetime.now(),
            confidence_threshold=request.confidence_threshold,
        )
        store.add(profile)
        return profile

    def update_embedding(self, profile_id: str, audio_bytes: bytes) -> bool:
        store = self._require_store()
        if isinstance(store, ProtectedProfileStore):
            raise PermissionError('Single-sample updates are disabled')
        profile = store.get_by_id(profile_id)
        if not profile:
            return False
        embedding = self._provider.extract_embedding(audio_bytes)
        profile.embedding = embedding.tolist()
        store.update(profile)
        return True

    def remove_profile(self, profile_id: str) -> bool:
        return self._require_store().remove(profile_id)

    def get_diagnostics(self) -> dict:
        store = self._require_store()
        profiles = store.profiles
        owner = store.get_owner()
        return {
            "provider": self._provider.provider_name,
            "embedding_dim": self._provider.embedding_dim,
            "total_profiles": len(profiles),
            "owner_enrolled": owner is not None,
            "owner_name": owner.name if owner else None,
            "guest_count": sum(1 for p in profiles if p.role == SpeakerRole.GUEST),
            "profiles": [
                {"id": p.id, "name": p.name, "role": p.role.value}
                for p in profiles
            ],
        }


voice_identity_manager = VoiceIdentityManager()
