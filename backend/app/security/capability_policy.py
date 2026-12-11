"""Execution policy; plans, discovery and manifests cannot grant access."""

import time
from copy import deepcopy
from dataclasses import dataclass
from threading import RLock
from types import MappingProxyType
from typing import TYPE_CHECKING, NoReturn

from app.capabilities.core.arguments import validate_arguments
from app.capabilities.core.base import BaseCapability
from app.capabilities.core.models import CapabilityContext
from app.platform.publisher import EventPublisher

if TYPE_CHECKING:
    from app.voice.binding import Jarvis2Binding
    from app.voice.lease import Lease


@dataclass(frozen=True)
class CoreGrant:
    implementation: str
    permission: str
    scope: str


_CORE_GRANTS = MappingProxyType({
    "registry.models": CoreGrant("RegistryCapability", "read:models", "model registry"),
    "registry.capabilities": CoreGrant("CapabilityRegistryCapability", "read:capabilities", "capability registry"),
    "repository.read": CoreGrant("RepositoryReadCapability", "read:repository", "named repository documents"),
    "memory.retrieve": CoreGrant("MemoryReadCapability", "read:session-memory", "own conversation"),
    "runtime.generate": CoreGrant("RuntimeGenerateCapability", "execute:generation", "configured Runtime provider"),
    "mission.reflect": CoreGrant("ReflectorCapability", "reflect", "current mission"),
})


def catalogue_authorization(capability: BaseCapability):
    """Explain the policy class without disclosing or issuing any grant."""
    from app.capabilities import builtin
    from app.config.settings import DESKTOP_LOCAL_ONLY
    from app.mcp.capability import MCPToolCapability

    grant = _CORE_GRANTS.get(capability.id)
    if (grant and type(capability) is getattr(builtin, grant.implementation)
            and capability.manifest.permissions == [grant.permission]):
        return 'scoped_policy'
    if isinstance(capability, MCPToolCapability) and capability.argument_model is not None:
        if DESKTOP_LOCAL_ONLY and capability.id == 'mcp.omnivoice.generate_speech':
            return 'restricted'  # Packaged voice output admits only the leased Jarvis2 operation.
        if not capability.id.startswith('mcp.omnivoice.') or capability.id in _VOICE_ONLY_CAPABILITIES:
            return 'owner_approval_required'
    return 'restricted'


@dataclass(frozen=True)
class ReadOnlyMCPGrant:
    capability: BaseCapability
    client: object
    transport: object
    operation: str
    argument_model: type
    schema: dict
    permissions: tuple[str, ...]
    inputs: dict
    session_id: str
    expires: float


_MCP_GRANTS: dict[tuple[str, str], ReadOnlyMCPGrant] = {}
_MCP_LOCK = RLock()
_MAX_GRANTS = 128


@dataclass(frozen=True)
class VoiceSessionGrant:
    client: object
    transport: object
    adapters: tuple[BaseCapability, ...]
    profile_id: str | None
    expires: float
    binding: 'Jarvis2Binding | None' = None
    lease: 'Lease | None' = None


_VOICE_GRANTS: dict[str, VoiceSessionGrant] = {}
_VOICE_OPERATIONS = ("check_health", "list_voices", "transcribe", "generate_speech")
_VOICE_ONLY_CAPABILITIES = frozenset(f"mcp.omnivoice.{op}" for op in (*_VOICE_OPERATIONS, "generate_jarvis2_speech"))


def approve_voice_session(*, session_id: str, credential: str, client, profile_id: str | None = None,
                          guarded_output: bool = False, seconds: int = 300) -> None:
    """Trusted local operator hook, not a network endpoint or a planner tool."""
    from pydantic import TypeAdapter
    from app.security.conversation import owns_session
    from app.capabilities.registry import capability_registry
    from app.mcp.capability import MCPToolCapability
    from app.mcp.manager import mcp_manager
    from app.mcp.transport import StdioMCPTransport
    from app.voice.binding import Jarvis2Binding
    from app.voice.contracts import Jarvis2LeasedSynthesisInput, ProfileId, voice_contract

    if (not owns_session(session_id, credential) or not 1 <= seconds <= 900
            or mcp_manager.get_client("omnivoice") is not client or client.get_status() != "ready"):
        raise PermissionError("Cannot approve voice session")
    binding = None
    operations = _VOICE_OPERATIONS[:-1]
    if guarded_output:
        binding = Jarvis2Binding.from_provision(client)
        if binding is None or profile_id is not None:
            raise PermissionError('Studio synthesis requires verified reference identity')
        profile_id = binding.profile_id
        operations += ('generate_jarvis2_speech',)
    elif profile_id is not None:
        if isinstance(client.transport, StdioMCPTransport):
            raise PermissionError("Studio synthesis requires verified reference identity")
        TypeAdapter(ProfileId).validate_python(profile_id, strict=True)
        operations = _VOICE_OPERATIONS
    adapters = []
    for operation in operations:
        try:
            capability = capability_registry.get(f"mcp.omnivoice.{operation}")
        except ValueError:
            raise PermissionError("Voice operation unavailable") from None
        if (type(capability) is not MCPToolCapability or capability._client is not client or not capability.enabled
                or capability.manifest.permissions != ["mcp:omnivoice"] or capability.argument_model is None
                or capability.argument_model is not voice_contract("omnivoice", operation, capability._tool.input_schema)):
            raise PermissionError("Voice contract or instance mismatch")
        adapters.append(capability)
    with _MCP_LOCK:
        now = time.monotonic()
        for owner in [owner for owner, grant in _VOICE_GRANTS.items() if grant.expires <= now]:
            expired = _VOICE_GRANTS.pop(owner)
            if expired.lease is not None:
                expired.lease.close()
        if session_id in _VOICE_GRANTS or len(_VOICE_GRANTS) >= 32:
            raise PermissionError("Voice grant limit reached")
        expires = now + seconds
        lease = None
        if binding is not None and adapters[-1].argument_model is Jarvis2LeasedSynthesisInput:
            lease = binding.open_lease(expires)
        _VOICE_GRANTS[session_id] = VoiceSessionGrant(client, client.transport, tuple(adapters), profile_id, expires, binding, lease)


