"""Release-pinned Bolt evidence for a future desktop broker, never dispatch authority."""
import hashlib
import json
import os
from pathlib import Path

from app.providers.catalogue import MAX_BYTES, CatalogueEntry, QualificationObservation
from app.providers.models import ProviderCapability
from app.providers.qualification_operator import _open_private, _private_directory, read_reviewed_scope_a

# Public source omits owner-private release pins. Test fixtures never activate a native grant.
_CATALOGUE_PIN: str | None = None
_EVIDENCE_PIN: str | None = None


def read_desktop_bolt_evidence(root: Path) -> CatalogueEntry:
    """Read private facts using source constants; no runtime override or fresh observation."""
    if _CATALOGUE_PIN is None or _EVIDENCE_PIN is None:
        raise ValueError('No reviewed trial pins installed')
    if not root.is_absolute() or root.resolve() != root:
        raise PermissionError('Expected the canonical private qualification directory')
    record = read_reviewed_scope_a(root, catalogue_sha256=_CATALOGUE_PIN, evidence_sha256=_EVIDENCE_PIN)
    entry = _catalogue_route(root, record.model)
    observation = QualificationObservation(verified_at=record.verified_at,
                                           capabilities=(ProviderCapability.CHAT,), latency_ms=2910)
    return entry.model_copy(update={'observations': (observation,)})


def reviewed_bolt_route(root: Path) -> CatalogueEntry:
    """Verify historical pins for renewal only. Never return a CHAT observation here."""
    from app.providers.qualification_operator import _check_trial_pin, _historical_trial

    if not root.is_absolute() or root.resolve() != root or not _CATALOGUE_PIN or not _EVIDENCE_PIN:
        raise PermissionError('Missing reviewed release evidence')
    record, trial = _historical_trial(root, _CATALOGUE_PIN)
    _check_trial_pin(record, trial, _EVIDENCE_PIN)
    return _catalogue_route(root, record.model)


def _catalogue_route(root: Path, model: str) -> CatalogueEntry:
    directory = root / 'authorized-catalogue-get'
    _private_directory(directory)
    with os.fdopen(_open_private(directory / 'nvidia.json', os.O_RDONLY), 'rb') as file:
        raw = file.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES or hashlib.sha256(raw).hexdigest() != _CATALOGUE_PIN:
        raise ValueError('Not the reviewed catalogue snapshot')
    entries = [CatalogueEntry.model_validate(row) for row in json.loads(raw)]
    bolt = [entry for entry in entries if entry.id == model]
    if (len(bolt) != 1 or not bolt[0].available or any(entry.observations for entry in entries)
            or len(entries) != len({entry.id for entry in entries})):
        raise ValueError('Invalid reviewed Bolt catalogue entry')
    return bolt[0]
