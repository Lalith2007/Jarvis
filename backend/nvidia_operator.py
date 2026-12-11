"""Local operator entry point for bounded NVIDIA text qualification."""
import argparse
import hashlib
import json
import os
import stat
from pathlib import Path
from threading import Event
from time import time

BOLT = 'nvidia/nemotron-3.5-bolt-e4b'
# Accepted snapshot location is supplied by the operator; digest is independent of the path.
SNAPSHOT_SHA256 = 'ad644b041e104b046a850f0d2904761402cbf8355efacbb636f2cbf97ad31b1b'


def private_root() -> Path:
    root = Path.home() / '.local' / 'state' / 'jarvis' / 'nvidia-qualification-v1'
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    info = root.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077
            or root.resolve() != root):
        raise PermissionError('NVIDIA operator directory must be owner-private')
    return root


def run_bolt(snapshot: Path, root: Path, *, trial_sha256: str | None = None) -> str:
    from app.capabilities.builtin import register_builtins
    from app.config.settings import settings
    from app.llm.nvidia_smoke import DESTINATION
    from app.mission.store import mission_store
    from app.providers.catalogue import MAX_BYTES, CatalogueEntry
    from app.providers.qualification_operator import OperatorApproval, _open_private, run_operator_tick
    from app.providers.registry import provider_registry

    trial = trial_sha256 is not None
    with (os.fdopen(_open_private(snapshot, os.O_RDONLY), 'rb') if trial else snapshot.open('rb')) as file:
        raw = file.read(MAX_BYTES + 1)
    digest = hashlib.sha256(raw).hexdigest()
    if len(raw) > MAX_BYTES or digest != (trial_sha256 if trial else SNAPSHOT_SHA256):
        raise ValueError('Use the accepted NVIDIA catalogue snapshot')
    entries = [CatalogueEntry.model_validate(row) for row in json.loads(raw)]
    if len(entries) != len({entry.id for entry in entries}) or sum(entry.id == BOLT and entry.available for entry in entries) != 1:
        raise ValueError('Accepted snapshot has no exact Bolt deployment')
    if ((settings.BASE_URL or '').rstrip('/') != DESTINATION.removesuffix('/chat/completions')
            or not settings.NVIDIA_API_KEY):
        raise ValueError('Configure the existing NVIDIA credential and canonical endpoint first')

    count = 4 if trial else 1
    approval = OperatorApproval(expires_at=int(time()) + 300, free_requests_remaining=count, max_attempts=count,
                                max_attempts_per_day=count, min_interval_seconds=60, developer_program_free_only=True,
                                paid_overage_disabled=True, free_chat_routes={BOLT: 'plain'})
    if (root / 'approval.json').exists():
        raise PermissionError('Suspend the standing worker before a one-shot trial')
    probe_root = root / ('scope-a-bolt-v1' if trial else 'one-shot-bolt')
    probe_root.mkdir(mode=0o700, exist_ok=False)  # Retain this marker even after a failed attempt.
    sync_directory(root)
    path = probe_root / 'approval.json'
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, 'w') as file:
            file.write(approval.model_dump_json())
            file.flush()
            os.fsync(file.fileno())
        settings.NVIDIA_DISCOVERY_ENABLED = True  # Enforce managed eligibility; no lifespan or network refresh.
        mission_store.root = probe_root / 'receipts'
        provider_registry.open_catalogue(probe_root / 'catalogue.json')
        provider_registry.record_catalogue({entry.id: entry for entry in entries})
        register_builtins()
        status = run_operator_tick(root, provider_registry, Event(), approval_path=path,
                                   scope_a_trial=trial).get(BOLT, 'not_dispatched')
        if status == 'scope_a_passed':
            record = {'version': 1, 'model': BOLT, 'catalogue_sha256': digest, 'attempts': count,
                      'scope': 'synthetic-text-conversation', 'verified_at': int(time()),
                      'approval_window': approval.expires_at, 'max_output_tokens': 128}
            record_fd = os.open(probe_root / 'acceptance.json', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(record_fd, 'w') as file:
                json.dump(record, file)
                file.flush()
                os.fsync(file.fileno())
            sync_directory(probe_root)
        return status
    finally:
        path.unlink(missing_ok=True)


def run_portfolio(root: Path, snapshot: Path, catalogue_sha256: str) -> dict[str, str]:
    from app.providers.qualification_operator import _approval, _open_private, run_portfolio_tick

    path = root / 'portfolio-approval-v1.json'
    if not path.exists():
        return {}
    _approval(path, catalogue_sha256=catalogue_sha256)

    from app.capabilities.builtin import register_builtins
    from app.config.settings import settings
    from app.llm.nvidia_smoke import DESTINATION
    from app.mission.store import mission_store
    from app.providers.catalogue import MAX_BYTES, CatalogueEntry
    from app.providers.registry import provider_registry

    with os.fdopen(_open_private(snapshot, os.O_RDONLY), 'rb') as file:
        raw = file.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES or hashlib.sha256(raw).hexdigest() != catalogue_sha256:
        raise ValueError('Use the reviewed portfolio catalogue snapshot')
    entries = [CatalogueEntry.model_validate(row) for row in json.loads(raw)]
    if len(entries) != len({entry.id for entry in entries}) or any(entry.observations for entry in entries):
        raise ValueError('Expected an unqualified catalogue snapshot')
    if settings.BASE_URL != DESTINATION.removesuffix('/chat/completions') or not settings.NVIDIA_API_KEY:
        raise ValueError('Configure the existing NVIDIA credential and exact endpoint first')
    settings.NVIDIA_DISCOVERY_ENABLED = True
    mission_store.root = root / 'portfolio-receipts-v1'
    def prepare_catalogue() -> None:
        provider_registry.open_catalogue(root / 'portfolio-catalogue-v1.json')
        provider_registry.record_catalogue({entry.id: entry for entry in entries})

    register_builtins()
    return run_portfolio_tick(root, provider_registry, Event(), catalogue_sha256=catalogue_sha256,
                              prepare_catalogue=prepare_catalogue)


def sync_directory(path: Path) -> None:
    fd = os.open(path, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('status', help='Show approval presence only; does not contact NVIDIA')
    commands.add_parser('revoke', help='Remove standing probe approval; retain usage evidence')
    bolt = commands.add_parser('probe-bolt', help='Use the saved catalogue and existing key for one synthetic Bolt request')
    bolt.add_argument('--catalogue', required=True, type=Path)
    bolt.add_argument('--confirm-free-and-authorize-one-request', action='store_true', required=True)
    trial = commands.add_parser('trial-bolt', help='Run one qualification plus three fixed synthetic turns')
    trial.add_argument('--catalogue', required=True, type=Path)
    trial.add_argument('--catalogue-sha256', required=True)
    trial.add_argument('--confirm-free-and-authorize-scope-a', action='store_true', required=True)
    portfolio = commands.add_parser('portfolio-tick', help='Run at most one authorized synthetic portfolio probe')
    portfolio.add_argument('--catalogue', required=True, type=Path)
    portfolio.add_argument('--catalogue-sha256', required=True, help='Independent reviewed snapshot digest')
    args = parser.parse_args()
    try:
        root = private_root()
        if args.command == 'status':
            print('Standing approval file:', 'present' if (root / 'approval.json').exists() else 'absent')
            print('Portfolio approval file:', 'present' if (root / 'portfolio-approval-v1.json').exists() else 'absent')
            print('One-shot Bolt lane:', 'already opened' if (root / 'one-shot-bolt').exists() else 'unused')
            print('Scope A Bolt trial:', 'already opened' if (root / 'scope-a-bolt-v1').exists() else 'unused')
        elif args.command == 'revoke':
            (root / 'approval.json').unlink(missing_ok=True)
            (root / 'portfolio-approval-v1.json').unlink(missing_ok=True)
            (root / 'one-shot-bolt' / 'approval.json').unlink(missing_ok=True)
            (root / 'scope-a-bolt-v1' / 'approval.json').unlink(missing_ok=True)
            sync_directory(root)
            print('Qualification approval revoked; in-flight work cannot be recalled.')
        elif args.command == 'portfolio-tick':
            outcomes = run_portfolio(root, args.catalogue, args.catalogue_sha256)
            for model, status in outcomes.items():
                print(f'{model}: {status}')
            if not outcomes:
                print('No portfolio request admitted.')
            return 0 if all(status == 'observed_chat' for status in outcomes.values()) else 1
        else:
            status = run_bolt(args.catalogue, root, trial_sha256=getattr(args, 'catalogue_sha256', None))
            print(f'{BOLT}: {status}')
            return 0 if status in ('observed_chat', 'scope_a_passed') else 1
    except (OSError, ValueError, RuntimeError) as exc:
        print(f'NVIDIA operator stopped ({type(exc).__name__}); no automatic retry.')
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
