"""One Electron-owned text grant. Control and reply frames use owned stdio only."""
import json
import os
import sys
from contextlib import closing
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Event, Thread
from time import monotonic
from typing import TextIO

from app.agents.hermes.service import hermes
from app.capabilities.builtin import register_builtins
from app.llm.hosted_broker_ipc import spawn_hosted_broker
from app.llm.hosted_conversation import BOLT_MODEL
from app.llm.hosted_text import DesktopTypedInput, HostedTextSession
from app.security.conversation import new_session

_MAX_FRAME = 32 * 1024
TEST_MINUTES = 1
_ATTEMPTS = 10


def run_test_grant(state: Path, wire: TextIO) -> None:
    def send(kind: str, **fields) -> None:
        print(json.dumps({'type': kind, **fields}, separators=(',', ':')), file=wire, flush=True)

    # Electron starts this lane only in the separately sealed, network-denied Test package.
    fixture = Path(__file__).resolve().parents[2] / 'desktop_hosted_fixture.py'
    if not state.is_absolute() or not fixture.is_file():
        raise PermissionError('Hosted conversation unavailable')
    owner, credential = new_session()
    cancel = Event()
    inbox: Queue = Queue(maxsize=1)
    register_builtins()
    command = [sys.executable, '-E', '-s', '-B', str(fixture)]
    with spawn_hosted_broker(command, owner=owner, model=BOLT_MODEL, minutes=TEST_MINUTES,
                             state_dir=state) as (broker, child):
        lane = HostedTextSession(owner, broker)

        def receive() -> None:
            try:
                with os.fdopen(os.dup(sys.stdin.fileno()), 'rb') as pipe:
                    while frame := pipe.readline(_MAX_FRAME + 1):
                        if len(frame) > _MAX_FRAME or not frame.endswith(b'\n'):
                            break
                        inbox.put_nowait(DesktopTypedInput.model_validate_json(frame))
            except (OSError, ValueError, Full):
                pass
            finally:
                cancel.set()
                lane.revoke()

        Thread(target=receive, name='hosted-desktop-owner', daemon=True).start()
        broker.wait_ready(owner)
        deadline = monotonic() + TEST_MINUTES * 60
        send('ready')
        remaining = _ATTEMPTS
        while remaining and not cancel.is_set() and monotonic() < deadline and child.poll() is None:
            try:
                submission = inbox.get(timeout=0.1)
            except Empty:
                continue
            remaining -= 1
            mission_id = None
            try:
                with closing(hermes.hosted_text(lane, credential, submission, cancel_event=cancel)) as stream:
                    for event in stream:
                        if cancel.is_set():
                            return
                        if event.type != 'chunk':
                            break
                        mission_id = event.mission_id
                        send('chunk', content=event.content)
                    else:
                        if mission_id and not cancel.is_set():
                            broker.require_live(owner)
                            send('done', mission=mission_id)
                            continue
            except Exception:
                if cancel.is_set():
                    return
            send('error')
            return


if __name__ == '__main__':
    try:
        # Keep legacy desktop diagnostics off the private reply protocol.
        with os.fdopen(os.dup(sys.stdout.fileno()), 'w', encoding='utf-8') as wire:
            os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
            run_test_grant(Path(os.environ['JARVIS_DESKTOP_STATE_DIR']), wire)
    except (OSError, EOFError, ValueError, RuntimeError):
        sys.exit(1)