def revoke_voice_session(session_id: str, credential: str) -> bool:
    from app.security.conversation import owns_session

    if not owns_session(session_id, credential):
        return False
    with _MCP_LOCK:
        grant = _VOICE_GRANTS.pop(session_id, None)
        if grant is not None and grant.lease is not None:
            grant.lease.close()
        return grant is not None


def revoke_desktop_voice_sessions() -> None:
    """The trusted desktop owner's command pipe closed."""
    with _MCP_LOCK:
        for grant in _VOICE_GRANTS.values():
            if grant.lease is not None:
                grant.lease.close()
        _VOICE_GRANTS.clear()


def voice_session_grant(session_id: str | None) -> VoiceSessionGrant:
    with _MCP_LOCK:
        grant = _VOICE_GRANTS.get(session_id) if session_id else None
        if grant is None or grant.expires <= time.monotonic():
            raise PermissionError("Voice session not approved")
        return grant


def voice_input_ready(session_id: str | None) -> bool:
    from app.mcp.manager import mcp_manager

    try:
        grant = voice_session_grant(session_id)
    except PermissionError:
        return False
    return (mcp_manager.get_client("omnivoice") is grant.client
            and grant.client.transport is grant.transport and grant.client.get_status() == "ready")


def approve_read_only_mcp(
    capability: BaseCapability, *, mission_id: str, session_id: str, expected_schema: dict,
    inputs: dict, seconds: int,
) -> None:
    """Trusted operator entry point only. Not callable by Athena, HTTP or discovery."""
    from app.mission.models import MissionStatus
    from app.mission.service import mission_service
    from app.mcp.capability import MCPToolCapability
    from app.mcp.manager import mcp_manager
    from app.capabilities.registry import capability_registry

    mission = mission_service.get_owned(mission_id, session_id)
    if (mission is None or mission._control is None or mission.status not in (MissionStatus.CREATED, MissionStatus.WAITING)
            or not 1 <= seconds <= 300 or type(capability) is not MCPToolCapability
            or capability.id in _VOICE_ONLY_CAPABILITIES
            or capability.argument_model is None or capability._tool.input_schema != expected_schema
            or mcp_manager.get_client(capability._server_name) is not capability._client
            or not capability.enabled):
        raise PermissionError("Cannot approve MCP operation")
    try:
        registered = capability_registry.get(capability.id)
    except ValueError:
        raise PermissionError("Cannot approve MCP operation") from None
    if registered is not capability:
        raise PermissionError("Cannot approve MCP operation")
    validated = validate_arguments(inputs, capability.argument_model)
    with mission._control.condition, _MCP_LOCK:
        if mission._control.cancelled or mission.status not in (MissionStatus.CREATED, MissionStatus.WAITING):
            raise PermissionError("Cannot approve MCP operation")
        now = time.monotonic()
        for key in [key for key, grant in _MCP_GRANTS.items() if grant.expires <= now]:
            del _MCP_GRANTS[key]
        key = (mission_id, capability.id)
        if key in _MCP_GRANTS or len(_MCP_GRANTS) >= _MAX_GRANTS:
            raise PermissionError("Cannot approve MCP operation")
        _MCP_GRANTS[key] = ReadOnlyMCPGrant(
            capability, capability._client, capability._client.transport, capability._tool.name,
            capability.argument_model, deepcopy(expected_schema), tuple(capability.manifest.permissions),
            validated, session_id, now + seconds,
        )
    EventPublisher.publish(subsystem="capabilities", event_type="MCPReadApproved", mission_id=mission_id,
                           session_id=session_id, payload={"capability_id": capability.id, "risk": "read_only"})


def revoke_mcp_approval(mission_id: str, capability_id: str, session_id: str) -> bool:
    from app.mission.controller import mission_controller
    from app.mission.service import mission_service

    with _MCP_LOCK:
        key = (mission_id, capability_id)
        grant = _MCP_GRANTS.get(key)
        if grant is None or grant.session_id != session_id:
            return False
        del _MCP_GRANTS[key]
    mission = mission_service.get_owned(mission_id, session_id)
    if mission is not None:
        mission_controller.control(mission, "cancel")
    EventPublisher.publish(subsystem="capabilities", event_type="MCPReadRevoked", mission_id=mission_id,
                           session_id=session_id, payload={"capability_id": capability_id})
    return True


