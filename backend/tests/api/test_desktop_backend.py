import os
import select
import subprocess
import sys
import time

import httpx
import pytest

from desktop_backend import prepare_local_state


def test_local_state_rejects_a_link_to_an_external_vault(monkeypatch, tmp_path):
    root = tmp_path / 'state'
    root.mkdir(mode=0o700)
    external = tmp_path / 'unrelated'
    external.mkdir(mode=0o700)
    (root / 'vault').symlink_to(external, target_is_directory=True)
    monkeypatch.setenv('JARVIS_DESKTOP_LOCAL_ONLY', '1')
    monkeypatch.setenv('JARVIS_DESKTOP_STATE_DIR', str(root))
    with pytest.raises(PermissionError, match='private directory'):
        prepare_local_state()
    assert list(external.iterdir()) == []


@pytest.mark.parametrize('local_only', [False, True])
def test_desktop_backend_releases_port_when_owner_pipe_closes(monkeypatch, local_only, tmp_path):
    port = os.getenv("JARVIS_TEST_LOOPBACK_PORT")
    if port is None:
        pytest.skip("Set JARVIS_TEST_LOOPBACK_PORT to a free, allowed loopback port")
    monkeypatch.setenv("JARVIS_API_TOKEN", "fixture-token")
    if local_only:
        monkeypatch.setenv('JARVIS_DESKTOP_LOCAL_ONLY', '1')
        monkeypatch.setenv('JARVIS_DESKTOP_STATE_DIR', str(tmp_path))
        for variable in ('NVIDIA_API_KEY', 'BASE_URL', 'OBSIDIAN_VAULT', 'VAULT_PATH'):
            monkeypatch.delenv(variable, raising=False)
        monkeypatch.setenv('JARVIS_NVIDIA_DISCOVERY', '1')  # Must not take effect.
    origin = f"http://127.0.0.1:{port}"
    with httpx.Client(trust_env=False, timeout=0.25) as client:
        with pytest.raises(httpx.ConnectError):
            client.get(f"{origin}/api/system/health")
        with subprocess.Popen(
            [sys.executable, "-B", "-m", "desktop_backend", "--port", port],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        ) as child:
            try:
                deadline = time.monotonic() + 8
                while child.poll() is None and time.monotonic() < deadline:
                    try:
                        ready = client.get(f"{origin}/api/system/ready", headers={
                            "Authorization": "Bearer fixture-token",
                        })
                    except httpx.TransportError:
                        time.sleep(0.05)
                        continue
                    assert ready.status_code == 200
                    assert client.get(f"{origin}/api/system/ready").status_code == 401
                    assert client.get(f"{origin}/api/system/health").json()["service"] == "jarvis-backend"
                    break
                else:
                    pytest.fail("Owned desktop backend did not start")
                assert select.select([child.stdout], [], [], 2)[0], 'Missing owned listener announcement'
                assert child.stdout.readline() == b'JARVIS_DESKTOP_LISTENING\n'
                child.stdin.close()
                assert child.wait(timeout=8) == 0
                if local_only:
                    assert (tmp_path / 'vault').stat().st_mode & 0o777 == 0o700
                    assert (tmp_path / 'memory_store.json').is_file()
                    assert ready.json()['studio_binding_ready'] is False
                with pytest.raises(httpx.ConnectError):
                    client.get(f"{origin}/api/system/health")
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait(timeout=5)
