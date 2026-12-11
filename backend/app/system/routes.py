from fastapi import APIRouter

from app.system.models import SystemSnapshot
from app.system.service import system_telemetry
from app.athena.registry import model_registry

router = APIRouter(prefix="/system", tags=["system"])


@router.get("/snapshot", response_model=SystemSnapshot)
def system_snapshot() -> SystemSnapshot:
    return system_telemetry.snapshot(include_host_details=False)

@router.get("/models")
def get_models():
    return [p.model_dump() for p in model_registry.list_profiles()]

@router.get("/health")
def get_health():
    return {"status": "ok", "service": "jarvis-backend", "protocol": 1}


@router.get("/ready")
def get_readiness():
    from app.config.settings import DESKTOP_LOCAL_ONLY

    status = get_health()
    if DESKTOP_LOCAL_ONLY:
        from app.mcp.manager import mcp_manager
        from app.mcp.models import MCPConnectionStatus
        from app.voice.binding import Jarvis2Binding

        ready = False
        client = mcp_manager.get_client('omnivoice')
        if client is not None and client.get_status() == MCPConnectionStatus.READY:
            try:
                ready = Jarvis2Binding.from_provision(client) is not None
            except PermissionError:
                pass
        status['studio_binding_ready'] = ready
    return status
