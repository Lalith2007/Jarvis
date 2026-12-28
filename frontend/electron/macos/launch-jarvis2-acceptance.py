"""Launch only the signed acceptance app, with pinned local Studio and fixture Runtime."""
import argparse
import hashlib
import http.client
import json
import os
import secrets
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from time import monotonic, sleep

PY_PIN = '41039e6d611982f06be0c22fe39acf553e829cc3bb29045996101ade60428527'
SOURCE_PIN = 'a1b772505d2e387060fcaa7bdd65461e52db037b7882964440847332a08b1567'
MODEL_PIN = '65a8a466cb4697caddb25b5bc03a25ff97ee4596a18457426b078c6ac7526d86'
ASAR_PIN = '92c90f826d3a4ed27d95bc40ea7834ec8b0d0a6a52dd593121a88c8c22288faf'
APP_PIN = 'cb3fa18d8af72127571e6a296ae858be8876a2f6'
WAKE_PIN = 'e52dd1a2cb5b5040379efe60b24a920331c00d0d8aa8c9e8089b577a6d60d89b'
MODEL = 'c5fdb5ccb189668d56333f77ba2629f4cd7535f4'
ASR = 'a4aaeec0636e6fef84abdcbe3544cb2bf7e9f6fb'
PORT = 18080  # Matches the accepted Electron bundle.
SYSTEM = {'PATH': '/usr/bin:/bin:/usr/sbin:/sbin'}
SANDBOX = '/usr/bin/sandbox-exec'


def digest(path: Path) -> str:
    with path.open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()


def read_private(path: Path, limit: int, *, managed_reference: bool = False) -> bytes:
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as file:
        info = os.fstat(file.fileno())
        # The installed Studio reference is read-only here and verified against its reviewed digest.
        denied_mode = 0o022 if managed_reference else 0o077
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & denied_mode
                or not 0 < info.st_size <= limit):
            raise PermissionError('Expected a bounded owner-private regular file')
        data = file.read(limit + 1)
        if len(data) != info.st_size:
            raise ValueError('Private file changed while reading')
        return data


def verify_whisper(asr: Path) -> None:
    # MLX loads these two blobs from the frozen snapshot; reject a replaced link or bytes.
    for name, pin in (('config.json', '6ac9a52a28f70a2e5681c250a470eca6e9c8cc3e'),
                      ('weights.safetensors', '951ed3fc1203e6a62467abb2144a96ce7eafca8fa77e3704fdb8635ff3e7f8a6')):
        blob = (asr / name).resolve(strict=True)
        if blob.parent != asr.parent.parent / 'blobs' or blob.name != pin:
            raise ValueError('Whisper snapshot resolves outside its cache')
        if len(blob.name) == 64:
            result = digest(blob)
        else:
            data = blob.read_bytes()
            result = hashlib.sha1(f'blob {len(data)}\0'.encode() + data).hexdigest()
        if result != blob.name:
            raise ValueError('Whisper checkpoint digest mismatch')


def seatbelt(state: Path, socket_path: Path, *, backend: bool = False) -> str:
    local = json.dumps(str(socket_path))
    directory = json.dumps(str(state))
    policy = (f'(version 1)\n(allow default)\n(deny network*)\n'
              f'(allow network* (local unix-socket (literal {local})))\n'
              f'(deny file-write*)\n(allow file-write* (subpath {directory}) (literal "/dev/null"))\n')
    for file in ('binding.json', 'data/voices/reference.mp3', 'studio-entry.py', 'mcp.json'):
        policy += f'(deny file-write* (literal {json.dumps(str(state / file))}))\n'
    if backend:
        policy += (f'(allow network-bind (local ip "localhost:{PORT}"))\n'
                   f'(allow network-inbound (local ip "localhost:{PORT}"))\n'
                   f'(allow network-outbound (remote ip "localhost:{PORT}"))\n')
    return policy


