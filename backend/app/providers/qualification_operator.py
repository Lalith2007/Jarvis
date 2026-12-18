"""Desktop operator's opt-in, probe-only NVIDIA policy. Never grants user traffic."""
import fcntl
import hashlib
import hmac
import json
import math
import os
import stat
from collections.abc import Callable
from pathlib import Path
from threading import Event
from time import time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.providers.catalogue import ModelID
from app.providers.models import ProviderCapability
from app.providers.qualification import (CONVERSATION_V1, MAX_OUTPUT_TOKENS, QualificationEvidence,
                                         QualificationProbe, StandingQualification, valid_measured_usage)
from app.providers.registry import ProviderRegistry

# Scheduling hints, not an allowlist, a capability claim, or an Athena route.
PRIORITY = (
    'nvidia/nemotron-3.5-bolt-e4b',
    'nvidia/nemotron-3-ultra-550b-a55b',
    'z-ai/glm-5.3-flash',
    'minimaxai/minimax-m3.1-flash',
    'mistralai/mistral-large-4-1t-a52b',
    'nvidia/nemotron-3.5-lightning-30b-a3b',
    'poolside/laguna-xs-2.1',
    'moonshotai/kimi-k3.1-pro',
    'nvidia/nemotron-3.5-super-vl-120b-a12b',
)
MAX_POLICY_BYTES = 32_768
MAX_JOURNAL_BYTES = 524_288
RECHECK_AFTER_SECONDS = 7 * 86400


class OperatorApproval(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)

    expires_at: int
    free_requests_remaining: int = Field(ge=1, le=1_000_000)
    max_attempts: int = Field(ge=1, le=64)
    max_attempts_per_day: int = Field(ge=1, le=5)
    min_interval_seconds: int = Field(ge=60, le=3600)
    recheck_after_seconds: int = Field(default=RECHECK_AFTER_SECONDS, ge=3600, le=30 * 86400)
    developer_program_free_only: Literal[True]
    paid_overage_disabled: Literal[True]
    # Exact reviewed chat contracts with hosted free access. No wildcards.
    free_chat_routes: dict[ModelID, Literal['plain', 'disable_thinking']] = Field(min_length=1, max_length=128)


class PortfolioApproval(OperatorApproval):
    approved_at: int
    qualification_class: Literal['observed-chat-v1']
    catalogue_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    free_requests_remaining: int = Field(ge=1, le=6)
    max_attempts: int = Field(ge=1, le=6)
    free_chat_routes: dict[ModelID, Literal['plain', 'disable_thinking']] = Field(min_length=1, max_length=6)


class ScopeAAcceptance(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, frozen=True)

    version: Literal[1]
    model: ModelID
    catalogue_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    attempts: Literal[4]
    scope: Literal['synthetic-text-conversation']
    verified_at: int
    approval_window: int
    max_output_tokens: Literal[128]


def _private_directory(path: Path) -> None:
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PermissionError('Qualification directory must be owner-private')


def _open_private(path: Path, flags: int) -> int:
    fd = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_nlink != 1:
        os.close(fd)
        raise PermissionError('Qualification file must be owner-private')
    return fd


def read_scope_a_acceptance(root: Path, *, catalogue_sha256: str,
                            max_age_seconds: int = RECHECK_AFTER_SECONDS) -> ScopeAAcceptance:
    """Validate private operator evidence, not a B grant or a same-UID tamper boundary."""
    record, _ = _validate_scope_a(root, catalogue_sha256, max_age_seconds)
    return record


def read_reviewed_scope_a(root: Path, *, catalogue_sha256: str, evidence_sha256: str,
                          max_age_seconds: int = RECHECK_AFTER_SECONDS) -> ScopeAAcceptance:
    """Validate against independent release pins, never pins supplied by the renderer or state directory."""
    record, trial = _validate_scope_a(root, catalogue_sha256, max_age_seconds)
    _check_trial_pin(record, trial, evidence_sha256)
    return record


