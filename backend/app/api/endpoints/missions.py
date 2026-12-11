from typing import List

from fastapi import APIRouter, BackgroundTasks, HTTPException, Response
from pydantic import BaseModel

from app.api.session import ConversationScope
from app.mission.controller import mission_controller
from app.mission.models import Mission, MissionPriority, MissionStatus
from app.mission.service import mission_service
from app.security.conversation import SESSION_TOKEN_HEADER, new_session

router = APIRouter(prefix="/mission", tags=["mission"])

class CreateMissionRequest(BaseModel):
    goal: str
    priority: MissionPriority = MissionPriority.NORMAL

class ReplaceMissionRequest(BaseModel):
    new_goal: str
    priority: MissionPriority = MissionPriority.NORMAL

@router.get("", response_model=List[Mission])
def get_missions(session_id: ConversationScope):
    return mission_service.for_session(session_id)

@router.get("/{mission_id}", response_model=Mission)
def get_mission(mission_id: str, session_id: ConversationScope):
    mission = mission_service.get_owned(mission_id, session_id)
    if not mission:
        raise HTTPException(status_code=404, detail="Mission not found")
    return mission

@router.get("/{mission_id}/reflection")
def get_reflection(mission_id: str, session_id: ConversationScope, response: Response):
    from app.reflection.orchestrator import reflection_orchestrator

    report = reflection_orchestrator.report(mission_id, session_id)
    if report is None:
        raise HTTPException(404, "Mission not found")
    response.headers["Cache-Control"] = "no-store"
    return report


@router.post("", response_model=dict)
def create_mission(
    request: CreateMissionRequest, background_tasks: BackgroundTasks, response: Response, session_id: ConversationScope,
):
    if session_id is None:
        session_id, credential = new_session()
        response.headers[SESSION_TOKEN_HEADER] = credential
    response.headers["Cache-Control"] = "no-store"
    mission, execution = mission_controller.create(request.goal, session_id=session_id, priority=request.priority)
    background_tasks.add_task(mission_controller.execute, mission, execution)
    return {"status": "started", "goal": request.goal, "session_id": session_id, "mission_id": mission.id}


def _control_mission(mission_id: str, session_id: str | None, action: str, response: Response) -> dict:
    mission = mission_service.get_owned(mission_id, session_id)
    if not mission:
        raise HTTPException(status_code=404, detail="Mission not found")
    result = mission_controller.control(mission, action)
    if result is None:
        raise HTTPException(status_code=409, detail="Mission cannot be controlled in its current state")
    status, in_flight = result
    if status == MissionStatus.CANCELLING:
        response.status_code = 202
    response.headers["Cache-Control"] = "no-store"
    return {"status": status, "mission_id": mission_id, "in_flight": in_flight}


@router.post("/{mission_id}/pause")
def pause_mission(mission_id: str, session_id: ConversationScope, response: Response):
    return _control_mission(mission_id, session_id, "pause", response)


@router.post("/{mission_id}/resume")
def resume_mission(mission_id: str, session_id: ConversationScope, response: Response):
    return _control_mission(mission_id, session_id, "resume", response)


@router.post("/{mission_id}/cancel")
def cancel_mission(mission_id: str, session_id: ConversationScope, response: Response):
    return _control_mission(mission_id, session_id, "cancel", response)


@router.post("/{mission_id}/replace")
def replace_mission(mission_id: str, request: ReplaceMissionRequest):
    raise HTTPException(status_code=501, detail="Mission replacement is disabled during stabilization")


@router.post("/{mission_id}/priority")
def set_mission_priority(mission_id: str, priority: MissionPriority, session_id: ConversationScope):
    mission = mission_service.get_owned(mission_id, session_id)
    if not mission:
        raise HTTPException(status_code=404, detail="Mission not found")
    mission.priority = priority
    return {"status": "updated", "mission_id": mission_id, "priority": priority.value}