def socket_identity(path: Path) -> tuple[int, int, int]:
    info = path.lstat()
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid():
        raise RuntimeError('Expected the owned Studio socket')
    return info.st_dev, info.st_ino, info.st_ctime_ns


def remove_worker_socket(path: Path, identity: tuple[int, int, int]) -> None:
    try:
        if socket_identity(path) != identity:
            raise RuntimeError('Studio socket changed during worker recovery')
        path.unlink()
    except FileNotFoundError:
        pass  # A graceful worker shutdown may remove its own socket.


def wait_studio(process: subprocess.Popen, path: Path, *, owner=None) -> tuple[int, int, int]:
    end = monotonic() + 50
    while process.poll() is None and monotonic() < end and (owner is None or not owner_gone(owner)):
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(1)
            try:
                client.connect(str(path))
                client.sendall(b'GET /health HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n')
                reply = http.client.HTTPResponse(client)
                reply.begin()
                if reply.status == 200 and json.loads(reply.read(4096)).get('conditioning_cache') is False:
                    return socket_identity(path)
            except (OSError, http.client.HTTPException):
                pass
        sleep(0.2)
    raise RuntimeError('Pinned Studio did not report ready')


def owner_gone(pipe) -> bool:
    import select

    return bool(select.select([pipe], [], [], 0)[0])


def verify_artifacts(runtime: Path, pinned: Path, tts: Path, asr: Path, *, owner=None) -> None:
    def check(args: list[str], timeout: int) -> None:
        if owner is None:
            subprocess.run(args, check=True, env=SYSTEM, timeout=timeout)
            return
        with subprocess.Popen(args, env=SYSTEM, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL) as child:
            try:
                deadline = monotonic() + timeout
                while child.poll() is None and not owner_gone(owner) and monotonic() < deadline:
                    sleep(0.1)
                if child.poll() != 0:
                    raise RuntimeError('Studio verification did not complete')
            finally:
                stop_studio(child)
    closure_check = runtime / 'verify_closure.py'
    studio_check = pinned / 'verify_studio_candidate.py'
    if (digest(runtime / 'closure.sha256.json') != PY_PIN
            or digest(closure_check) != '2a408a82053cc257373a1f46c997b090f36fa9ec5dcac8ff2ef1fe29d67e809d'
            or digest(studio_check) != '626e0baf89941d41a46ac5dd92f4c9b87d5a2f995a0eee1355e0dcc62652c658'):
        raise ValueError('Studio runtime or verifier changed')
    readonly = '(version 1)(allow default)(deny network*)(deny file-write*)'
    verifier = [SANDBOX, '-p', readonly, sys.executable, '-I', '-S', '-B']
    check([*verifier, str(closure_check)], 90)
    for mode, tree, manifest, pin in (('verify-source', pinned / 'studio-project', 'studio.sha256.json', SOURCE_PIN),
                                      ('verify-model', tts, 'model.sha256.json', MODEL_PIN)):
        check([*verifier, str(studio_check), mode, str(tree), str(pinned / manifest), pin], 60)
    if owner is not None and owner_gone(owner):
        raise RuntimeError('Desktop owner exited')
    verify_whisper(asr)


def write_mcp_config(state: Path, command: str, args: list[str], env: dict[str, str]) -> tuple[Path, str]:
    config = state / 'mcp.json'
    cwd = str(state)
    target = dict(command=command, args=args, cwd=cwd, env=env, permissions=['mcp:omnivoice'])
    config.write_text(json.dumps({'mcpServers': {'omnivoice': target}}))
    config.chmod(0o400)
    pin = hashlib.sha256(json.dumps([command, args, cwd, env], sort_keys=True,
                                    separators=(',', ':')).encode()).hexdigest()
    return config, pin


def backend_voice_environment(config: Path, binding_pin: str, launch_pin: str) -> dict[str, str]:
    return dict(JARVIS_MCP_AUTOCONNECT='1', JARVIS_MCP_CONFIG=str(config), JARVIS2_MANIFEST_SHA256=binding_pin,
                JARVIS2_MCP_SHA256=launch_pin)


