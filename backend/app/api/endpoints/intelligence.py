import re

from fastapi import APIRouter, HTTPException

from app.providers.catalogue import ModelID

router = APIRouter(tags=["intelligence"])


@router.post("/athena/model-catalogue/refresh")
def refresh_model_catalogue():
    # Application bearer authentication is enforced by the API middleware.
    from app.llm.provider import refresh_nvidia_catalogue

    return {"status": refresh_nvidia_catalogue()}

# These compatibility endpoints do not exercise the canonical mission path.
def _version(value: str | None) -> tuple[int, ...] | None:
    if not value or not re.fullmatch(r'[0-9]+(?:\.[0-9]+)*', value):
        return None
    parts = [int(part) for part in value.split('.')]
    while parts and not parts[-1]:
        parts.pop()
    return tuple(parts)


@router.get('/athena/model-catalogue/review')
def review_model(model: ModelID):
    """Local catalogue snapshot only; candidates never inherit observations or grants."""
    from app.providers.registry import provider_registry

    entries = provider_registry.discovered()
    current = entries.get(model)
    if current is None:
        raise HTTPException(404, 'Exact model not found in the local catalogue')
    vendor, separator, _ = model.partition('/')
    version = _version(current.version)
    candidates = []
    if separator and current.family and version is not None:
        for entry in entries.values():
            if not entry.available or entry.family != current.family or not entry.id.startswith(vendor + '/'):
                continue
            candidate = _version(entry.version)
            if candidate is not None and candidate > version:
                candidates.append((candidate, entry.id))
    return {'model': model, 'listed': current.available, 'last_seen': current.discovered_at,
            'observations': current.observations,
            'review_candidates': [name for _, name in sorted(candidates, reverse=True)]}


@router.get("/athena/status")
def athena_status():
    return {"status": "unknown", "service": "athena"}

@router.get("/planner/status")
def planner_status():
    return {"status": "unknown", "service": "planner"}

@router.get("/executor/status")
def executor_status():
    return {"status": "unknown", "service": "executor"}

@router.get("/memory/status")
def memory_status():
    return {"status": "unknown", "service": "memory"}
