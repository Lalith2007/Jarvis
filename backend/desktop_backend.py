"""Launch the owned desktop backend with a parent-lifetime pipe on stdin."""

import argparse
import logging
import os
import socket
import stat
import sys
from pathlib import Path
from threading import Thread

import uvicorn


def stop_on_owner_exit(server: uvicorn.Server) -> None:
    # Only Electron main holds the write end. A quit or crash still closes it.
    limit = 512
    try:
        # Do not hold CPython's buffered stdin lock if startup fails while we're blocked.
        with os.fdopen(os.dup(sys.stdin.fileno()), 'rb', buffering=0) as pipe:
            while frame := pipe.readline(limit + 1):
                if len(frame) > limit or not frame.endswith(b'\n'):
                    break
                try:
                    from app.voice.operator import VoiceCommand, apply_voice_command

                    apply_voice_command(VoiceCommand.model_validate_json(frame))
                except Exception:
                    logging.getLogger(__name__).warning('Desktop voice command rejected')
    finally:
        try:
            from app.security.capability_policy import revoke_desktop_voice_sessions

            revoke_desktop_voice_sessions()
        finally:
            server.should_exit = True


class DesktopServer(uvicorn.Server):
    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        await super().startup(sockets)
        if self.started and not self.should_exit:
            # The parent observes this on the owned child's pipe, not on HTTP.
            print("JARVIS_DESKTOP_LISTENING", flush=True)


def prepare_local_state() -> None:
    if os.getenv('JARVIS_DESKTOP_LOCAL_ONLY') != '1':
        return
    root = Path(os.environ['JARVIS_DESKTOP_STATE_DIR'])
    if not root.is_absolute():
        raise ValueError('Desktop runtime state path must be absolute')
    for folder in (root, root / 'vault'):
        folder.mkdir(mode=0o700, exist_ok=True)
        info = folder.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise PermissionError('Desktop runtime state must be a private directory')


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    prepare_local_state()
    server = DesktopServer(uvicorn.Config("main:app", host="127.0.0.1", port=args.port,
                                         timeout_graceful_shutdown=5))
    Thread(target=stop_on_owner_exit, args=(server,), name="desktop-parent-watch", daemon=True).start()
    server.run()


if __name__ == "__main__":
    main()
