"""
MCP → Capability adapter (Sprint 13.2).

Wraps a single MCP tool as a first-class BaseCapability so it registers in the
CapabilityRegistry and executes through the exact same pipeline as built-in
capabilities (CapabilityManager → lifecycle → runtime), with the same events,
metrics, health, and permissions. No bypass, no duplicate execution path.

Capability id convention: ``mcp.<server>.<tool>``.
"""

import time

from app.capabilities.core.base import BaseCapability
from app.capabilities.core.models import (
    CapabilityAvailability,
    CapabilityCategory,
    CapabilityConfig,
    CapabilityContext,
    CapabilityDiagnostics,
    CapabilityManifest,
    CapabilityResult,
)
from app.mcp.client import MCPClient
from app.mcp.models import MCPTool
from app.mcp.schema import compile_input_schema
from app.voice.contracts import voice_contract


class MCPToolCapability(BaseCapability):
    def __init__(self, server_name: str, tool: MCPTool, permissions: list[str] | None = None, *, client: MCPClient):
        if tool.server != server_name:
            raise ValueError("MCP tool server identity mismatch")
        self._server_name = server_name
        self._client = client
        self._tool = tool.model_copy(deep=True)
        self.argument_model = (voice_contract(server_name, tool.name, self._tool.input_schema)
                               or compile_input_schema(self._tool.input_schema))
        manifest = CapabilityManifest(
            id=f"mcp.{tool.server}.{tool.name}",
            name=f"{tool.server}: {tool.name}",
            version="1.0.0",
            author=f"mcp:{tool.server}",
            description="Discovered MCP operation; execution requires separate approval.",
            category=CapabilityCategory.CUSTOM,
            permissions=permissions or [f"mcp:{tool.server}"],
            tags=["mcp", tool.server],
        )
        super().__init__(manifest, CapabilityConfig())

    @property
    def availability(self) -> CapabilityAvailability:
        return 'ready' if self._client.get_status() == 'ready' else 'unavailable'

    def initialize(self, context: CapabilityContext) -> None:
        pass

    def validate(self, context: CapabilityContext) -> None:
        if self._client.get_status() != "ready":
            raise RuntimeError("MCP adapter is not ready")

    def execute(
        self, context: CapabilityContext, diagnostics: CapabilityDiagnostics
    ) -> CapabilityResult:
        from app.security.capability_policy import authorize_capability

        context.checkpoint()
        authorize_capability(self, context)
        timeout = 120.0 if context.deadline is None else max(0.001, context.deadline - time.monotonic())
        guarded = self._server_name == 'omnivoice' and self._tool.name == 'generate_jarvis2_speech'
        if guarded:
            from app.utils.voice_trace import VoiceTrace

            started = time.monotonic()
            scope = {'session_id': context.session_id, 'mission_id': context.mission_id}
            VoiceTrace.log('Protected Jarvis2', 'started', **scope)
        resp = self._client.call_tool(self._tool.name, context.arguments, timeout=min(timeout, 120.0))
        rejected = bool(resp.error or (isinstance(resp.result, dict) and resp.result.get('isError')))
        if guarded:
            timed_out = isinstance(resp.error, dict) and resp.error.get('message') == 'TimeoutError'
            VoiceTrace.log('Protected Jarvis2', 'rejected' if rejected else 'success',
                           latency_ms=(time.monotonic() - started) * 1000,
                           error=TimeoutError() if timed_out else None, **scope)
        context.checkpoint()
        authorize_capability(self, context)
        if rejected:
            return CapabilityResult(
                success=False,
                status="failed",
                errors=["MCP operation failed"],
            )
        return CapabilityResult(
            success=True,
            status="completed",
            result={"tool": self._tool.name, "server": self._tool.server, "output": resp.result},
        )

    def cleanup(self, context: CapabilityContext) -> None:
        pass

    def health_check(self) -> str:
        # Discovery/catalogue health must not issue a second operation from the tool grant.
        return "healthy" if self._client.get_status() == "ready" else "degraded"

    def estimate_cost(self, context: CapabilityContext) -> float:
        return 0.0

    def estimate_latency(self, context: CapabilityContext) -> float:
        return 500.0