def stop_studio(child: subprocess.Popen, *, group: bool = False, force: bool = False) -> None:
    if child.poll() is not None:
        return

    def send(sig: signal.Signals) -> None:
        try:
            if group:
                # Only used for the worker we launched in a new session.
                os.killpg(child.pid, sig)
            else:
                child.send_signal(sig)
        except ProcessLookupError:
            pass

    send(signal.SIGKILL if force else signal.SIGTERM)
    try:
        child.wait(timeout=2 if force else 7)
    except subprocess.TimeoutExpired:
        send(signal.SIGKILL)
        child.wait(timeout=2)


class UnsafeVoicePressure(RuntimeError):
    """Do not reload a worker while system memory is unsafe."""


def wait_for_owner(child: subprocess.Popen, pipe, *, events: int | None = None,
                   inference_timeout: float = 45, pressure=None) -> bool:
    """Return whether a *new* worker is needed. Never replay the failed request."""
    import select

    deadline = None
    force = False
    watched = [pipe] if events is None else [pipe, events]
    try:
        while child.poll() is None:
            delay = .25 if deadline is None else max(0, min(.25, deadline - monotonic()))
            ready = select.select(watched, [], [], delay)[0]
            if pipe in ready:
                return False
            if deadline is not None and monotonic() >= deadline:
                force = True
                return True
            if events is not None and events in ready:
                frames = os.read(events, 16)
                for frame in frames or b'F':
                    if frame in b'ST' and deadline is None:
                        deadline = monotonic() + inference_timeout
                    elif frame == ord('D') and deadline is not None:
                        deadline = None
                    else:
                        force = True
                        return True
            if deadline is not None and pressure is not None and pressure() not in (1, 2):
                force = True
                raise UnsafeVoicePressure
        return events is not None and not owner_gone(pipe)
    finally:
        stop_studio(child, group=events is not None, force=force)


def supervise(provision: Path) -> None:
    """Internal app child; only private pipes talk to Electron, never relaunch it."""
    os.umask(0o077)
    def validate_directory(folder: Path) -> None:
        info = folder.lstat()
        if (not folder.is_absolute() or folder.resolve(strict=True) != folder or not stat.S_ISDIR(info.st_mode)
                or info.st_uid != os.getuid() or info.st_mode & 0o077):
            raise PermissionError('Private Studio provisioning required')

    validate_directory(provision)
    runtime, pinned, hub = (provision / name for name in ('runtime', 'studio', 'models'))
    tts = hub / f'models--k2-fsa--OmniVoice/snapshots/{MODEL}'
    asr = hub / f'models--mlx-community--whisper-large-v3-turbo/snapshots/{ASR}'
    voice = provision / 'voice'
    validate_directory(voice)
    manifest = read_private(voice / 'binding.json', 32_768)
    binding_pin = read_private(voice / 'binding.sha256', 65).decode('ascii').strip()
    ref = read_private(voice / 'reference.mp3', 16 * 1024 * 1024)
    binding = json.loads(manifest)
    if (binding.get('voice') != 'Jarvis2' or binding.get('engine') != 'omnivoice'
            or binding.get('checkpoint') != str(tts) or hashlib.sha256(manifest).hexdigest() != binding_pin
            or binding.get('reference_sha256') != hashlib.sha256(ref).hexdigest()):
        raise ValueError('Approved Jarvis2 provision changed')
    verify_artifacts(runtime, pinned, tts, asr, owner=sys.stdin)
    if owner_gone(sys.stdin):
        return
    # Darwin UDS path limit: only ephemeral run state uses a short system path.
    with tempfile.TemporaryDirectory(prefix='j2a.', dir='/private/tmp') as folder:
        state = Path(folder)
        sock = state / 'studio.sock'
        for subdir in ('data/voices', 'home', 'tmp'):
            (state / subdir).mkdir(parents=True)
        for filename, data in (('binding.json', manifest), ('data/voices/reference.mp3', ref)):
            file = state / filename
            file.write_bytes(data)
            file.chmod(0o400)
        env = dict(SYSTEM, HOME=str(state / 'home'), TMPDIR=str(state / 'tmp'), OMNIVOICE_MODEL=str(tts),
                   OMNIVOICE_JARVIS_SOCKET=str(sock), OMNIVOICE_JARVIS_BINDING_FILE=str(state / 'binding.json'),
                   OMNIVOICE_JARVIS_TOKEN=secrets.token_hex(32))
        policy = seatbelt(state, sock)
        python = str(runtime / 'python/bin/python3.11')
        command = ['-I', '-S', '-B', str(Path(__file__).with_name('jarvis2-studio.py'))]
        pins = ['--runtime', str(runtime), '--studio', str(pinned / 'studio-project'), '--asr', str(asr)]
        # The stdio child inherits the backend's Seatbelt policy. On macOS,
        # applying a second profile with narrower file rules can fail.
        config, launch_pin = write_mcp_config(state, python, [*command, 'mcp', *pins], env)
        # Use the same sealed Darwin reader as admission, but monitor outside
        # the inference process so a blocked native call cannot stall the guard.
        import runpy
        pressure = runpy.run_path(command[-1])['memory_pressure']
        run_studio_workers([SANDBOX, '-p', policy, python, *command, 'api', *pins], env, sock, sys.stdin,
                           backend_voice_environment(config, binding_pin, launch_pin), pressure=pressure)


