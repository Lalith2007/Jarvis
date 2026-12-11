import re
from uuid import uuid4

from app.mcp.transport import MCPTransport
from app.mcp.protocol import mcp_protocol
from app.mcp.models import MCPRequest, MCPResponse, MCPConnectionStatus, MCPTool


_TOOL_NAME = re.compile(r"[A-Za-z0-9_-]{1,128}")


class MCPClient:
    def __init__(self, name: str, endpoint: str, transport: MCPTransport | None = None):
        self.name = name
        self.server_identity: tuple[str, str] | None = None
        # A concrete transport (stdio/http/fake) may be injected; otherwise the
        # inert base stub is used (legacy behaviour).
        self.transport = transport if transport is not None else MCPTransport(endpoint)

    def connect(self) -> bool:
        return self.transport.connect()

    def disconnect(self) -> None:
        self.transport.disconnect()

    def get_status(self) -> MCPConnectionStatus:
        return self.transport.status

    def send_request(self, request: MCPRequest, timeout: float = 10.0) -> MCPResponse:
        serialized = mcp_protocol.serialize_request(request)
        try:
            raw_response = self.transport.send(serialized, message_id=request.id, wait_for_response=True, timeout=timeout)
            response = mcp_protocol.parse_response(raw_response)
            if response.id != request.id:
                return MCPResponse(id=request.id, error={"message": "MCP response identity mismatch"})
            return response
        except Exception as exc:
            return MCPResponse(id=request.id, error={"message": type(exc).__name__})

    def send_notification(self, request: MCPRequest) -> None:
        """Send a one-way notification without waiting for a response."""
        request.id = None
        serialized = mcp_protocol.serialize_request(request)
        try:
            self.transport.send(serialized, wait_for_response=False)
        except Exception:
            pass

    # ── MCP protocol methods ────────────────────────────────────────────────

    def initialize(self) -> MCPResponse:
        """
        Official MCP initialize handshake.
        """
        req = MCPRequest(
            method="initialize",
            params={
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "jarvis", "version": "1.0.0"}
            },
            id="init"
        )
        resp = self.send_request(req)
        self.server_identity = None
        if not resp.error:
            info = resp.result.get("serverInfo", {}) if isinstance(resp.result, dict) else {}
            if isinstance(info, dict):
                name, version = info.get("name"), info.get("version")
                if isinstance(name, str) and isinstance(version, str) and len(name) <= 64 and len(version) <= 32:
                    self.server_identity = (name, version)
            self.send_notification(MCPRequest(method="notifications/initialized"))
        return resp

    def list_tools(self) -> list[MCPTool]:
        """Discover the server's tools via tools/list. Returns [] on any error."""
        resp = self.send_request(MCPRequest(method="tools/list", id="tools-list"))
        if resp.error or not isinstance(resp.result, dict):
            return []
        tools = resp.result.get("tools")
        if not isinstance(tools, list):
            return []
        out: list[MCPTool] = []
        seen = set()
        for tool in tools[:256]:
            if not isinstance(tool, dict):
                continue
            name = tool.get("name")
            if not isinstance(name, str) or not _TOOL_NAME.fullmatch(name):
                continue
            if name in seen:
                return []  # A duplicate name does not identify an unambiguous operation.
            seen.add(name)
            schema = tool.get("inputSchema", tool.get("input_schema"))
            out.append(MCPTool(name=name, input_schema=schema if isinstance(schema, dict) else {}, server=self.name))
        return out

    def call_tool(self, tool_name: str, arguments: dict, timeout: float = 120.0) -> MCPResponse:
        """Invoke a tool via tools/call."""
        try:
            from app.utils.voice_trace import VoiceTrace
            VoiceTrace.log(
                stage="MCP Client Tool Call",
                status="started",
            )
        except ImportError:
            pass
            
        return self.send_request(
            MCPRequest(
                method="tools/call",
                params={"name": tool_name, "arguments": arguments or {}},
                id=str(uuid4()),
            ),
            timeout=timeout
        )

    def health(self) -> bool:
        """Lightweight liveness check."""
        if self.get_status() != MCPConnectionStatus.READY:
            return False
        resp = self.send_request(MCPRequest(method="ping", id="ping"))
        return resp.error is None
