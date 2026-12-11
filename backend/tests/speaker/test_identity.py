"""Minimal verification for VoiceIdentityManager — store, enroll, recognize."""
import base64
from datetime import datetime

import numpy as np
import pytest

from app.speaker.models import EnrollmentRequest, SpeakerProfile, SpeakerRole
from app.speaker.store import ProfileStore
from app.speaker.identity import VoiceIdentityManager
from app.speaker.provider import cosine_similarity


class FakeProvider:
    """Deterministic embedding provider for tests."""

    def __init__(self):
        self._embedding = np.random.default_rng(5).standard_normal(256).astype(np.float32)

    def extract_embedding(self, audio_bytes: bytes) -> np.ndarray:
        # Different audio = slightly different embedding
        seed = sum(audio_bytes[:16]) if audio_bytes else 0
        rng = np.random.default_rng(seed)
        return self._embedding + rng.normal(0, 0.01, 256).astype(np.float32)

    @property
    def embedding_dim(self) -> int:
        return 256

    @property
    def provider_name(self) -> str:
        return "fake"


@pytest.fixture
def tmp_store(tmp_path):
    return ProfileStore(path=tmp_path / "profiles.json")


@pytest.fixture
def manager(tmp_store):
    return VoiceIdentityManager(provider=FakeProvider(), store=tmp_store)


def test_enroll_and_recognize(manager):
    audio = b"\x00" * 1024
    request = EnrollmentRequest(
        name="Sir",
        role=SpeakerRole.OWNER,
        audio_base64=base64.b64encode(audio).decode(),
    )
    profile = manager.enroll(request)
    assert profile.name == "Sir"
    assert profile.role == SpeakerRole.OWNER

    result = manager.recognize(audio)
    assert result.speaker_id == profile.id
    assert result.role == SpeakerRole.OWNER
    assert result.confidence > 0.9


def test_unknown_speaker(manager):
    result = manager.recognize(b"\xff" * 1024)
    assert result.role == SpeakerRole.UNKNOWN
    assert result.speaker_id is None


def test_remove_profile(manager):
    audio = b"\x00" * 1024
    request = EnrollmentRequest(
        name="Guest",
        role=SpeakerRole.GUEST,
        audio_base64=base64.b64encode(audio).decode(),
    )
    profile = manager.enroll(request)
    assert manager.remove_profile(profile.id)
    result = manager.recognize(audio)
    assert result.role == SpeakerRole.UNKNOWN


def test_diagnostics(manager):
    diag = manager.get_diagnostics()
    assert diag["provider"] == "fake"
    assert diag["total_profiles"] == 0
    assert diag["owner_enrolled"] is False


def test_cosine_similarity():
    a = np.array([1.0, 0.0, 0.0])
    b = np.array([1.0, 0.0, 0.0])
    assert cosine_similarity(a, b) == pytest.approx(1.0)

    c = np.array([0.0, 1.0, 0.0])
    assert cosine_similarity(a, c) == pytest.approx(0.0)


def test_is_ready(manager):
    assert manager.is_ready is True


def add_profile(manager, profile_id, role, embedding):
    manager._store.add(SpeakerProfile(id=profile_id, name=profile_id, role=role,
                                      embedding=embedding.tolist(), enrolled_at=datetime.now()))


def test_close_owner_and_guest_match_returns_unknown(manager, monkeypatch):
    vector = np.eye(1, 256)[0]
    nearby = vector.copy()
    nearby[1] = 0.1
    monkeypatch.setattr(manager._provider, 'extract_embedding', lambda _: vector)
    add_profile(manager, 'owner-fixture', SpeakerRole.OWNER, vector)
    add_profile(manager, 'guest-fixture', SpeakerRole.GUEST, nearby)
    result = manager.recognize(b'synthetic')
    assert result.role == SpeakerRole.UNKNOWN
    assert result.speaker_name is None and result.speaker_id is None


@pytest.mark.parametrize('invalid', [np.zeros(256), np.full(256, np.nan), np.ones(2)])
def test_bad_live_embedding_returns_unknown(manager, monkeypatch, invalid):
    add_profile(manager, 'owner-fixture', SpeakerRole.OWNER, np.ones(256))
    monkeypatch.setattr(manager._provider, 'extract_embedding', lambda _: invalid)
    result = manager.recognize(b'synthetic')
    assert result.role == SpeakerRole.UNKNOWN and result.confidence == 0


def test_recognition_errors_never_expose_provider_details(manager, monkeypatch, caplog):
    def fail(_):
        raise ValueError('fixture-private-detail')

    add_profile(manager, 'owner-fixture', SpeakerRole.OWNER, np.ones(256))
    monkeypatch.setattr(manager._provider, 'extract_embedding', fail)
    result = manager.recognize(b'synthetic')
    assert result.role == SpeakerRole.UNKNOWN
    assert 'could not evaluate the sample' in caplog.text
    assert 'fixture-private-detail' not in result.model_dump_json() + caplog.text


def test_two_owner_profiles_are_not_a_valid_owner_configuration(manager, monkeypatch):
    first, second = np.eye(2, 256)
    add_profile(manager, 'first', SpeakerRole.OWNER, first)
    add_profile(manager, 'second', SpeakerRole.OWNER, second)
    monkeypatch.setattr(manager._provider, 'extract_embedding', lambda _: first)
    assert manager.recognize(b'synthetic').role == SpeakerRole.UNKNOWN