def run_studio_workers(command: list[str], env: dict[str, str], sock: Path, owner,
                       attestation: dict[str, str], *, pressure=None) -> None:
    for attempt in range(3):  # One initial worker and at most two replacements per app launch.
        if owner_gone(owner):
            return
        reader, writer = os.pipe()
        try:
            with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, start_new_session=True, pass_fds=(writer,),
                                  env={**env, 'JARVIS_STUDIO_WATCH_PARENT': '1',
                                       'JARVIS_STUDIO_EVENT_FD': str(writer)}) as child:
                try:
                    os.close(writer)
                    writer = None
                    identity = wait_studio(child, sock, owner=owner)
                    print('JARVIS_STUDIO_RECOVERED' if attempt else
                          'JARVIS_STUDIO_READY ' + json.dumps(attestation), flush=True)
                    try:
                        recover = wait_for_owner(child, owner, events=reader, pressure=pressure)
                    except UnsafeVoicePressure:
                        remove_worker_socket(sock, identity)
                        raise
                finally:
                    stop_studio(child, group=True)
        finally:
            if writer is not None:
                os.close(writer)
            os.close(reader)
        if not recover or owner_gone(owner):
            return
        if attempt == 2:
            raise RuntimeError('Studio worker exceeded its recovery budget')
        print('JARVIS_STUDIO_RECOVERING', flush=True)
        # A fresh inode invalidates every previous worker's scoped lease.
        remove_worker_socket(sock, identity)


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == '--supervise':
        try:
            supervise(Path(sys.argv[2]))
        except UnsafeVoicePressure:
            return 75
        return 0
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--backend', type=Path, required=True, help='Reviewed backend source and test .venv')
    parser.add_argument('--runtime', required=True, type=Path, help='Reviewed private interpreter closure')
    parser.add_argument('--pinned', required=True, type=Path, help='Reviewed private Studio closure')
    parser.add_argument('--manifest', required=True, type=Path, help='Owner-reviewed private Jarvis2 binding JSON')
    parser.add_argument('--manifest-sha256', required=True, help='Independently reviewed binding digest')
    parser.add_argument('--reference', required=True, type=Path, help='Owner-private reference bytes')
    parser.add_argument('--preflight', action='store_true', help='Start only local Studio, no mic, playback or inference')
    parser.add_argument('--owner-fixture', action='store_true', help='Open the signed test app with fixture Runtime')
    parser.add_argument('--connected-host', action='store_true', help='Owner-approved functional test; not an Electron egress isolation test')
    args = parser.parse_args()
    if args.preflight == args.owner_fixture or (args.owner_fixture and not sys.stdin.isatty()):
        parser.error('Select --preflight or run --owner-fixture from the owner’s Terminal')
    if args.connected_host and not args.owner_fixture:
        parser.error('--connected-host requires --owner-fixture')
    os.umask(0o077)
    runtime = args.runtime.resolve()
    pinned = args.pinned.resolve()
    studio = pinned / 'studio-project'
    hub = Path.home() / '.cache/huggingface/hub'
    tts = hub / f'models--k2-fsa--OmniVoice/snapshots/{MODEL}'
    asr = hub / f'models--mlx-community--whisper-large-v3-turbo/snapshots/{ASR}'
    python = runtime / 'python/bin/python3.11'
    frontend = Path(__file__).resolve().parents[2]
    app = frontend / 'release/acceptance/J.A.R.V.I.S.app'
    codesign = '/usr/bin/codesign'
    subprocess.run([codesign, '--verify', '--deep', '--strict', str(app)], check=True)
    signature = subprocess.run([codesign, '-d', '--verbose=4', str(app)], check=True, capture_output=True, text=True)
    if (f'CDHash={APP_PIN}' not in signature.stderr.splitlines()
            or digest(app / 'Contents/MacOS/jarvis-wake-listener') != WAKE_PIN
            or digest(app / 'Contents/Resources/app.asar') != ASAR_PIN
            or digest(runtime / 'closure.sha256.json') != PY_PIN):
        raise ValueError('Acceptance application or runtime pin changed')
    verify_artifacts(runtime, pinned, tts, asr)
    manifest = read_private(args.manifest, 32_768)
    ref = read_private(args.reference, 16 * 1024 * 1024)
    binding_pin = args.manifest_sha256
    fields = json.loads(manifest)
    if (hashlib.sha256(manifest).hexdigest() != binding_pin or fields.get('checkpoint') != str(tts)
            or fields.get('reference_sha256') != hashlib.sha256(ref).hexdigest()):
        raise ValueError('Binding or reference does not match owner-reviewed evidence')

    with tempfile.TemporaryDirectory(prefix='j2a.', dir='/private/tmp') as folder:
        state = Path(folder)
        for p in ('data/voices', 'home', 'tmp', 'vault', 'user-data'):
            (state / p).mkdir(parents=True)
        for file, body in (('binding.json', manifest), ('data/voices/reference.mp3', ref),
                           ('studio-entry.py', Path(__file__).with_name('jarvis2-studio.py').read_bytes())):
            path = state / file
            path.write_bytes(body)
            path.chmod(0o400)
        sock = state / 'studio.sock'
        env = dict(SYSTEM, HOME=str(state / 'home'), TMPDIR=str(state / 'tmp'),
                   OMNIVOICE_JARVIS_SOCKET=str(sock), OMNIVOICE_MODEL=str(tts),
                   OMNIVOICE_JARVIS_BINDING_FILE=str(state / 'binding.json'), OMNIVOICE_JARVIS_TOKEN=secrets.token_hex(32))
        studio_args = ['-I', '-S', '-B', str(state / 'studio-entry.py')]
        pins = ['--runtime', str(runtime), '--studio', str(studio), '--asr', str(asr)]
        # Third-party startup errors may include private manifest values. Never persist them.
        with subprocess.Popen([SANDBOX, '-p', seatbelt(state, sock), str(python), *studio_args, 'api', *pins],
                              env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as server:
            try:
                wait_studio(server, sock)
                print('Pinned Studio is ready. No inference or playback performed.', flush=True)
                if args.owner_fixture:
                    launch_fixture(args.backend.resolve(), app, state, seatbelt(state, sock, backend=True),
                                   str(python), [*studio_args, 'mcp', *pins], env, binding_pin,
                                   connected_host=args.connected_host)
            finally:
                stop_studio(server)
    return 0


def launch_fixture(backend: Path, app: Path, state: Path, profile: str, python: str, mcp_args: list[str],
                   mcp_env: dict[str, str], binding_pin: str, *, connected_host: bool) -> None:
    import plistlib

    if connected_host:
        print('Connected-host fixture: Studio and backend stay local. Electron egress isolation is not being tested.',
              flush=True)
    else:
        # An offline snapshot is not a process firewall.
        subprocess.run([sys.executable, '-I', '-B', str(Path(__file__).with_name('offline-network-check.py'))], check=True)
    for port in (PORT, 9):
        with socket.socket() as port_check:
            port_check.bind(('127.0.0.1', port))  # Refuse conflicting listeners.
    bundle = plistlib.loads((app / 'Contents/Info.plist').read_bytes())
    if bundle.get('CFBundleIdentifier') != 'ai.jarvis.sprint19.acceptance':
        raise ValueError('Unexpected acceptance bundle identity')
    env = fixture_environment(backend, state, profile, python, mcp_args, mcp_env, binding_pin)
    print('Use the app tray to grant BOTH local input and Jarvis2 output. Click Arm JARVIS audio. '
          'Check actual wake, speech, and playback, then revoke and quit. Runtime is a fixture.', flush=True)
    subprocess.run([str(app / 'Contents/MacOS' / bundle['CFBundleExecutable']),
                    f'--user-data-dir={state / "user-data"}', '--disable-background-networking', '--disable-quic',
                    '--proxy-server=http://127.0.0.1:9', '--proxy-bypass-list=127.0.0.1',
                    '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'], env=env, check=True)


def fixture_environment(backend: Path, state: Path, profile: str, python: str, mcp_args: list[str],
                        mcp_env: dict[str, str], binding_pin: str) -> dict[str, str]:
    import shlex

    source = state / 'backend'
    shutil.copytree(backend / 'app', source / 'app', ignore=shutil.ignore_patterns('__pycache__', '.env*'))
    for name in ('main.py', 'desktop_backend.py'):
        shutil.copyfile(backend / name, source / name)
    interpreter = backend / '.venv/bin/python'
    if not os.access(interpreter, os.X_OK):
        raise ValueError('Reviewed test backend interpreter is missing')
    (source / 'voice_fixture.py').write_text(
        'from app.llm.orchestrator import llm_provider\n'
        'from desktop_backend import main\n'
        'llm_provider.stream = lambda **kw: (text for text in ("The local voice fixture is ready.",))\n'
        'llm_provider.chat = lambda **kw: "The local voice fixture is ready."\nmain()\n')
    wrapper = source / '.venv/bin/python'
    wrapper.parent.mkdir(parents=True)
    wrapper.write_text('#!/bin/bash\nset -eu\n[[ "$1" = -m && "$2" = desktop_backend ]] || exit 1\nshift 2\n'
                       f'exec /usr/bin/sandbox-exec -p {shlex.quote(profile)} {shlex.quote(str(interpreter))} '
                       '-m voice_fixture "$@"\n')
    wrapper.chmod(0o700)
    config, launch_pin = write_mcp_config(state, python, mcp_args, mcp_env)
    return dict(PATH='/usr/bin:/bin:/usr/sbin:/sbin', HOME=str(state / 'home'), CFFIXED_USER_HOME=str(state / 'home'),
                TMPDIR=str(state / 'tmp'), JARVIS_ISOLATED_TEST='1', JARVIS_START_HIDDEN='0',
                JARVIS_BACKEND_DIR=str(source), JARVIS_BACKEND_PORT=str(PORT), BASE_URL='http://127.0.0.1:9',
                NVIDIA_API_KEY='fixture', DEFAULT_MODEL='meta/llama-3.3-70b-instruct',
                VAULT_PATH=str(state / 'vault'), PYTHONDONTWRITEBYTECODE='1',
                **backend_voice_environment(config, binding_pin, launch_pin))


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f'Jarvis2 acceptance stopped ({type(exc).__name__}).', file=sys.stderr)
        raise SystemExit(1) from None
