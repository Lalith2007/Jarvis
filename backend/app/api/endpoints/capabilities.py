from fastapi import APIRouter

from app.capabilities.registry import capability_registry

router = APIRouter(prefix="/capabilities", tags=["capabilities"])


@router.get("")
def get_capabilities():
    entries = []
    for status in capability_registry.get_all_status():
        entry = status.model_dump(exclude={'manifest'})
        if not status.metrics.execution_count:
            entry['metrics'] = None  # Preserve the legacy list endpoint's shape.
        entries.append({**status.manifest.model_dump(), **entry})
    return {'capabilities': entries, 'count': len(entries)}


@router.get("/metrics")
def get_capability_metrics():
    """Per-capability execution metrics (Sprint 13.1 observability)."""
    metrics = capability_registry.metrics()
    return {
        "metrics": {cid: m.model_dump() for cid, m in metrics.items()},
        "count": len(metrics),
    }


@router.get("/health")
def get_capability_health():
    return capability_registry.health()
