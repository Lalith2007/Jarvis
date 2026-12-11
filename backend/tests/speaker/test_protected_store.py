"""Encrypted templates, synthetic only. Never load $HOME or the OS keychain."""
from datetime import datetime

import numpy as np
import pytest

from app.speaker.identity import VoiceIdentityManager
from app.speaker.models import EnrollmentRequest, SpeakerProfile, SpeakerRole
from app.speaker.protected_store import ProtectedProfileStore

KEY = bytes(range(32))


def profile(name='synthetic-template', role=SpeakerRole.OWNER, identity='fixture'):
    return SpeakerProfile(id=identity, name=name, role=role, embedding=[1., 0.], enrolled_at=datetime.now())


def private_path(tmp_path):
    root = tmp_path / 'private'
    root.mkdir(mode=0o700)
    return root / 'speaker-v1.bin'


def test_encrypted_profiles_round_trip_and_revoke(tmp_path):
    path = private_path(tmp_path)
    store = ProtectedProfileStore(path, KEY)
    store.add(profile())
    assert path.stat().st_mode & 0o777 == 0o600
    assert b'synthetic-template' not in path.read_bytes()
    assert ProtectedProfileStore(path, KEY).get_owner().name == 'synthetic-template'
    store.get_owner().embedding[0] = 0  # A caller cannot mutate authoritative state by reference.
    assert store.get_owner().embedding == [1., 0.]
    assert store.remove('fixture')
    assert ProtectedProfileStore(path, KEY).profiles == []


def test_tamper_wrong_key_permissions_and_links_fail_closed(tmp_path):
    path = private_path(tmp_path)
    store = ProtectedProfileStore(path, KEY)
    store.add(profile())
    with pytest.raises(PermissionError):
        ProtectedProfileStore(path, bytes(reversed(KEY)))
    ciphertext = path.read_bytes()
    path.write_bytes(ciphertext[:-1] + bytes([ciphertext[-1] ^ 4]))
    with pytest.raises(PermissionError):
        ProtectedProfileStore(path, KEY)
    path.write_bytes(ciphertext)
    path.chmod(0o644)
    with pytest.raises(PermissionError):
        ProtectedProfileStore(path, KEY)
    path.chmod(0o600)
    link = path.with_name('linked.bin')
    link.symlink_to(path)
    with pytest.raises(PermissionError):
        ProtectedProfileStore(link, KEY)


def test_second_owner_and_failed_write_preserve_committed_state(tmp_path, monkeypatch):
    store = ProtectedProfileStore(private_path(tmp_path), KEY)
    store.add(profile())
    with pytest.raises(ValueError):
        store.add(profile(identity='second'))
    def blocked(*_):
        raise OSError('fixture')
    monkeypatch.setattr('app.speaker.protected_store.os.replace', blocked)
    with pytest.raises(OSError):
        store.remove('fixture')
    assert store.get_owner().id == 'fixture'


class SyntheticProvider:
    embedding_dim = 2
    provider_name = 'fixture'

    def extract_embedding(self, sample):
        return np.array([1., {b'a': 0., b'b': .01, b'c': .02, b'd': 2.}[sample]])


def test_multi_sample_enrollment_and_open_set_rejection(tmp_path):
    store = ProtectedProfileStore(private_path(tmp_path), KEY)
    manager = VoiceIdentityManager(provider=SyntheticProvider(), store=store)
    with pytest.raises(ValueError):
        manager.enroll_samples(name='Owner fixture', role=SpeakerRole.OWNER, samples=(b'a', b'a', b'a'), threshold=.95)
    with pytest.raises(ValueError):
        manager.enroll_samples(name='Owner fixture', role=SpeakerRole.OWNER, samples=(b'a', b'b', b'd'), threshold=.95)
    assert not store.profiles
    result = manager.enroll_samples(name='Owner fixture', role=SpeakerRole.OWNER, samples=(b'a', b'b', b'c'), threshold=.95)
    assert result.metadata['sample_count'] == 3
    assert manager.recognize(b'b').speaker_id == result.id
    assert manager.recognize(b'd').role is SpeakerRole.UNKNOWN
    guest = profile(name='Guest fixture', role=SpeakerRole.GUEST, identity='guest')
    guest.embedding = [1., 2.]
    store.add(guest)
    assert manager.recognize(b'd').role is SpeakerRole.GUEST
    assert manager.remove_profile(result.id)
    assert manager.recognize(b'b').role is SpeakerRole.UNKNOWN


def test_legacy_paths_cannot_enroll_or_replace_protected_templates(tmp_path):
    path = private_path(tmp_path)
    store = ProtectedProfileStore(path, KEY)
    manager = VoiceIdentityManager(provider=SyntheticProvider(), store=store)
    with pytest.raises(PermissionError):
        manager.enroll(EnrollmentRequest(name='Fixture', audio_base64='YQ=='))
    with pytest.raises(PermissionError):
        manager.update_embedding('fixture', b'a')
    assert not path.exists()


def test_revocation_during_recognition_discards_match(tmp_path):
    store = ProtectedProfileStore(private_path(tmp_path), KEY)
    store.add(profile())

    class RevokedDuringExtraction(SyntheticProvider):
        def extract_embedding(self, sample):
            assert store.remove('fixture')
            return super().extract_embedding(sample)

    result = VoiceIdentityManager(provider=RevokedDuringExtraction(), store=store).recognize(b'a')
    assert result.role is SpeakerRole.UNKNOWN
    assert result.speaker_id is None