def _check_trial_pin(record: ScopeAAcceptance, trial: list[dict], evidence_sha256: str) -> None:
    evidence = {'record': record.model_dump(mode='json'), 'trial': trial}
    digest = hashlib.sha256(json.dumps(evidence, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    if (type(evidence_sha256) is not str or not evidence_sha256.isascii()
            or not hmac.compare_digest(digest, evidence_sha256)):
        raise ValueError('Qualification does not match reviewed Scope A evidence')


def _validate_scope_a(root: Path, catalogue_sha256: str, max_age_seconds: int
                      ) -> tuple[ScopeAAcceptance, list[dict]]:
    record, trial = _historical_trial(root, catalogue_sha256)
    if (type(max_age_seconds) is not int or not 0 < max_age_seconds <= 30 * 86400
            or not time() - max_age_seconds <= record.verified_at <= time()):
        raise ValueError('Scope A record does not match the reviewed trial')
    return record, trial


def _historical_trial(root: Path, catalogue_sha256: str) -> tuple[ScopeAAcceptance, list[dict]]:
    record_dir = root / 'scope-a-bolt-v1'
    _private_directory(root)
    _private_directory(record_dir)
    with os.fdopen(_open_private(record_dir / 'acceptance.json', os.O_RDONLY), 'rb') as file:
        raw = file.read(1025)
    if len(raw) > 1024:
        raise ValueError('Scope A record is too large')
    record = ScopeAAcceptance.model_validate_json(raw)
    now = time()
    if (record.model != PRIORITY[0] or record.catalogue_sha256 != catalogue_sha256
            or record.verified_at > now
            or not record.approval_window - 300 <= record.verified_at <= record.approval_window):
        raise ValueError('Scope A record does not match the reviewed trial')
    with os.fdopen(_open_private(root / 'attempts.jsonl', os.O_RDONLY), 'rb') as file:
        fcntl.flock(file, fcntl.LOCK_SH | fcntl.LOCK_NB)
        raw = file.read(MAX_JOURNAL_BYTES + 1)
    if len(raw) > MAX_JOURNAL_BYTES or not raw.endswith(b'\n'):
        raise ValueError('Scope A journal full or incomplete')
    rows = [json.loads(line) for line in raw.splitlines()]
    if any(not isinstance(row, dict) for row in rows):
        raise ValueError('Invalid Scope A journal')
    trial = [row for row in rows if row.get('window') == record.approval_window]
    if len(trial) != 8:
        raise ValueError('Scope A journal is missing settlements')
    expected = ('observed_chat', 'conversation_verified', 'conversation_verified', 'conversation_verified')
    starts = trial[::2]
    ends = trial[1::2]
    approval = OperatorApproval(expires_at=record.approval_window, free_requests_remaining=4, max_attempts=4,
                                max_attempts_per_day=4, min_interval_seconds=60, developer_program_free_only=True,
                                paid_overage_disabled=True, free_chat_routes={record.model: 'plain'})
    fingerprint = _approval_fingerprint(approval)
    previous = record.approval_window - 300
    for step, (start, end) in enumerate(zip(starts, ends, strict=True)):
        input_tokens, output_tokens, total = (end.get(k) for k in ('input_tokens', 'output_tokens', 'total_tokens'))
        times = (start.get('at'), end.get('at'))
        if (not all(type(t) in (int, float) and math.isfinite(t) for t in times)
                or not previous <= times[0] <= times[1] < min(record.verified_at + 1, record.approval_window)
                or any(row.get('model') != record.model or row.get('fingerprint') != fingerprint
                       or row.get('step', 0) != step for row in (start, end))
                or start.get('event') != 'start' or end.get('event') != 'end'
                or end.get('status') != expected[step] or end.get('http_status') is not None
                or not all(type(n) is int for n in (input_tokens, output_tokens, total))
                or not 1 <= input_tokens <= 4096 or not 1 <= output_tokens <= MAX_OUTPUT_TOKENS
                or total != input_tokens + output_tokens):
            raise ValueError('Scope A journal has an invalid settlement')
        previous = times[1]
    return record, trial


def _approval_fingerprint(approval: OperatorApproval) -> str:
    return hashlib.sha256(json.dumps(approval.model_dump(), sort_keys=True).encode()).hexdigest()


def _approval(path: Path, *, catalogue_sha256: str | None = None) -> OperatorApproval:
    with os.fdopen(_open_private(path, os.O_RDONLY), 'rb') as file:
        raw = file.read(MAX_POLICY_BYTES + 1)
    if len(raw) > MAX_POLICY_BYTES:
        raise ValueError('Qualification approval is too large')
    now = time()
    if catalogue_sha256 is not None:
        approval = PortfolioApproval.model_validate_json(raw)
        if approval.catalogue_sha256 != catalogue_sha256:
            raise ValueError('Portfolio approval does not match reviewed catalogue')
        if not approval.approved_at <= now < approval.expires_at <= approval.approved_at + 48 * 3600:
            raise ValueError('Portfolio approval missing or expired')
        if PRIORITY[0] in approval.free_chat_routes:
            raise ValueError('Portfolio approval cannot repeat Bolt Scope A')
        return approval
    standing = OperatorApproval.model_validate_json(raw)
    if not now < standing.expires_at <= now + 3600:
        raise ValueError('Qualification approval missing or expired')
    return standing


def _settled_journal(rows: list[dict], now: float) -> bool:
    if len(rows) % 2:
        return False
    previous = 0.0
    for start, end in zip(rows[::2], rows[1::2], strict=True):
        if (start['event'] != 'start' or end['event'] != 'end'
                or not previous <= start['at'] <= end['at'] <= now
                or any(start.get(key, 0) != end.get(key, 0) for key in ('model', 'window', 'fingerprint', 'step'))):
            return False
        previous = end['at']
    return True


def run_portfolio_tick(root: Path, registry: ProviderRegistry, stopped: Event, *,
                       catalogue_sha256: str, prepare_catalogue: Callable[[], None] | None = None) -> dict[str, str]:
    """One probe from an independently pinned, loaded catalogue. No refresh or retry."""
    if not isinstance(catalogue_sha256, str):
        raise ValueError('Portfolio requires a reviewed catalogue pin')
    return run_operator_tick(root, registry, stopped, approval_path=root / 'portfolio-approval-v1.json',
                             _portfolio_catalogue=catalogue_sha256, _prepare_catalogue=prepare_catalogue)


def run_operator_tick(root: Path, registry: ProviderRegistry, stopped: Event, *,
                      approval_path: Path | None = None, scope_a_trial: bool = False,
                      _portfolio_catalogue: str | None = None,
                      _prepare_catalogue: Callable[[], None] | None = None) -> dict[str, str]:
    """Run one standing probe or the explicit A sequence under one journal lock."""
    policy_path = approval_path if approval_path is not None else root / 'approval.json'
    if stopped.is_set() or not policy_path.exists():
        return {}
    _private_directory(root)
    approval = _approval(policy_path, catalogue_sha256=_portfolio_catalogue)
    portfolio = isinstance(approval, PortfolioApproval)
    competing_path = root / ('approval.json' if portfolio else 'portfolio-approval-v1.json')
    if competing_path.exists():
        return {}
    # A deliberate manual trial is a fixed sequence, never available to the standing worker.
    trial_size = 1 + len(CONVERSATION_V1) if scope_a_trial else 1
    if scope_a_trial and (approval_path is None or len(approval.free_chat_routes) != 1):
        raise PermissionError('Scope A requires one separately approved exact route')
    # A portfolio activation keeps its ledger key if its expiry is edited.
    window = approval.approved_at if isinstance(approval, PortfolioApproval) else approval.expires_at
    fingerprint = _approval_fingerprint(approval)
    with os.fdopen(_open_private(root / 'attempts.jsonl', os.O_CREAT | os.O_RDWR | os.O_APPEND), 'r+b') as journal:
        # Persist the journal name before the first potentially billable request.
        dir_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
        try:
            fcntl.flock(journal, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {}
        raw = journal.read(MAX_JOURNAL_BYTES + 1)
        if len(raw) > MAX_JOURNAL_BYTES or (raw and not raw.endswith(b'\n')):
            raise ValueError('Qualification journal full or incomplete')
        rows = [json.loads(line) for line in raw.splitlines()]
        if any(not isinstance(row, dict) or row.get('event') not in ('start', 'end')
               or type(row.get('at')) not in (float, int) or not math.isfinite(row['at'])
               or type(row.get('window')) is not int
               or not isinstance(row.get('model'), str) or not isinstance(row.get('fingerprint'), str)
               or (row['event'] == 'end' and not isinstance(row.get('status'), str)) for row in rows):
            raise ValueError('Invalid qualification journal')
        starts = [row for row in rows if row['event'] == 'start']
        active = [row for row in rows if row['window'] == window]
        used = {row['model'] for row in starts if row['window'] == window}
        now = time()
        active_starts = sum(row['event'] == 'start' for row in active)
        if (active_starts + trial_size > min(approval.max_attempts, approval.free_requests_remaining)
                or sum(row['at'] >= now - 86400 for row in starts) + trial_size > approval.max_attempts_per_day
                or any(row['at'] > now - approval.min_interval_seconds for row in starts)
                or any(row['fingerprint'] != fingerprint for row in active)
                or len(active) != 2 * active_starts
                or (portfolio and not _settled_journal(rows, now))
                or (scope_a_trial and active_starts != 0)
                or any(row['event'] == 'end' and row['status'] != 'observed_chat' for row in active)):
            return {}

        if _prepare_catalogue is not None:
            _prepare_catalogue()
        snapshot = registry.discovered()
        if portfolio and any(registry.legacy_exact_id(model) != model or model not in snapshot
                             or not snapshot[model].available or (snapshot[model].declared_capabilities and
                             ProviderCapability.CHAT not in snapshot[model].declared_capabilities)
                             for model in approval.free_chat_routes):
            raise ValueError('Portfolio contains an unavailable catalogue route')
        recently_observed = {row.get('probe_identity') for row in rows if row['event'] == 'end'
                             and row['status'] == 'observed_chat' and row['at'] >= now - approval.recheck_after_seconds}

        def probe_identity(model: str) -> str:
            declaration = snapshot[model].model_dump(mode='json', exclude={'discovered_at', 'observations'})
            return hashlib.sha256(json.dumps([declaration, approval.free_chat_routes[model]], sort_keys=True).encode()).hexdigest()

        candidates = [snapshot[model] for model in (*PRIORITY, *sorted(approval.free_chat_routes.keys() - set(PRIORITY)))
                      if model in snapshot and model in approval.free_chat_routes and model not in used
                      and (not snapshot[model].declared_capabilities
                           or ProviderCapability.CHAT in snapshot[model].declared_capabilities)
                      and (scope_a_trial or probe_identity(model) not in recently_observed)]

        def append(event: str, model: str, **facts: str | int | float | None) -> None:
            journal.write((json.dumps(dict(event=event, model=model, window=window,
                                           fingerprint=fingerprint, at=time(), **facts)) + '\n').encode())
            journal.flush()
            os.fsync(journal.fileno())

        def still_approved(model: str) -> bool:
            try:
                return (not stopped.is_set() and not competing_path.exists() and model in approval.free_chat_routes
                        and _approval(policy_path, catalogue_sha256=_portfolio_catalogue) == approval
                        and registry.discovered().get(model) is snapshot[model])
            except (OSError, ValueError):
                return False

        evidence: QualificationEvidence | None = None
        reserved: str | None = None
        http_status: int | None = None

        def runtime(model: str, prompt: str, maximum: int) -> QualificationEvidence:
            from app.mission.controller import mission_controller

            nonlocal evidence, reserved, http_status
            if not still_approved(model):
                raise PermissionError('Qualification approval changed')
            append('start', model)  # A crash after this line spends the attempt; never replay it.
            reserved = model
            probe = QualificationProbe(model, lambda: still_approved(model),
                                       no_thinking=approval.free_chat_routes[model] == 'disable_thinking')
            try:
                evidence = mission_controller.run_qualification(probe, prompt, maximum)
            finally:
                http_status = probe.http_status
            if (scope_a_trial or portfolio) and not valid_measured_usage(evidence):
                raise ValueError('Qualification requires complete measured usage')
            return evidence

        def settle(model: str, status: str, sample: QualificationEvidence | None, *, step: int = 0,
                   provider_status: int | None = None) -> None:
            append('end', model, status=status, probe_identity=probe_identity(model), step=step,
                   http_status=provider_status,
                   latency_ms=sample.total_latency_ms if sample is not None else None,
                   input_tokens=sample.prompt_tokens if sample is not None else None,
                   output_tokens=sample.completion_tokens if sample is not None else None,
                   total_tokens=sample.total_tokens if sample is not None else None)

        # Each mission still uses a short-lived one-request policy; only the journal grant lasts longer.
        policy = StandingQualification(expires_at=min(approval.expires_at, int(time()) + 300), requests=1,
                                       generation_requests_per_pass=0, confirm_current_free_quota=still_approved)
        results = policy.evaluate(registry, candidates, run_runtime_mission=runtime)
        if reserved is not None:
            settle(reserved, results[reserved], evidence, provider_status=http_status)
            if scope_a_trial and results[reserved] == 'observed_chat':
                # The only expected snapshot change is the successful observation just added above.
                # Pin it before the three sequential, separately reserved conversation turns.
                model = reserved
                observed = registry.discovered().get(model)
                original = snapshot[model]
                if (observed is None or observed.model_dump(exclude={'observations'}) !=
                        original.model_dump(exclude={'observations'}) or not observed.observations):
                    return {model: 'scope_a_stopped'}
                snapshot = snapshot | {model: observed}
                from app.mission.controller import mission_controller

                for step in range(1, trial_size):
                    if not still_approved(model):
                        return {model: 'scope_a_stopped'}
                    append('start', model, step=step)
                    probe = QualificationProbe(model, lambda: still_approved(model), step=step,
                                               no_thinking=approval.free_chat_routes[model] == 'disable_thinking')
                    sample = None
                    try:
                        sample = mission_controller.run_qualification(probe, probe.prompt, MAX_OUTPUT_TOKENS)
                        passed = probe.passed_conversation(sample) and still_approved(model)
                    except Exception:
                        passed = False
                    settle(model, 'conversation_verified' if passed else 'scope_a_stopped', sample, step=step,
                           provider_status=probe.http_status)
                    if not passed:
                        return {model: 'scope_a_stopped'}
                return {model: 'scope_a_passed'}
        return results
