"""Entry point for the verified private Studio sidecar, not the installed app."""
import argparse
import asyncio
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

MAX_AUDIO = 2 * 1024 * 1024
SAMPLE_RATE = 16_000
DECODE_SECONDS = 31  # Renderer caps capture at 30 seconds; allow container padding.
CHECKPOINT = 'c5fdb5ccb189668d56333f77ba2629f4cd7535f4'
WHISPER = 'a4aaeec0636e6fef84abdcbe3544cb2bf7e9f6fb'


class VoiceResourcesBusy(RuntimeError):
    pass


class VoiceResourcesUnavailable(RuntimeError):
    pass


def memory_pressure() -> int | None:
    """Read the Darwin pressure level without launching an unrelated child."""
    import ctypes

    level = ctypes.c_int()
    size = ctypes.c_size_t(ctypes.sizeof(level))
    query = ctypes.CDLL(None).sysctlbyname
    query.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t),
                      ctypes.c_void_p, ctypes.c_size_t]
    query.restype = ctypes.c_int
    if query(b'kern.memorystatus_vm_pressure_level', ctypes.byref(level), ctypes.byref(size), None, 0):
        return None
    return level.value if size.value == ctypes.sizeof(level) else None


class VoiceResourceCoordinator:
    """Serialize shared-memory inference at the protected sidecar boundary."""

    def __init__(self, report=None, *, pressure=None) -> None:
        self._pressure = pressure
        self._busy = False
        self.unavailable = False
        self._report = report or (lambda _: None)

    async def run(self, operation, *, kind: bytes = b'S'):
        # All admission and release run on the owning API event loop, without a queue.
        if self.unavailable:
            raise VoiceResourcesUnavailable
        if self._busy:
            raise VoiceResourcesBusy
        # Critical pressure or unreadable telemetry: decline this job before
        # touching audio. No queued retry and no poisoning an idle worker.
        if self._pressure is not None and self._pressure() not in (1, 2):
            raise VoiceResourcesUnavailable
        self._busy = True
        try:
            self._report(kind)
            response = await operation()
            self.unavailable = response.status_code >= 500
            return response
        except (asyncio.CancelledError, Exception):
            # A timed-out or cancelled await can leave a native worker running.
            self.unavailable = True
            raise
        finally:
            self._busy = False
            self._report(b'F' if self.unavailable else b'D')


def private_dir(path: Path) -> Path:
    info = path.lstat()
    if (not path.is_absolute() or path.resolve() != path or not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.getuid() or info.st_mode & 0o077):
        raise PermissionError('Studio state must be owner-private')
    return path


def transcribe_english(audio: bytes, checkpoint: Path) -> str:
    import mlx_whisper
    import numpy as np
    from faster_whisper.vad import get_speech_timestamps

    if len(audio) >= 44 and audio.startswith(b'RIFF') and audio[8:12] == b'WAVE':
        codec = 'wav'
    elif len(audio) >= 32 and audio.startswith(b'\x1a\x45\xdf\xa3'):
        codec = 'matroska'
    else:
        raise ValueError('Unsupported voice format')
    decoded = subprocess.run(
        ['ffmpeg', '-v', 'error', '-nostdin', '-protocol_whitelist', 'pipe', '-f', codec, '-i', 'pipe:0',
         '-map', '0:a:0', '-t', str(DECODE_SECONDS), '-ar', str(SAMPLE_RATE), '-ac', '1', '-f', 's16le', 'pipe:1'],
        input=audio, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True, timeout=10,
    ).stdout
    if not 0 < len(decoded) < DECODE_SECONDS * SAMPLE_RATE * 2:
        raise ValueError('Unsupported decoded duration')
    samples = np.frombuffer(decoded, dtype='<i2').astype(np.float32) / 32768.0
    # Whisper's own no-speech scores did not reject silent synthetic clips.
    # Gate on the pinned Silero model; pass the complete waveform to Whisper.
    if not get_speech_timestamps(samples):
        return ''
    result = mlx_whisper.transcribe(
        samples, path_or_hf_repo=str(checkpoint), language='en', task='transcribe',
        word_timestamps=False, condition_on_previous_text=False,
        initial_prompt='JARVIS, Athena, Hermes, OmniVoice.',
    )
    return result['text'].strip()


