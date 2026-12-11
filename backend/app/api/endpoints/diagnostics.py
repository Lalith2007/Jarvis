from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from app.api.endpoints.platform_ws import scoped_connections
from app.api.session import ConversationScope
from app.system.service import system_telemetry
from app.mission.service import mission_service
from app.mcp.registry import mcp_registry
from app.mcp.manager import mcp_manager
from app.mcp.config import load_configs
from app.runtime.manager import runtime_manager
from app.capabilities.registry import capability_registry
from app.athena.registry import model_registry

router = APIRouter(prefix="/diagnostics", tags=["diagnostics"])

@router.get("/system")
def get_system_diagnostics(session_id: ConversationScope):
    """
    Unified diagnostics subsystem exposing real-time operational health.
    """
    capabilities_status = capability_registry.get_all_status()
    
    # Merge configured servers and their stats
    configured_servers = {cfg.name: cfg for cfg in load_configs()}
    all_stats = mcp_manager.list_all_stats()
    
    mcp_servers = []
    # Add servers that have stats
    for name, stats in list(all_stats.items()):
        registered = mcp_registry.get_server(name)
        mcp_servers.append({
            "id": name,
            "name": name,
            "status": stats.get("status", "offline"),
            "health": "healthy" if stats.get("status") == "connected" else "degraded" if stats.get("status") == "connecting" else "offline",
            "transport": stats.get("transport", "stdio"),
            "last_error": "Connection failed" if stats.get("last_error") else None,
            "reconnect_attempts": stats.get("reconnect_attempts", 0),
            "last_heartbeat": stats.get("last_successful_connection"),
            "registered_tools": registered.tools if registered else [],
        })
        if name in configured_servers:
            del configured_servers[name]
            
    # Add any configured servers that haven't even attempted to connect
    for name, cfg in configured_servers.items():
        mcp_servers.append({
            "id": name,
            "name": name,
            "status": "configured",
            "health": "offline",
            "transport": cfg.transport,
            "last_error": None,
            "reconnect_attempts": 0,
            "last_heartbeat": None,
            "registered_tools": [],
        })
        
    all_missions = mission_service.for_session(session_id)
    active_missions = [m for m in all_missions if m.status in (
        "analyzing", "planning", "executing", "queued", "waiting", "reflecting", "cancelling",
    )]
    active_sessions_count = runtime_manager.get_statistics()["active_sessions_count"]
    
    # Calculate detailed mission metrics
    running_missions = len([m for m in all_missions if m.status == "executing"])
    queued_missions = len([m for m in all_missions if m.status == "queued" and not m.metadata.get("is_background")])
    scheduled_missions = len([m for m in all_missions if m.metadata.get("schedule_at")])
    background_missions = len([m for m in all_missions if m.metadata.get("is_background")])
    completed_missions = len([m for m in all_missions if m.status == "completed"])
    failed_missions = len([m for m in all_missions if m.status == "failed"])
    
    # Optional runtime/reflection/memory metrics
    from app.memory.engine import memory_engine
    
    memory_stats = memory_engine.statistics()
    mem_reads = memory_stats.reads if hasattr(memory_stats, "reads") else 0
    mem_writes = memory_stats.writes if hasattr(memory_stats, "writes") else 0
    
    # Calculate Capability statistics
    total_caps = len(capabilities_status)
    healthy_caps = len([c for c in capabilities_status if c.health == "healthy"])
    degraded_caps = sum(c.health == 'degraded' for c in capabilities_status)
    unknown_caps = sum(c.health == 'unknown' for c in capabilities_status)
    
    # Model statistics
    models = model_registry.all().values()
    total_models = len(models)
    
    # MCP statistics
    total_mcp = len(mcp_servers)
    connected_mcp = len([s for s in mcp_servers if getattr(s, 'status', s.get('status', 'disconnected')) == 'connected'])
    
    # A diagnostics read does not probe subsystems or grant voice access.
    return {
        "runtime_state": "online",
        "system": system_telemetry.snapshot(include_host_details=False).model_dump(),
        "subsystems": {
            "eventbus": {"status": "unknown"},
            "websockets": {"status": "session_scoped", "connected_clients": scoped_connections.count},
            "memory": {"status": "unknown"},
            "voice": {"status": "unknown"},
            "reflection": {"status": "unknown"}
        },
        "statistics": {
            "capabilities": {
                "total": total_caps,
                "healthy": healthy_caps,
                "degraded": degraded_caps,
                "unknown": unknown_caps
            },
            "mcp": {
                "total": total_mcp,
                "connected": connected_mcp
            },
            "models": {
                "total": total_models
            },
            "missions": {
                "active": len(active_missions),
                "running": running_missions,
                "queued": queued_missions,
                "scheduled": scheduled_missions,
                "background": background_missions,
                "completed": completed_missions,
                "failed": failed_missions
            },
            "memory": {
                "reads": mem_reads,
                "writes": mem_writes
            },
            "sessions": {
                "active": active_sessions_count
            }
        },
        "capabilities": [c.model_dump() for c in capabilities_status],
        "mcp_servers": mcp_servers,
        "models": [m.model_dump() for m in models],
        "active_missions": [m.model_dump() for m in active_missions if session_id and m.session_id == session_id],
        "active_sessions": [],
        "recent_errors": []
    }

@router.get("/voice_trace")
def get_voice_trace(session_id: ConversationScope):
    from app.utils.voice_trace import VoiceTrace
    return {"traces": VoiceTrace.for_session(session_id)}


class TracePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stage: Literal[
        "Audio Playback", "Barge-In", "Frontend Audio Decode", "Audio Encoding", "POST /api/voice/transcribe",
        "Wake Word", "Wake Greeting", "VAD Speech Detected", "Microphone Capture", "Frontend Parse Error",
    ]
    status: Literal["started", "success", "failed", "skipped"] = "success"
    latency_ms: float | None = Field(default=None, ge=0, allow_inf_nan=False)


@router.post("/voice_trace")
def post_voice_trace(payload: TracePayload, session_id: ConversationScope):
    from app.utils.voice_trace import VoiceTrace

    if session_id is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    VoiceTrace.log(f"Renderer: {payload.stage}", status=payload.status,
                   latency_ms=payload.latency_ms, session_id=session_id)
    return {"status": "ok"}

@router.get("/voice_profiles")
def get_voice_profiles(session_id: ConversationScope):
    """Report only the configured profile's availability, not stored identities."""
    from fastapi.responses import JSONResponse
    from app.voice.provider import omnivoice_provider

    try:
        omnivoice_provider.resolve_profile(session_id)
        return {"status": "available", "diagnostics": {"Resolution Status": "Configured profile found"}}
    except Exception:
        return JSONResponse(status_code=503, content={
            "status": "degraded", "diagnostics": {"Resolution Status": "Not ready"},
        })


@router.get("/speaker")
def get_speaker_diagnostics():
    """Speaker identity is disabled pending consent and protected storage."""
    return {"status": "disabled"}
