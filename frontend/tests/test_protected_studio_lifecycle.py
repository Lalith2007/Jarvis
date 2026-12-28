"""Synthetic provision and owner-pipe tests; no private files, model loads or audio."""
import importlib.util
import json
import os
import pathlib
import select
import signal
import socket
import time
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / 'electron/macos/launch-jarvis2-acceptance.py'
SPEC = importlib.util.spec_from_file_location('protected_studio', SCRIPT)
launcher = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(launcher)


class StudioLifecycleTests(unittest.TestCase):
    def test_missing_provision_never_launches_any_process(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(launcher.subprocess, 'Popen') as spawn:
            with self.assertRaises(FileNotFoundError):
                launcher.supervise(pathlib.Path(folder).resolve())
            spawn.assert_not_called()

    def test_mcp_launch_is_sandboxed_and_attestation_only_contains_path_and_pins(self):
        with tempfile.TemporaryDirectory() as folder:
            state = pathlib.Path(folder)
            config, pin = launcher.write_mcp_config(state, '/usr/bin/sandbox-exec', ['-p', 'reviewed', '/python'],
                                                    {'OMNIVOICE_JARVIS_TOKEN': 'private-token'})
            env = launcher.backend_voice_environment(config, 'a' * 64, pin)
            self.assertEqual(set(env), {'JARVIS_MCP_AUTOCONNECT', 'JARVIS_MCP_CONFIG',
                                       'JARVIS2_MANIFEST_SHA256', 'JARVIS2_MCP_SHA256'})
            self.assertNotIn('private-token', json.dumps(env))
            target = json.loads(config.read_text())['mcpServers']['omnivoice']
            self.assertEqual(target['command'], '/usr/bin/sandbox-exec')
            self.assertEqual(target['args'], ['-p', 'reviewed', '/python'])
            self.assertEqual(config.stat().st_mode & 0o777, 0o400)

    def test_owner_eof_signals_and_reaps_own_sidecar(self):
        with subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']) as child:
            reader, writer = os.pipe()
            with os.fdopen(reader, 'rb', buffering=0) as pipe:
                os.close(writer)
                try:
                    launcher.wait_for_owner(child, pipe)
                    self.assertEqual(child.poll(), -15)
                finally:
                    if child.poll() is None:
                        child.kill()

    def test_watchdog_reaps_stalled_worker_without_owner_eof(self):
        owner, keep_owner = os.pipe()
        read_events, write_events = os.pipe()
        with os.fdopen(owner, 'rb') as pipe, subprocess.Popen(
            [sys.executable, '-c', 'import time; time.sleep(60)'], start_new_session=True,
        ) as child:
            try:
                os.write(write_events, b'S')
                started = time.monotonic()
                self.assertTrue(launcher.wait_for_owner(child, pipe, events=read_events, inference_timeout=.1))
                self.assertLess(time.monotonic() - started, 2)
                self.assertEqual(child.poll(), -signal.SIGKILL)
            finally:
                for fd in (keep_owner, read_events, write_events):
                    os.close(fd)
                if child.poll() is None:
                    child.kill()

    def test_active_pressure_reaps_only_its_own_worker_and_does_not_restart(self):
        for kind in (b'S', b'T'):
            owner, keep = os.pipe()
            reader, writer = os.pipe()
            command = [sys.executable, '-B', '-c', 'import time; time.sleep(10)']
            with os.fdopen(owner, 'rb') as pipe, subprocess.Popen(command, start_new_session=True) as worker, \
                    subprocess.Popen(command, start_new_session=True) as unrelated:
                try:
                    os.write(writer, kind)
                    levels = iter([1, 4])
                    with self.assertRaises(launcher.UnsafeVoicePressure):
                        launcher.wait_for_owner(worker, pipe, events=reader, pressure=lambda: next(levels))
                    self.assertEqual(worker.poll(), -signal.SIGKILL)
                    self.assertIsNone(unrelated.poll())
                finally:
                    for fd in (keep, reader, writer):
                        os.close(fd)
                    unrelated.terminate()
                    if worker.poll() is None:
                        worker.kill()

    def test_owner_eof_wins_over_worker_fault(self):
        owner, keep_owner = os.pipe()
        read_events, write_events = os.pipe()
        with os.fdopen(owner, 'rb') as pipe, subprocess.Popen(
            [sys.executable, '-c', 'import time; time.sleep(60)'], start_new_session=True,
        ) as child:
            os.close(keep_owner)
            try:
                os.write(write_events, b'F')
                self.assertFalse(launcher.wait_for_owner(child, pipe, events=read_events))
                self.assertEqual(child.poll(), -signal.SIGTERM)
            finally:
                os.close(read_events)
                os.close(write_events)
                if child.poll() is None:
                    child.kill()

    def test_supervisor_rebinds_only_worker_and_does_not_replay_a_failed_request(self):
        worker = '''
import os, socket, sys
from pathlib import Path
sock = socket.socket(socket.AF_UNIX)
sock.bind(sys.argv[1]); sock.listen()
first = not Path(sys.argv[2]).exists()
Path(sys.argv[2]).touch()
while True:
    with sock.accept()[0] as conn:
        request = conn.recv(4096)
        if request.startswith(b'GET /health '):
            body = b'{"conditioning_cache":false}'
            conn.sendall(b'HTTP/1.1 200 OK\\r\\nContent-Length: 28\\r\\n\\r\\n' + body)
        elif first and request.startswith(b'POST /fail '):
            os.write(int(os.environ['JARVIS_STUDIO_EVENT_FD']), b'SF')
'''
        run = '''
import runpy, sys
from pathlib import Path
run = runpy.run_path(sys.argv[1])['run_studio_workers']
run([sys.executable, '-B', '-c', sys.argv[2], sys.argv[3], sys.argv[4]], {}, Path(sys.argv[3]), sys.stdin, {})
'''
        with tempfile.TemporaryDirectory(dir='/private/tmp', prefix='j2test.') as folder:
            path = pathlib.Path(folder) / 's'
            seen = pathlib.Path(folder) / 'seen'
            with subprocess.Popen([sys.executable, '-B', '-c', run, str(SCRIPT), worker, str(path), str(seen)],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as supervisor:
                def line():
                    self.assertTrue(select.select([supervisor.stdout], [], [], 5)[0])
                    return supervisor.stdout.readline()

                try:
                    self.assertEqual(line(), b'JARVIS_STUDIO_READY {}\n')
                    old = launcher.socket_identity(path)
                    with socket.socket(socket.AF_UNIX) as client:
                        client.settimeout(1)
                        client.connect(str(path))
                        client.sendall(b'POST /fail HTTP/1.1\r\n\r\n')
                        self.assertEqual(client.recv(1), b'')
                    self.assertEqual(line(), b'JARVIS_STUDIO_RECOVERING\n')
                    self.assertEqual(line(), b'JARVIS_STUDIO_RECOVERED\n')
                    self.assertNotEqual(old, launcher.socket_identity(path))
                finally:
                    supervisor.stdin.close()
                    self.assertEqual(supervisor.wait(timeout=10), 0)

    def test_socket_cleanup_never_removes_a_replacement(self):
        with tempfile.TemporaryDirectory() as directory, socket.socket(socket.AF_UNIX) as local:
            path = pathlib.Path(directory) / 's'
            local.bind(str(path))
            identity = launcher.socket_identity(path)
            path.unlink()
            path.write_text('do not remove')
            with self.assertRaises(RuntimeError):
                launcher.remove_worker_socket(path, identity)
            self.assertEqual(path.read_text(), 'do not remove')


if __name__ == '__main__':
    unittest.main()
