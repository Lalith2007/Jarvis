from fastapi import APIRouter
from app.api.session import ConversationScope
from app.execution.manager import execution_manager
from app.mission.service import mission_service
from app.runtime.registry import runtime_registry
from app.runtime.manager import runtime_manager

router = APIRouter(prefix="/runtime", tags=["runtime"])

@router.get("/providers")
def get_providers():
    providers = []
    for cap, plist in runtime_registry._providers.items():
        for p in plist:
            providers.append({
                "capability": cap,
                "metadata": p.metadata.model_dump(),
                "priority": p.priority
            })
    return providers

@router.get("/sessions")
def get_sessions(session_id: ConversationScope):
    sessions = []
    for mission in mission_service.for_session(session_id):
        execution = execution_manager.get(mission.execution_id) if mission.execution_id else None
        runtime = execution.runtime_session if execution else None
        if runtime is not None:
            sessions.append({"id": runtime.id, "mission_id": mission.id, "status": runtime.status})
    return sessions

@router.get("/statistics")
def get_statistics():
    return runtime_manager.get_statistics()
