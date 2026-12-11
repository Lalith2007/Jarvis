import os
from time import monotonic

import pytest

from app.voice.lease import Lease, require_active_lease


def test_lease_binding_and_cross_process_revocation(tmp_path):
    path = tmp_path.resolve()
    socket = (1, 2, 3)
    binding = 'a' * 64
    with Lease(path, binding, socket, monotonic() + 60) as first:
        require_active_lease(path, first.id, binding, socket)
        with pytest.raises(PermissionError):
            require_active_lease(path, first.id, binding, (1, 2, 4))
        with pytest.raises(PermissionError):
            require_active_lease(path, first.id, 'b' * 64, socket)
        assert first.path.stat().st_mode & 0o777 == 0o600
    with Lease(path, binding, socket, monotonic() + 60) as second:
        with pytest.raises(PermissionError):
            require_active_lease(path, first.id, binding, socket)
        require_active_lease(path, second.id, binding, socket)
    with pytest.raises(PermissionError):
        require_active_lease(path, second.id, binding, socket)


def test_lease_expiry_and_lost_lock_fail_closed(tmp_path, monkeypatch):
    now = monotonic()
    path = tmp_path.resolve()
    socket = (0, 0, 0)
    with Lease(path, 'a' * 64, socket, now + 10) as lease:
        with monkeypatch.context() as patch:
            patch.setattr('app.voice.lease.monotonic', lambda: now + 10)
            with pytest.raises(PermissionError):
                require_active_lease(path, lease.id, 'a' * 64, socket)
        # Simulate process death: stale bytes remain but the OS drops the lock.
        os.close(lease.fd)
        lease.fd = None
        with pytest.raises(PermissionError):
            require_active_lease(path, lease.id, 'a' * 64, socket)


def test_rejects_symlink_and_nonprivate_lease(tmp_path):
    tmp_path = tmp_path.resolve()
    id = 'a' * 64
    path = tmp_path / f'{id}.lease'
    target = tmp_path / 'target'
    target.write_text('untouched')
    path.symlink_to(target)
    with pytest.raises(PermissionError):
        require_active_lease(tmp_path, id, 'a' * 64, (1, 2, 3))
    path.unlink()
    path.touch(mode=0o644)
    with pytest.raises(PermissionError):
        require_active_lease(tmp_path, id, 'a' * 64, (1, 2, 3))
    assert target.read_text() == 'untouched'
