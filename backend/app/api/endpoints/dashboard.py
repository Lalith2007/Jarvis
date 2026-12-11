from fastapi import APIRouter

from app.api.session import ConversationScope
from app.system.service import system_telemetry
from app.mission.service import mission_service
from app.mcp.registry import mcp_registry
from app.capabilities.registry import capability_registry
from app.athena.registry import model_registry

router = APIRouter(prefix="/dashboard", tags=["dashboard"])

@router.get("")
def get_dashboard_snapshot(session_id: ConversationScope):
    # A unified snapshot for initial load
    return {
        "system": system_telemetry.snapshot(include_host_details=False).model_dump(),
        "missions": [m.model_dump() for m in mission_service.for_session(session_id)],
        "mcp_servers": [s.model_dump() for s in mcp_registry.list_servers()],
        "runtime_sessions": [],
        "capabilities": [cap.model_dump() for cap in capability_registry.get_all_status()],
        "models": [p.model_dump() for p in model_registry.all().values()]
    }