def _deny(capability_id: str, context: CapabilityContext | None, reason: str) -> NoReturn:
    grant = _CORE_GRANTS.get(capability_id)
    EventPublisher.publish(
        subsystem="capabilities", event_type="CapabilityDenied", status="denied", severity="warning",
        mission_id=context.mission_id if context else None,
        session_id=context.session_id if context else None,
        payload={"capability_id": capability_id if grant else None, "scope": grant.scope if grant else None,
                 "reason": reason},
    )
    raise PermissionError("Capability is not approved for execution")


def require_approved_id(capability_id: str, context: CapabilityContext | None = None) -> CoreGrant | ReadOnlyMCPGrant | VoiceSessionGrant:
    core = _CORE_GRANTS.get(capability_id)
    if core is not None:
        return core
    if context is not None and context.session_id is not None:
        with _MCP_LOCK:
            voice = _VOICE_GRANTS.get(context.session_id)
            if (voice is not None and voice is context.voice_grant and voice.expires > time.monotonic()
                    and any(cap.id == capability_id for cap in voice.adapters)):
                return voice
            grant = _MCP_GRANTS.get((context.mission_id, capability_id))
            if grant is not None and grant.session_id == context.session_id and grant.expires > time.monotonic():
                return grant
    _deny(capability_id, context, "unapproved_capability")


def authorize_capability(capability: BaseCapability, context: CapabilityContext) -> None:
    grant = require_approved_id(capability.id, context)

    from app.capabilities import builtin
    from app.capabilities.registry import capability_registry

    if isinstance(grant, CoreGrant) and type(capability) is not getattr(builtin, grant.implementation):
        _deny(capability.id, context, "unapproved_implementation")
    try:
        registered = capability_registry.get(capability.id)
    except ValueError:
        registered = None
    if registered is not capability or not capability.enabled:
        _deny(capability.id, context, "unregistered_or_disabled")
    if isinstance(grant, CoreGrant):
        if capability.manifest.permissions != [grant.permission]:
            _deny(capability.id, context, "permission_contract_changed")
        return

    from app.mcp.manager import mcp_manager
    from app.mission.models import MissionStatus
    from app.mission.service import mission_service

    if isinstance(grant, VoiceSessionGrant):
        from app.voice.contracts import voice_contract

        operation = capability.id.removeprefix("mcp.omnivoice.")
        if (not any(cap is capability for cap in grant.adapters) or capability._tool.name != operation
                or capability._server_name != "omnivoice" or capability._client is not grant.client
                or capability._client.transport is not grant.transport or mcp_manager.get_client("omnivoice") is not grant.client
                or capability.manifest.permissions != ["mcp:omnivoice"] or capability.argument_model is None
                or capability.argument_model is not voice_contract("omnivoice", operation, capability._tool.input_schema)):
            _deny(capability.id, context, "voice_instance_or_contract_changed")
        arguments = validate_arguments(context.arguments, capability.argument_model)
        if operation in {"generate_speech", "generate_jarvis2_speech"}:
            if operation == "generate_jarvis2_speech":
                if (grant.binding is None or arguments["binding"] != grant.binding.digest
                        or arguments.get("lease") != (grant.lease.id if grant.lease is not None else None)):
                    _deny(capability.id, context, "voice_binding_not_approved")
                grant.binding.require_current(grant.client)
            mission = mission_service.get_owned(context.mission_id, context.session_id)
            if mission is None or mission.status != MissionStatus.COMPLETED or arguments["profile_id"] != grant.profile_id:
                _deny(capability.id, context, "voice_resource_not_approved")
            expected = mission.result.response
            if mission.metadata.get("mission_type") == "wake_greeting":
                from app.wake.controller import _parse_greeting_decision

                decision = _parse_greeting_decision(expected)
                expected = decision.greeting_text.strip() if decision.should_greet else ""
            if arguments["text"] != expected:
                _deny(capability.id, context, "voice_text_not_finalized")
        return

    mission = mission_service.get_owned(context.mission_id, context.session_id)
    if (grant.capability is not capability or capability._client is not grant.client
            or mcp_manager.get_client(capability._server_name) is not grant.client
            or capability._client.transport is not grant.transport or capability._tool.name != grant.operation
            or capability.argument_model is not grant.argument_model or capability._tool.input_schema != grant.schema
            or tuple(capability.manifest.permissions) != grant.permissions
            or mission is None or mission.status in (MissionStatus.COMPLETED, MissionStatus.FAILED, MissionStatus.CANCELLED,
                                                     MissionStatus.CANCELLING, MissionStatus.INTERRUPTED)
            or context.control is None or mission._control is not context.control):
        _deny(capability.id, context, "adapter_or_owner_changed")
    if validate_arguments(context.arguments, capability.argument_model) != grant.inputs:
        _deny(capability.id, context, "outside_approved_resource_scope")
