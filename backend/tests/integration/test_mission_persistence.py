"""Sprint 19: sanitized checkpoints record interruption; they cannot replay work."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app.mission.models import Mission, MissionStatus
from app.mission.service import MissionService
from app.mission.store import MissionStore


def test_checkpoint_is_private_metadata_only(tmp_path):
    root = tmp_path / 'receipts'
    store = MissionStore(root=root)
    mission = Mission(id=str(uuid4()), session_id=str(uuid4()), goal='private fixture request',
                      status=MissionStatus.EXECUTING, metadata={'untrusted': 'private fixture context'})
    mission.result.response = 'private fixture result'
    store.checkpoint(mission)
    path = root / f'{mission.id}.json'
    assert path.stat().st_mode & 0o777 == 0o600
    assert root.stat().st_mode & 0o777 == 0o700
    assert 'private fixture' not in path.read_text()
    receipt = MissionStore(root=root).load(mission.id)
    assert receipt is not None
    assert receipt.status == MissionStatus.EXECUTING
    assert str(receipt.session_id) == mission.session_id


def test_restart_marks_interruptions_without_importing_legacy_or_replaying(tmp_path):
    root = tmp_path / 'receipts'
    store = MissionStore(root=root)
    session_id = str(uuid4())
    interrupted = [Mission(id=str(uuid4()), session_id=session_id, goal='Fixture', status=status)
                   for status in (MissionStatus.EXECUTING, MissionStatus.CANCELLING)]
    done = Mission(id=str(uuid4()), session_id=session_id, goal='Fixture', status=MissionStatus.COMPLETED)
    unscoped = Mission(id=str(uuid4()), goal='Unscoped fixture', status=MissionStatus.EXECUTING)
    for mission in [*interrupted, done, unscoped]:
        store.checkpoint(mission)
    assert store.load(unscoped.id) is None
    legacy = root / f'{unscoped.id}.json'
    legacy.write_text(unscoped.model_dump_json())
    legacy.chmod(0o600)
    legacy_before = legacy.read_bytes()
    restarted = MissionStore(root=root)
    assert restarted.record_interruptions() == 2
    assert restarted.record_interruptions() == 0
    for mission in interrupted:
        receipt = restarted.load(mission.id)
        assert receipt.status == MissionStatus.INTERRUPTED
        assert MissionService().get_owned(mission.id, session_id) is None
    assert restarted.load(done.id).status == MissionStatus.COMPLETED
    assert legacy.read_bytes() == legacy_before


def test_startup_prunes_only_expired_settled_private_receipts(tmp_path):
    root = tmp_path / 'receipts'
    store = MissionStore(root=root)
    old = datetime.now(timezone.utc) - timedelta(days=8)
    owner = str(uuid4())
    expired = Mission(id=str(uuid4()), session_id=owner, goal='Expired', status=MissionStatus.COMPLETED, updated_at=old)
    inflight = Mission(id=str(uuid4()), session_id=owner, goal='Active', status=MissionStatus.EXECUTING, updated_at=old)
    store.checkpoint(expired)
    store.checkpoint(inflight)
    unrelated = tmp_path / 'private-record'
    unrelated.write_bytes(b'unchanged')
    symlink = root / f'{uuid4()}.json'
    symlink.symlink_to(unrelated)
    assert store.record_interruptions() == 1
    assert store.load(expired.id) is None
    assert store.load(inflight.id).status == MissionStatus.INTERRUPTED
    assert symlink.is_symlink() and unrelated.read_bytes() == b'unchanged'


def test_service_persists_cancelled_status_without_execution_state(tmp_path, monkeypatch):
    import app.mission.store as store_mod

    monkeypatch.setattr(store_mod, 'mission_store', MissionStore(root=tmp_path / 'receipts'))
    service = MissionService()
    mission = service.create('Fixture', session_id=str(uuid4()))
    assert service.update_status(mission, MissionStatus.CANCELLING)
    assert service.cancel(mission)
    assert store_mod.mission_store.load(mission.id).status == MissionStatus.CANCELLED