def start_api(socket: Path, asr: Path, state: Path) -> None:
    import uvicorn
    from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
    from fastapi.responses import JSONResponse
    from api.routers.generation import generate_speech
    from core.db import db_conn, ensure_schema
    from services.asr_backend import ASRTimeoutError, MLXWhisperBackend, run_transcribe_guarded
    from services.model_manager import _gpu_pool
    from services.jarvis_voice_binding import Binding, _read_manifest
    from services.jarvis_conditioning_cache import cache

    # Preserve the frozen Studio lease and binding validation; build conditioning anew each request.
    def uncached(_key, check, build):
        check()
        result = build()
        check()
        return result

    cache.get_or_build = uncached
    available, _ = MLXWhisperBackend.is_available()
    if not available or asr.name != WHISPER or not asr.is_dir():
        raise ValueError('Reviewed MLX Whisper is unavailable')

    binding = Binding.model_validate_json(_read_manifest())
    if binding.checkpoint != os.environ['OMNIVOICE_MODEL']:
        raise ValueError('Studio checkpoint binding changed')
    reference = state / 'data' / 'voices' / 'reference.mp3'
    info = reference.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o277
            or info.st_nlink != 1):
        raise PermissionError('Studio reference must be owner-read-only')
    ensure_schema()
    with db_conn() as db:
        db.execute('INSERT OR IGNORE INTO voice_profiles (id,name,kind,language,ref_audio_path) VALUES (?,?,?,?,?)',
                   (binding.profile_id, 'Jarvis2', 'clone', 'English', reference.name))
    binding.reference_bytes()  # Reverify profile and exact reference without decoding, logging, or loading weights.

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    events = os.environ.get('JARVIS_STUDIO_EVENT_FD')
    if events is not None:
        fd = int(events)
        os.set_inheritable(fd, False)
        os.set_blocking(fd, False)
        if not stat.S_ISFIFO(os.fstat(fd).st_mode):
            raise ValueError('Studio supervisor pipe required')
        resources = VoiceResourceCoordinator(report=lambda event: os.write(fd, event), pressure=memory_pressure)
    else:
        resources = VoiceResourceCoordinator(pressure=memory_pressure)
    app.post('/generate')(generate_speech)

    @app.middleware('http')
    async def private_socket_only(request: Request, call_next):
        if request.client is not None:
            return JSONResponse({'detail': 'Private Studio socket required'}, status_code=403)
        if request.method == 'POST':
            size = request.headers.get('content-length', '')
            if not re.fullmatch(r'[0-9]{1,7}', size) or int(size) > MAX_AUDIO + 8192:
                return JSONResponse({'detail': 'Studio request exceeds limit'}, status_code=413)
            if request.url.path in ('/generate', '/transcribe'):
                try:
                    kind = b'T' if request.url.path == '/transcribe' else b'S'
                    return await resources.run(lambda: call_next(request), kind=kind)
                except VoiceResourcesBusy:
                    return JSONResponse({'detail': 'Studio is already processing audio'}, status_code=409)
                except VoiceResourcesUnavailable:
                    return JSONResponse({'detail': 'Studio requires a restart'}, status_code=503)
        return await call_next(request)

    @app.get('/health')
    async def health():
        if resources.unavailable:
            return JSONResponse({'status': 'unavailable'}, status_code=503)
        return {'status': 'ok', 'asr': 'mlx-whisper', 'conditioning_cache': False}

    @app.post('/transcribe')
    async def transcribe(audio: UploadFile = File(...), language: str | None = Form(default=None)):
        if audio.size is None or not 0 < audio.size <= MAX_AUDIO or language not in (None, 'en'):
            raise HTTPException(400, 'Unsupported Studio input')
        data = await audio.read(MAX_AUDIO + 1)
        if not 0 < len(data) <= MAX_AUDIO:
            raise HTTPException(400, 'Unsupported Studio input')
        try:
            text = await run_transcribe_guarded(_gpu_pool, lambda: transcribe_english(data, asr), what='Dictation')
        except ASRTimeoutError:
            raise HTTPException(504, 'Transcription timed out') from None
        except (ValueError, subprocess.SubprocessError):
            raise HTTPException(422, 'Transcription could not decode this input') from None
        except (RuntimeError, OSError):
            raise HTTPException(503, 'Local transcription worker unavailable') from None
        return {'text': text, 'language': 'en'}

    server = uvicorn.Server(uvicorn.Config(app, uds=str(socket), proxy_headers=False, access_log=False,
                                           log_level='warning', timeout_graceful_shutdown=5))
    if os.environ.get('JARVIS_STUDIO_WATCH_PARENT') == '1':
        from threading import Thread

        def parent_exit() -> None:
            try:
                os.read(sys.stdin.fileno(), 1)
            finally:
                server.should_exit = True

        Thread(target=parent_exit, name='studio-parent-watch', daemon=True).start()
    server.run()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('api', 'mcp'))
    parser.add_argument('--runtime', required=True, type=Path)
    parser.add_argument('--studio', required=True, type=Path)
    parser.add_argument('--asr', required=True, type=Path)
    args = parser.parse_args()
    if (sys.platform != 'darwin' or not (sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode)
            or Path(sys.executable) != args.runtime / 'python/bin/python3.11'
            or not all(Path(p).is_relative_to(args.runtime / 'python') for p in sys.path)):
        raise ValueError('Studio requires its pinned isolated interpreter')
    socket = Path(os.environ['OMNIVOICE_JARVIS_SOCKET'])
    state = private_dir(socket.parent)
    if (not re.fullmatch(r'[a-f0-9]{64}', os.environ['OMNIVOICE_JARVIS_TOKEN'])
            or Path(os.environ['OMNIVOICE_MODEL']).name != CHECKPOINT
            or Path(os.environ['OMNIVOICE_JARVIS_BINDING_FILE']) != state / 'binding.json'):
        raise ValueError('Unsupported Studio launch configuration')
    os.umask(0o077)
    ffmpeg = args.runtime / 'bin' / 'ffmpeg'
    os.environ.update(PATH=f'{ffmpeg.parent}:/usr/bin:/bin', FFMPEG_PATH=str(ffmpeg),
                      HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', OMNIVOICE_DATA_DIR=str(state / 'data'),
                      OMNIVOICE_TTS_BACKEND='omnivoice', OMNIVOICE_ASR_BACKEND='mlx-whisper')
    sys.path.extend((str(args.studio), str(args.studio / 'backend'), str(args.runtime / 'site-packages')))
    if args.mode == 'api':
        if socket.exists() or socket.is_symlink():
            raise FileExistsError('Studio socket is already present')
        # Upstream config prepends system FFmpeg locations; do not let them override the pinned sidecar.
        from core import config  # noqa: F401
        os.environ['PATH'] = f'{ffmpeg.parent}:/usr/bin:/bin'
        start_api(socket, args.asr, state)
    else:
        import runpy
        sys.argv = ['mcp_server']
        runpy.run_module('backend.mcp_server', run_name='__main__')


if __name__ == '__main__':
    main()
